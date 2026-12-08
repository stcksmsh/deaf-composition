import json
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from composer import run, slate
from composer.tests.test_run import good_brief

DRUMS = {"kick": ("drum-kit", "kick"), "kick2": ("drum-kit", "kick"),
         "hat": ("drum-kit", "chat"), "clap": ("drum-kit", "clap"),
         "snare": ("drum-kit", "snare"), "perc": ("drum-kit", "tom")}
SYNTHS = {"bass": "analog-voice", "pad": "analog-voice", "lead": "sequenced-part", "sub": "sequenced-part-sub",
          "arp": "sequenced-part"}


def brief(tempo, groove, key, bars, voices):
    roster = []
    for v in voices:
        if v in DRUMS:
            roster.append({"voice": v, "composite": DRUMS[v][0], "row": DRUMS[v][1], "part": "steps 1 5 9 13"})
        else:
            roster.append({"voice": v, "composite": SYNTHS[v], "part": "the motif, an octave down"})
    return good_brief(tempo_bpm=tempo, groove=groove, key=key, root=key.split()[0],
                      sections=[{"name": f"s{i}", "bars": n, "plan": "pad enters"} for i, n in enumerate(bars)],
                      roster=roster)


def distinct_slate():
    return [
        brief(124, "four-on-the-floor", "F minor", [16, 32, 16, 32], ["kick", "hat", "bass", "lead"]),
        brief(70, "beatless", "D dorian", [32, 32, 32], ["pad", "sub", "lead", "arp"]),
        brief(118, "electro-break", "E phrygian", [8, 16, 16, 16, 8], ["kick", "snare", "bass", "arp", "perc"]),
        brief(96, "broken-idm", "Ab lydian", [16, 16, 16, 16, 16, 16], ["kick", "perc", "sub", "lead", "pad"]),
        brief(122, "shuffled-house", "G mixolydian", [32, 64], ["kick", "clap", "hat", "pad", "bass"]),
        brief(140, "four-on-the-floor", "B phrygian", [8, 8, 16, 16, 16, 16, 8, 8], ["kick", "kick2", "sub", "arp"]),
        brief(84, "broken-idm", "C# major", [24, 40, 24], ["snare", "hat", "arp", "pad"]),
        brief(108, "electro-break", "Bb locrian", [16, 48, 32, 24], ["kick", "clap", "lead", "sub", "bass"]),
    ]




def answer(obj):
    return "```json\n" + json.dumps(obj) + "\n```\n"


class SlateClient:
    """Fake Opus and Haiku: Opus answers pop in order, Haiku always says 'no concept'."""

    def __init__(self, answers):
        self.answers = list(answers)
        self.calls = []

    def call(self, **kw):
        self.calls.append(kw)
        if kw["purpose"] == "concept":
            return '{"concept": false, "quote": ""}'
        if kw["model"] != run.OPUS:
            raise AssertionError(f"{kw['purpose']} must use Opus")
        return self.answers.pop(0)

    def purposes(self):
        return [c["purpose"] for c in self.calls if c["purpose"] != "concept"]


