import json
import re
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from composer import loop, run
from composer.tests import test_intent
from composer.tests.test_run import HashRunner

ROSTER = ["kick", "hat", "bass", "stab"]
BRIEF = {"id": "s9-2", "slate": "s9", "index": 2, "tempo_bpm": 124}
INTENT = re.search(r"```json\n(.*?)```", test_intent.DOC, re.DOTALL).group(1)


def answer(late=0, done=False, addressing=None, it=INTENT, mix="{}", bad=False, drop=None):
    """A model answer whose render (see critic below) has the bass `late` bars late and no
    voice `drop`; with the documented intent, late 0 puts every gap within tolerance. it=None
    leaves out the intent block, as a revision should."""
    parts = [] if addressing is None else [f"```addressing\n{addressing}\n```"]
    parts += [f"```patch\ntrack t\n# late {late}\n{'BAD' if bad else ''}\n```",
              "```cue\ntempo 124\n" + (f"# drop {drop}\n" if drop else "") + "```"]
    parts += [] if it is None else [f"```intent\n{it}```"]
    parts += [f"```mix\n{mix}\n```"]
    return "\n\n".join(parts) + ("\nSTATUS: done\n" if done else "\nSTATUS: revise\n")


def intent_with(mutate):
    d = json.loads(INTENT)
    mutate(d)
    return json.dumps(d)


class LedgerClient:
    """Answers in order; each call adds `usd` to a ledger file under its run id."""

    def __init__(self, answers, ledger, usd=0.05):
        self.answers, self.ledger, self.usd, self.calls = list(answers), Path(ledger), usd, []

    def call(self, **kw):
        self.calls.append(kw)
        with self.ledger.open("a") as f:
            f.write(json.dumps({"run_id": kw["run_id"], "usd": self.usd}) + "\n")
        return self.answers.pop(0)


class LoopRunner(HashRunner):
    """The compilers for the 64-bar, 4-section, 4-voice track of docs/intent.md."""

    def __call__(self, cmd, timeout=None):
        arg = {cmd[i]: cmd[i + 1] for i in range(len(cmd) - 1)}
        if cmd[1:4] == ["-m", "composer.cuescore", "meta"]:
            self.cmds.append(cmd)
            drop = re.findall(r"# drop (\w+)", Path(cmd[4]).read_text())
            Path(arg["--out"]).write_text(json.dumps(
                {"roster": [v for v in ROSTER if v not in drop],
                 "sections": [{"name": n, "start_bar": s, "bars": b}
                                                for n, s, b in test_intent.SECTIONS]}))
            return subprocess.CompletedProcess(cmd, 0, "", "")
        p = super().__call__(cmd, timeout)
        if cmd[1:3] == ["-m", "composer.patch"] and p.returncode == 0:
            for v in ROSTER:
                (Path(arg["--out"]) / "stems" / v).mkdir(parents=True, exist_ok=True)
            (Path(arg["--out"]) / "patch.meta.json").write_text(json.dumps(
                {"voices": {"kick": {"package": "drum-kit"}, "hat": {"package": "drum-kit"},
                            "bass": {"package": "sequenced-part-sub"}, "stab": {"package": "sequenced-part"}}}))
        return p


class Critic:
    """The critic: features of docs/intent.md's track with the bass as late as the patch says;
    records the stems it was given."""

    def __init__(self):
        self.stems = []

    def __call__(self, mix, _score, out, stems=None):
        self.stems.append(None if stems is None else sorted(p.name for p in Path(stems).glob("*.wav")))
        late = int(re.search(r"# late (\d+)", (Path(mix).parent / "track.patch").read_text()).group(1))
        f = test_intent.features()
        f["stems"]["entries"]["bass"] = [test_intent.run(16 + late, 48, rise=4.0)]
        for v in re.findall(r"# drop (\w+)", (Path(mix).parent / "track.cue").read_text()):
            del f["stems"]["entries"][v]
            f["stems"]["voices"].remove(v)
        f["bands_hz"] = {b: [0, 1] for b in test_intent.intent.BANDS}  # what the report text needs besides
        for s in f["stems"]["sections"]:
            s["voices"] = {v: {"lufs": None} for v in ROSTER}
        ev = {"summary": {"bars": 64}, "notes": [], "events": [], "features": f}
        Path(out).write_text(json.dumps(ev))
        return ev


class LoopTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.runs, self.data = self.root / "runs", self.root / "data"
        self.runner, self.critic = LoopRunner(), Critic()
        self.kw = {"kabl_pin": "/k", "kabl_render": "/kr", "runner": self.runner, "reaper": self.runner.reaper,
                   "runs": self.runs, "data": self.data}

    def tearDown(self):
        self.tmp.cleanup()

    def go(self, answers, usd=0.05):
        client = LedgerClient(answers, self.root / "ledger.jsonl", usd)
        rec = loop.loop(client, BRIEF, "s9", 2, critic=self.critic, **self.kw)
        self.assertEqual(rec, json.loads((self.runs / "s9" / "2" / "record.json").read_text()))
        return client, rec

    def rows(self, rec):
        return [(r["round"], r["outcome"], r["gaps_outside"], r["gap_total"]) for r in rec["rounds"]]

    def test_rule_a_done_in_round_0(self):
        client, rec = self.go([answer(late=0, done=True)])
        self.assertEqual((rec["stop"]["rule"], rec["kept_round"]), ("a", 0))
        self.assertIn("declared done", rec["stop"]["reason"])
        self.assertEqual(self.rows(rec), [(0, "scored", 0, 0.0)])
        self.assertEqual([c["model"] for c in client.calls], [run.SONNET])
        self.assertEqual(rec["spend_usd"], 0.05)

    def test_done_is_not_enough_with_gaps_outside(self):
        client, rec = self.go([answer(late=4, done=True),
                               answer(late=0, done=True, addressing="bass/run1/enter_bar: enter at 16")])
        self.assertEqual((rec["stop"]["rule"], rec["kept_round"]), ("a", 1))
        self.assertEqual(self.rows(rec), [(0, "scored", 2, 1.5), (1, "scored", 0, 0.0)])
        user = client.calls[1]["user"]
        self.assertIn("- OUTSIDE bass/run1/enter_bar: intended 16, measured 20, gap 4 bars", user)
        self.assertIn("2 gaps outside tolerance, total 1.5.", user)
        self.assertIn("None: this is the first revision.", user)
        self.assertIn("```intent\n" + INTENT, user)  # the previous answer
        self.assertIn("Entries and exits", user)  # the full critic report, per-voice part included
        self.assertIn("L6: no ducking behind the kick", user)
        self.assertNotIn("{{", user)

    def test_rule_b_after_three_revisions_with_the_critic_given_stems_every_round(self):
        client, rec = self.go([answer(late=12)] + [answer(late=n, addressing=f"bass/run1/enter_bar and L1: {n}")
                                                   for n in (8, 4, 2)])
        self.assertEqual((rec["stop"]["rule"], rec["kept_round"]), ("b", 3))
        self.assertEqual([r["gaps_outside"] for r in rec["rounds"]], [2, 2, 2, 2])
        self.assertEqual([r["gap_total"] for r in rec["rounds"]], [5.5, 3.5, 1.5, 0.5])
        self.assertEqual(len(client.calls), 4)
        self.assertEqual(self.critic.stems, [["bass.wav", "hat.wav", "kick.wav", "stab.wav"]] * 4)
        # round 2 sees what round 1 changed and how the gaps it named moved
        user = client.calls[2]["user"]
        self.assertIn("-# late 12\n+# late 8", user)
        self.assertIn("- bass/run1/enter_bar: target 16, measured 28 -> 24, gap 12 -> 8, moved toward the target", user)
        self.assertIn("Listener notes you named: L1", user)
        for k in range(4):
            d = self.runs / "s9" / "2" / f"r{k}"
            self.assertTrue((d / "gaps.json").exists() and (d / "report.txt").exists())
            self.assertTrue((self.data / "s9" / "2" / f"r{k}" / "first" / "mix.wav").exists())  # renders kept
            self.assertFalse((self.data / "s9" / "2" / f"r{k}" / "first" / "stems").exists())

    def test_rule_c_keeps_the_previous_round(self):
        _, rec = self.go([answer(late=4), answer(late=8, addressing="L5")])
        self.assertEqual((rec["stop"]["rule"], rec["kept_round"]), ("c", 0))
        self.assertIn("neither went down, round 0 kept", rec["stop"]["reason"])
        self.assertEqual(self.rows(rec), [(0, "scored", 2, 1.5), (1, "scored", 2, 3.5)])
        self.assertEqual(rec["metrics"]["kept"]["sharpness"]["bass"][0]["on"], 20)
        self.assertEqual(rec["metrics"]["round0"]["sharpness"]["bass"][0]["on"], 20)

    def round_json(self, k):
        return json.loads((self.runs / "s9" / "2" / f"r{k}" / "round.json").read_text())

    def test_editing_the_intent_toward_the_render_closes_no_gap(self):
        # the bass enters 4 bars late; the revision moves its target to the render and widens
        # the plays tolerance instead of moving the bass
        to_render = intent_with(lambda d: (d["voices"][2]["runs"][0].update(enter=20), d["tolerance"].update(plays=4)))
        _, rec = self.go([answer(late=4), answer(late=4, addressing="bass/run1/enter_bar", it=to_render)])
        self.assertEqual((rec["stop"]["rule"], rec["kept_round"]), ("c", 0))
        self.assertEqual(self.rows(rec), [(0, "scored", 2, 1.5), (1, "scored", 2, 1.5)])
        self.assertEqual([r["intent_edit_ignored"] for r in rec["rounds"]], [False, True])
        r1 = self.round_json(1)
        self.assertEqual(r1["intent_edit"], ["tolerance.plays: 1 -> 4", "voices[2].runs[0].enter: 16 -> 20"])
        self.assertEqual(json.loads((self.runs / "s9" / "2" / "r1" / "intent.json").read_text()), json.loads(INTENT))
        moved = {d["key"]: d for d in r1["moved"]}
        self.assertEqual(moved["bass/run1/enter_bar"], {"key": "bass/run1/enter_bar", "target": 16,
                                                        "measured": [20, 20], "gap": [4, 4], "state": "did not move"})

    def test_moving_the_music_toward_the_frozen_target_closes_gaps(self):
        # round 1 also moves its target onto the render, which is ignored: the gap is
        # measured against round 0's bar 16
        to_render = intent_with(lambda d: d["voices"][2]["runs"][0].update(enter=18))
        client, rec = self.go([answer(late=4), answer(late=2, addressing="bass/run1/enter_bar", it=to_render),
                               answer(late=2, addressing="bass/run1/enter_bar", it=None)])
        self.assertEqual((rec["stop"]["rule"], rec["kept_round"]), ("c", 1))
        self.assertEqual(self.rows(rec), [(0, "scored", 2, 1.5), (1, "scored", 2, 0.5), (2, "scored", 2, 0.5)])
        self.assertEqual([r["intent_edit_ignored"] for r in rec["rounds"]], [False, True, False])
        want = {"key": "bass/run1/enter_bar", "target": 16, "measured": [20, 18], "gap": [4, 2],
                "state": "moved toward the target"}
        self.assertIn(want, self.round_json(1)["moved"])
        self.assertIn(want, rec["moved_since_round0"])
        self.assertIn({"key": "bass/run1/exit_bar", "target": 48, "measured": [48, 48], "gap": [0, 0],
                       "state": "within"}, rec["moved_since_round0"])
        self.assertIsNone(self.round_json(0)["moved"])
        self.assertIn("- bass/run1/enter_bar: target 16, measured 20 -> 18, gap 4 -> 2, moved toward the target",
                      client.calls[2]["user"])
        self.assertIn("Do not write an ```intent block", client.calls[1]["user"])

    def test_a_voice_dropped_from_the_score_keeps_its_gaps(self):
        _, rec = self.go([answer(late=0), answer(late=0, addressing="x", it=None, drop="stab")])
        self.assertEqual((rec["stop"]["rule"], rec["kept_round"]), ("c", 0))
        self.assertEqual(self.rows(rec)[1][:3], (1, "scored", 5))
        gaps = json.loads((self.runs / "s9" / "2" / "r1" / "gaps.json").read_text())
        # measured as absent: 0 bars played, and each run quantity at its largest possible gap
        stab = [(g["key"], g["measured"], g["gap"], g["within"]) for g in gaps if g["voice"] == "stab"]
        self.assertEqual(stab, [("drop/stab/plays", 0, 16, False)] + [
            (f"stab/run1/{q}", None, gap, False)
            for q, gap in (("enter_bar", 32), ("exit_bar", 48), ("rise_bars", 64), ("fall_bars", 60))])

    def test_call_failed_in_a_revision_keeps_the_previous_round(self):
        class Flaky(LedgerClient):
            def call(self, **kw):
                if len(self.calls) == 1:
                    self.calls.append(kw)
                    raise loop.CallFailed("overloaded")
                return super().call(**kw)
        client = Flaky([answer(late=4)], self.root / "ledger.jsonl")
        rec = loop.loop(client, BRIEF, "s9", 2, critic=self.critic, **self.kw)
        self.assertEqual(rec, json.loads((self.runs / "s9" / "2" / "record.json").read_text()))
        self.assertEqual((rec["stop"]["rule"], rec["kept_round"]), ("failed", 0))
        self.assertEqual(rec["stop"]["reason"], "round 1: the API call failed (overloaded); round 0 kept")
        self.assertEqual(self.rows(rec), [(0, "scored", 2, 1.5)])

    def test_call_failed_in_round_0_leaves_the_previous_record(self):
        _, old = self.go([answer(late=0, done=True)])

        class Down(LedgerClient):
            def call(self, **_kw):
                raise loop.CallFailed("overloaded")
        with self.assertRaises(loop.CallFailed):
            loop.loop(Down([], self.root / "ledger.jsonl"), BRIEF, "s9", 2, critic=self.critic, **self.kw)
        self.assertEqual(json.loads((self.runs / "s9" / "2" / "record.json").read_text()), old)
        self.assertEqual(sorted(p.name for p in (self.runs / "s9").iterdir()), ["2"])

    def test_a_crash_after_round_0_keeps_the_rounds_paid_for(self):
        critic = self.critic
        for exc, rule in ((RuntimeError("disk full"), "failed"), (KeyboardInterrupt(), "interrupted")):
            def crashing(*a, exc=exc, **kw):
                if len(critic.stems) == 1:
                    raise exc
                return critic(*a, **kw)
            client = LedgerClient([answer(late=4), answer(late=0, addressing="x")], self.root / "ledger.jsonl")
            critic.stems.clear()
            with self.assertRaises(type(exc)):
                loop.loop(client, BRIEF, "s9", 2, critic=crashing, **self.kw)
            rec = json.loads((self.runs / "s9" / "2" / "record.json").read_text())
            self.assertEqual((rec["stop"]["rule"], rec["kept_round"]), (rule, 0))
            self.assertEqual(rec["stop"]["reason"], f"round 1 stopped by {type(exc).__name__}: {exc}; round 0 kept")
            self.assertEqual(self.rows(rec), [(0, "scored", 2, 1.5)])
            self.assertEqual(sorted(p.name for p in (self.runs / "s9").iterdir()), ["2"])

    def test_failed_revision_after_its_repair_counts_as_no_improvement(self):
        client, rec = self.go([answer(late=4), answer(bad=True, addressing="x"), answer(bad=True, addressing="x")])
        self.assertEqual([c["model"] for c in client.calls], [run.SONNET, run.SONNET, run.HAIKU])
        self.assertEqual((rec["stop"]["rule"], rec["kept_round"]), ("c", 0))
        self.assertIn("round 1 failed after its repair (patch:", rec["stop"]["reason"])
        self.assertEqual(self.rows(rec)[1], (1, "failed", None, None))

    def test_unparseable_intent_gets_one_repair(self):
        client, rec = self.go([answer(it="{not json\n"), answer(done=True)])
        self.assertEqual((rec["stop"]["rule"], rec["kept_round"]), ("a", 0))
        self.assertTrue(rec["rounds"][0]["repaired"])
        self.assertIn("answer: intent", client.calls[1]["user"])
        self.assertIn("```patch, ```cue, ```intent, ```mix", client.calls[1]["user"])
        d = self.runs / "s9" / "2" / "r0"
        self.assertIn("{not json", (d / "pre-repair" / "answer.txt").read_text())
        self.assertEqual(json.loads((d / "intent.json").read_text()), json.loads(INTENT))

    def test_unparseable_intent_twice_fails_the_track(self):
        _, rec = self.go([answer(it="{not json\n"), answer(it="[]\n")])
        self.assertEqual((rec["stop"]["rule"], rec["kept_round"]), ("failed", None))
        self.assertEqual(self.critic.stems, [])

    def test_voice_not_in_the_roster_is_caught_before_any_render(self):
        lead = intent_with(lambda d: d["voices"].append({"voice": "lead", "runs": [{"enter": 0, "exit": 8}]}))
        client, rec = self.go([answer(it=lead), answer(done=True)])
        first = json.loads((self.runs / "s9" / "2" / "r0" / "round.json").read_text())["first"]
        self.assertEqual(first["stage"], "intent")
        self.assertIn("intent.voices: ['lead'] not in the roster", first["errors"][0])
        self.assertIn("intent.voices: ['lead'] not in the roster", client.calls[1]["user"])
        self.assertEqual(rec["stop"]["rule"], "a")
        self.assertEqual(sum(s.startswith("render") for s in self.runner.stages()), 4)  # the repaired round only

    def test_cap_stops_before_a_round_and_keeps_the_best(self):
        with mock.patch.object(loop, "CAP_USD", 5.0):
            client, rec = self.go([answer(late=4), answer(late=0)], usd=10.0)
        self.assertEqual(len(client.calls), 1)
        self.assertEqual((rec["stop"]["rule"], rec["kept_round"]), ("cap", 0))
        self.assertIn("stopped before round 1: spent $10.0000", rec["stop"]["reason"])

    def test_cap_in_the_middle_of_a_round(self):
        with mock.patch.object(loop, "CAP_USD", 5.0):
            client, rec = self.go([answer(bad=True), answer()], usd=10.0)
        self.assertEqual(len(client.calls), 1)
        self.assertEqual((rec["stop"]["rule"], rec["kept_round"]), ("cap", None))
        self.assertIn("stopped in round 0 before its repair", rec["stop"]["reason"])

    def test_phase_budget_is_a_cap_stop(self):
        class Broke(LedgerClient):
            def call(self, **kw):
                self.calls.append(kw)
                raise loop.BudgetExceeded("spent $5 + worst case $1 > budget $5.5 (phase1)")
        rec = loop.loop(Broke([], self.root / "l.jsonl"), BRIEF, "s9", 2, critic=self.critic, **self.kw)
        self.assertEqual((rec["stop"]["rule"], rec["kept_round"], rec["rounds"]), ("cap", None, []))
        self.assertIn("phase budget", rec["stop"]["reason"])

    def test_zero_and_wide_tolerances_are_flagged_in_the_record(self):
        it = intent_with(lambda d: d["tolerance"].update(plays=0, loudness_lu=40))
        _, rec = self.go([answer(late=0, done=True, it=it)])
        self.assertEqual({f["quantity"] for f in rec["tolerance_flags"]}, {"plays", "loudness_lu"})

    def test_composer_mix_spec_reaches_the_mix(self):
        self.go([answer(done=True, mix='{"voices": {"stab": {"level_db": -4}}}')])
        spec = json.loads((self.runs / "s9" / "2" / "r0" / "mix.spec.json").read_text())
        self.assertEqual(spec["voices"]["stab"]["level_db"], -4)
        self.assertIn("duck", spec["voices"]["bass"])

    def test_rerender_of_a_round(self):
        _, rec = self.go([answer(late=4), answer(late=0, done=True, addressing="bass/run1/enter_bar")])
        self.assertEqual(loop.rerender("s9", 2, 1, **self.kw),
                         {"sha256": rec["rounds"][1]["mix_sha256"], "match": True})
        patch = self.runs / "s9" / "2" / "r1" / "track.patch"
        patch.write_text(patch.read_text() + "# edited\n")
        self.assertFalse(loop.rerender("s9", 2, 1, **self.kw)["match"])


class AnswerTest(unittest.TestCase):
    def test_blocks_and_status(self):
        r0 = loop.parse_answer(answer())
        a = loop.parse_answer(answer(late=3, done=True, addressing="L2", it=None), r0)
        self.assertTrue(a["done"])
        self.assertEqual(a["mix"], {})
        self.assertEqual(a["raw"]["addressing"], "L2\n")
        self.assertIs(a["intent"], r0["intent"])
        self.assertEqual(a["raw"]["intent"], r0["raw"]["intent"])
        self.assertIsNone(a["intent_edit"])
        self.assertFalse(loop.parse_answer(answer().replace("STATUS: revise", "status: done later"))["done"])

    def test_bad_answers(self):
        r0 = loop.parse_answer(answer())
        for text, why in ((answer(it=None), "no ```addressing block"),
                          (answer(mix="[1]", addressing="x"), "JSON object"),
                          (answer(mix="{", addressing="x"), "not JSON")):
            with self.subTest(why=why), self.assertRaisesRegex((ValueError, TypeError), re.escape(why)):
                loop.parse_answer(text, r0)
        with self.assertRaisesRegex(ValueError, "no ```intent block"):
            loop.parse_answer(answer(it=None))

    def test_intent_in_a_revision_is_ignored_and_summarised(self):
        r0 = loop.parse_answer(answer())
        same = loop.parse_answer(answer(addressing="x", it=json.dumps(json.loads(INTENT))), r0)
        self.assertIsNone(same["intent_edit"])  # the same table, written differently
        moved = intent_with(lambda d: (d["voices"][2]["runs"][0].update(enter=20), d["tolerance"].update(plays=8),
                                       d["sections"][1]["voices"].remove("bass")))
        a = loop.parse_answer(answer(addressing="x", it=moved), r0)
        self.assertEqual(a["intent"], json.loads(INTENT))
        self.assertEqual(a["intent_edit"], ['sections[1].voices[2]: "bass" -> -', "tolerance.plays: 1 -> 8",
                                            "voices[2].runs[0].enter: 16 -> 20"])
        bad = loop.parse_answer(answer(addressing="x", it="{not json\n"), r0)
        self.assertEqual(len(bad["intent_edit"]), 1)
        self.assertTrue(bad["intent_edit"][0].startswith("not a valid intent table: intent: not JSON"))

    def test_load_brief(self):
        b = loop.load_brief("s1", 6)
        self.assertEqual((b["id"], b["run_id"]), ("s1-6", "phase1b-slate/s1/6"))
        with self.assertRaisesRegex(ValueError, "no brief 9"):
            loop.load_brief("s1", 9)


if __name__ == "__main__":
    unittest.main()