class DistanceTest(unittest.TestCase):
    def test_hand_made_slate_is_distinct(self):
        briefs = distinct_slate()
        for b in briefs:
            self.assertEqual(run.check_brief(b), [], b)
        self.assertEqual([slate.close_to_earlier(briefs, i) for i in range(8)], [None] * 8)
        self.assertTrue(all(d >= slate.TOO_CLOSE for d in slate.matrix(briefs).values()))

    def test_near_duplicates_are_caught(self):
        briefs = distinct_slate()
        # brief 7 becomes a near copy of brief 1: 4 bpm faster, a semitone up, one hat swapped
        briefs[6] = brief(128, "four-on-the-floor", "F# minor", [16, 32, 16, 32], ["kick", "clap", "bass", "lead"])
        near = slate.close_to_earlier(briefs, 6)
        self.assertEqual(near[0], 0)
        self.assertLess(near[1]["total"], slate.TOO_CLOSE)
        self.assertEqual({k for k, d in slate.matrix(briefs).items() if d < slate.TOO_CLOSE}, {"1-7"})

    def test_committed_slate_passes(self):
        briefs = json.loads((slate.RUNS / "s1" / "slate.json").read_text())
        self.assertEqual(len(briefs), 8)
        self.assertEqual([run.check_brief(b) for b in briefs], [[]] * 8)
        # s1 was written while perc1 and perc2 were allowed; checks.json records their remap
        rows = [v.get("row") for b in briefs for v in b["roster"]]
        self.assertFalse({"perc1", "perc2"} & set(rows))
        remap = json.loads((slate.RUNS / "s1" / "checks.json").read_text())["remap"]
        self.assertEqual([(v["brief"], v["voice"]) for v in remap["voices"]], [(5, "perc"), (7, "cowbell"), (8, "perc")])
        self.assertGreaterEqual(min(slate.matrix(briefs).values()), slate.TOO_CLOSE)

    def test_unwired_drum_rows_are_rejected(self):
        for r in ("perc1", "perc2"):
            b = distinct_slate()[2]
            b["roster"][4]["row"] = r
            with self.subTest(row=r):
                self.assertEqual(run.check_brief(b),
                                 [f"voice 'perc': a drum-kit voice needs a row in {run.DRUM_ROWS}"])

    def test_every_valid_key_has_a_distance(self):
        a = distinct_slate()[0]
        seen = 0
        for letter in "ABCDEFGH":
            for acc in ("", "#", "b", "B", "x"):
                for mode in run.MODES + ("Dorian", "MINOR"):
                    for root in (letter + acc, (letter + acc).lower()):
                        b = dict(a, key=f"{root} {mode}", root=root)
                        if run.check_brief(b) == []:
                            seen += 1
                            self.assertLessEqual(slate.distance(a, b)["key"], 1.0)
        self.assertEqual(seen, 7 * 3 * (len(run.MODES) + 2))

    def test_components(self):
        a = brief(120, "four-on-the-floor", "C minor", [32, 32], ["kick", "hat", "bass", "lead"])
        b = brief(135, "beatless", "F# major", [32, 16, 16], ["pad", "hat", "bass", "lead"])
        d = slate.distance(a, b)
        self.assertEqual(d["tempo"], 0.5)
        self.assertEqual(d["groove"], 1.0)
        self.assertEqual(d["key"], 1.0)  # 6 semitones / 12 + a different mode
        self.assertEqual(d["form"], 0.5)  # |32-32| + |32-16| + |0-16| over 64 bars
        self.assertEqual(d["roster"], 0.4)  # 3 shared of 5 distinct composites
        self.assertEqual(d["total"], round((0.5 + 1 + 1 + 0.5 + 0.4) / 5, 3))
        self.assertEqual(slate.distance(a, a)["total"], 0.0)
        self.assertEqual(slate.distance(a, brief(120, "four-on-the-floor", "C aeolian", [32, 32],
                                                  ["kick", "hat", "bass", "lead"]))["key"], 0.0)


class MakeSlateTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.runs = Path(self.tmp.name)

    def tearDown(self):
        self.tmp.cleanup()

    def test_valid_slate_is_written_with_ids(self):
        client = SlateClient([answer(distinct_slate())])
        rec = slate.make_slate(client, "s1", runs=self.runs)
        self.assertEqual(rec["status"], "ok")
        self.assertEqual(client.purposes(), ["slate"])
        self.assertEqual(sum(c["purpose"] == "concept" for c in client.calls), 8)
        self.assertEqual(rec["close_pairs"], {})
        written = json.loads((self.runs / "s1" / "slate.json").read_text())
        self.assertEqual([(b["id"], b["slate"], b["index"], b["run_id"]) for b in written[:2]],
                         [("s1-1", "s1", 1, "phase1b-slate/s1/1"), ("s1-2", "s1", 2, "phase1b-slate/s1/2")])
        self.assertTrue(all(run.check_brief(b) == [] for b in written))
        self.assertEqual(json.loads((self.runs / "s1" / "checks.json").read_text())["status"], "ok")
        self.assertEqual(slate.next_id(self.runs), "s2")

    def test_near_duplicate_is_written_again_once(self):
        briefs = distinct_slate()
        dup = brief(128, "four-on-the-floor", "F# minor", [16, 32, 16, 32], ["kick", "clap", "bass", "lead"])
        fresh = briefs[6]
        briefs[6] = dup
        client = SlateClient([answer(briefs), answer(fresh)])
        rec = slate.make_slate(client, "s1", runs=self.runs)
        self.assertEqual(client.purposes(), ["slate", "slate-retry"])
        self.assertIn("Brief 7 (1-based) is too close to brief 1", client.calls[-2]["user"])
        (r,) = rec["retries"]
        self.assertEqual((r["index"], r["close_to"], r["kept"], r["still_close"]), (7, 1, "new", None))
        self.assertEqual(r["old"], dup)
        self.assertLess(rec["distances_first"]["1-7"], slate.TOO_CLOSE)
        self.assertEqual(rec["close_pairs"], {})
        self.assertEqual(json.loads((self.runs / "s1" / "slate.json").read_text())[6]["tempo_bpm"], 84)

    def test_retry_still_close_is_kept_and_recorded(self):
        briefs = distinct_slate()
        dup = brief(128, "four-on-the-floor", "F# minor", [16, 32, 16, 32], ["kick", "clap", "bass", "lead"])
        briefs[6] = dup
        client = SlateClient([answer(briefs), answer(dup)])
        rec = slate.make_slate(client, "s1", runs=self.runs)
        self.assertEqual(rec["status"], "ok")
        self.assertEqual(client.purposes(), ["slate", "slate-retry"])
        self.assertEqual(rec["retries"][0]["still_close"]["close_to"], 1)
        self.assertEqual(list(rec["close_pairs"]), ["1-7"])

    def test_wrong_count_gets_one_repair_then_fails(self):
        client = SlateClient([answer(distinct_slate()[:7]), "no json here"])
        rec = slate.make_slate(client, "s1", runs=self.runs)
        self.assertEqual(rec["status"], "failed")
        self.assertEqual(client.purposes(), ["slate", "slate-repair"])
        self.assertIn("7 briefs, not 8", client.calls[1]["user"])
        self.assertEqual([c["errors"][0][:22] for c in rec["calls"]], ["7 briefs, not 8", "answer is not one pars"])
        self.assertFalse((self.runs / "s1" / "slate.json").exists())
        self.assertEqual(json.loads((self.runs / "s1" / "checks.json").read_text())["status"], "failed")

    def test_rule_break_is_repaired(self):
        bad = distinct_slate()
        bad[2]["roster"][0]["part"] = "an amen break"
        client = SlateClient([answer(bad), answer(distinct_slate())])
        rec = slate.make_slate(client, "s1", runs=self.runs)
        self.assertEqual(rec["status"], "ok")
        self.assertIn("brief 3: roster[0].part: hip-hop or drum and bass amen break", client.calls[-9]["user"])
        self.assertEqual(rec["calls"][0]["checks"][3], ["roster[0].part: hip-hop or drum and bass amen break"])

    def test_answer_and_slate_survive_a_crash_after_the_call(self):
        client = SlateClient([answer(distinct_slate())])
        with mock.patch.object(slate, "matrix", side_effect=RuntimeError("boom")), \
                self.assertRaises(RuntimeError):
            slate.make_slate(client, "s1", runs=self.runs)
        self.assertEqual(json.loads((self.runs / "s1" / "slate.answer.txt").read_text()[8:-5]), distinct_slate())
        self.assertEqual(len(json.loads((self.runs / "s1" / "slate.json").read_text())), 8)

    def test_every_opus_answer_is_saved(self):
        client = SlateClient([answer(distinct_slate()[:7]), "no json here"])
        slate.make_slate(client, "s1", runs=self.runs)
        self.assertEqual((self.runs / "s1" / "slate-repair.answer.txt").read_text(), "no json here")
        self.assertTrue((self.runs / "s1" / "slate.answer.txt").exists())

    def test_slate_id_is_not_reused(self):
        (self.runs / "s1").mkdir()
        with self.assertRaises(FileExistsError):
            slate.make_slate(SlateClient([]), "s1", runs=self.runs)
