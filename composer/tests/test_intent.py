import copy
import json
import re
import unittest

from composer import intent, loop
from composer.run import REPO

DOC = (REPO / "docs" / "intent.md").read_text(encoding="utf-8")
SECTIONS = [("intro", 0, 16), ("build", 16, 16), ("drop", 32, 16), ("outro", 48, 16)]
ROSTER = ["kick", "hat", "bass", "stab"]


def example():
    """The documented example, parsed from docs/intent.md."""
    return intent.parse(re.search(r"```json\n(.*?)```", DOC, re.DOTALL).group(1))


def bands(**kw):
    b = {"sub": -30.0, "low": -25.0, "lowmid": -35.0, "mid": -40.0, "high": -50.0, "air": -70.0}
    b.update(kw)
    return b


def block(bar):
    drop = 32 <= bar < 48
    return {"bar": bar, "lufs": -12.0 if drop else -14.0, "peak_dbfs": -1.0, "crest_db": 9.0,
            "bands_db": bands(sub=-24.0) if drop else bands(), "centroid_hz": 500, "width": 0.2,
            "onsets_per_bar": 9.0 if drop else 7.0}


def run(on, off, rise=0.0, fall=0.0):
    return {"on_bar": on, "off_bar": off, "rise_bars": rise, "fall_bars": fall,
            "level_in_dbfs": -20.0, "level_out_dbfs": -20.0}


def features():
    """critic-features/1 for the example's track as rendered, except that the bass enters at
    bar 20 (4 bars late) with a 4-bar rise."""
    secs = []
    for name, s0, n in SECTIONS:
        drop = name == "drop"
        secs.append({"name": name, "start_bar": s0, "bars": n, "short": False, "st_max_lufs": -11.0,
                     "true_peak_dbtp": -1.0, "lufs": {"intro": -18.0, "build": -15.5, "drop": -12.5,
                                                      "outro": -17.0}[name],
                     "peak_dbfs": -1.0, "crest_db": 9.0, "bands_db": bands(sub=-24.0) if drop else bands(),
                     "centroid_hz": 500, "width": 0.2, "onsets_per_bar": 9.0 if drop else 6.0})
    entries = {"kick": [run(0, 64)], "hat": [run(0, 64, fall=2.0)], "bass": [run(20, 48, rise=4.0)],
               "stab": [run(32, 48, fall=4.0)]}
    duck = {"bass": {"duck_db": -6.0, "low_vs_kick_db": -8.0}}
    return {"schema": "critic-features/1", "bar_seconds": 2.0, "block_bars": 4, "change_bars": 8,
            "mix": {"track": {"bars": 64, "lufs": -14.0, "st_max_lufs": -11.0, "lra_lu": 5.0,
                              "true_peak_dbtp": -1.0, "peak_dbfs": -1.0},
                    "sections": secs, "blocks": [block(b) for b in range(0, 64, 4)],
                    "change": [{"bar": b, "change_db": 4.0 if b == 32 else 1.0} for b in range(8, 64, 8)]},
            "stems": {"voices": sorted(ROSTER), "kick": "kick", "entries": entries,
                      "sections": [{"name": n, "start_bar": s0, "voices": {}, "kick_onsets_per_bar": 4.0,
                                    "kick_ducking": duck if n in ("build", "drop") else {}}
                                   for n, s0, _ in SECTIONS]},
            "notes": []}


def by_key(gs):
    return {g["key"]: g for g in gs}


class ParseTest(unittest.TestCase):
    def test_documented_example_parses_and_checks(self):
        it = example()
        self.assertEqual([s["name"] for s in it["sections"]], ["intro", "build", "drop", "outro"])
        self.assertEqual(intent.check(it, ROSTER, SECTIONS, 64), [])
        self.assertEqual(intent.tolerance_flags(it), [])

    def test_bad_tables_are_refused(self):
        bad = ["not json {",
               json.dumps({"sections": []}),
               ]
        it = example()
        for mutate in (lambda d: d["sections"][0].update(mood="warm"),           # no measured counterpart
                       lambda d: d["sections"][0].update(emphasis="bright"),
                       lambda d: d["voices"][0]["runs"][0].update(exit=0),
                       lambda d: d["payoff"].update(bar=30),
                       lambda d: d["payoff"].pop("band_db"),
                       lambda d: d["tolerance"].pop("plays"),
                       lambda d: d["tolerance"].update(plays=-1),
                       lambda d: d.update(done=True)):
            d = copy.deepcopy(it)
            mutate(d)
            bad.append(json.dumps(d))
        for text in bad:
            with self.subTest(text=text[:80]), self.assertRaises(intent.IntentError):
                intent.parse(text)

    def test_check_against_the_score(self):
        it = example()
        it["voices"].append({"voice": "lead", "runs": [{"enter": 0, "exit": 8}]})
        it["sections"][0]["voices"].append("pad")
        it["payoff"]["bar"] = 60
        errs = "\n".join(intent.check(it, ROSTER, SECTIONS, 64))
        self.assertIn("intent.voices: ['lead'] not in the roster", errs)
        self.assertIn("intent.sections[0].voices: ['pad'] not in the roster", errs)
        self.assertIn("intent.payoff.bar 60 needs 8 bars", errs)
        self.assertIn("must name the score's sections in order",
                      "\n".join(intent.check(example(), ROSTER, SECTIONS[:3], 64)))

    def test_zero_and_wide_tolerances_are_flagged(self):
        it = example()
        it["tolerance"].update(plays=0, loudness_lu=40)
        flags = {f["quantity"]: f["why"] for f in intent.tolerance_flags(it)}
        self.assertEqual(set(flags), {"plays", "loudness_lu"})
        self.assertTrue(flags["plays"].startswith("zero"))
        self.assertTrue(flags["loudness_lu"].startswith("wide"))


class GapTest(unittest.TestCase):
    def test_late_entry_gives_its_bars_as_the_gap(self):
        gs = by_key(intent.gaps(example(), features()))
        g = gs["bass/run1/enter_bar"]
        self.assertEqual((g["intended"], g["measured"], g["gap"], g["within"]), (16, 20, 4, False))
        self.assertEqual((g["section"], g["voice"], g["quantity"], g["tolerance"]), ("build", "bass", "enter_bar", 1))
        # the bass is listed in build but sounds 12 of its 16 bars
        self.assertEqual((gs["build/bass/plays"]["measured"], gs["build/bass/plays"]["gap"]), (12, 4))
        self.assertTrue(gs["bass/run1/rise_bars"]["within"])
        self.assertTrue(gs["bass/run1/exit_bar"]["within"])

    def test_section_and_payoff_gaps(self):
        gs = by_key(intent.gaps(example(), features()))
        self.assertEqual(gs["intro/loudness_lu"]["measured"], -4.0)
        self.assertEqual(gs["drop/loudness_lu"]["measured"], 1.5)
        self.assertTrue(gs["drop/emphasis"]["within"])
        self.assertEqual(gs["drop/emphasis"]["measured"], "sub")
        # intro wants low on top, and low is the loudest band there
        self.assertEqual(gs["intro/emphasis"]["gap"], 0)
        self.assertEqual(gs["payoff/loudness_lu"]["measured"], 2.0)
        self.assertEqual(gs["payoff/density"]["measured"], 2.0)
        self.assertEqual(gs["payoff/sub_db"]["measured"], 6.0)
        self.assertTrue(all(gs[k]["within"] for k in ("payoff/loudness_lu", "payoff/density", "payoff/sub_db")))

    def test_summary_counts_only_outside_gaps(self):
        gs = intent.gaps(example(), features())
        s = intent.summary(gs)
        outside = sorted(g["key"] for g in gs if not g["within"])
        self.assertEqual(outside, ["bass/run1/enter_bar", "build/bass/plays"])
        # enter: (4 - 1) / 4 bars; plays: (4 - 1) / 4 bars
        self.assertEqual(s, {"count": 2, "total": 1.5})
        self.assertTrue(intent.gap_text(gs).startswith("- OUTSIDE"))

    def test_gaps_are_deterministic_and_unmeasured_counts(self):
        f = features()
        self.assertEqual(intent.gaps(example(), f), intent.gaps(example(), copy.deepcopy(f)))
        f.pop("stems")  # no stems: the voice runs cannot be measured
        gs = by_key(intent.gaps(example(), f))
        g = gs["stab/run1/enter_bar"]
        self.assertEqual((g["measured"], g["gap"], g["within"]), (None, None, False))
        self.assertEqual(intent.excess(g), intent.MISSING_UNITS)

    def test_an_absent_voice_is_measured_not_capped(self):
        it = example()
        it["tolerance"].update(plays=1, enter_bar=1)
        f = features()
        f["stems"]["entries"]["stab"] = [run(44, 48, fall=4.0)]  # enters 12 bars late
        before = intent.summary(intent.gaps(it, f))
        f["stems"]["entries"].pop("stab")
        gs = intent.gaps(it, f)
        after = intent.summary(gs)
        self.assertGreater(after["total"], before["total"])
        # stab is intended silent outside the drop, so its absence there is no gap
        self.assertEqual([g["key"] for g in gs if g["key"].endswith("/stab/plays")], ["drop/stab/plays"])
        # the loop keeps the round where the stab still played (rule c)
        r0 = {"round": 0, "summary": before}
        r1 = {"round": 1, "summary": after, "answer": {"done": False}}
        self.assertEqual(loop.decide(1, r1, r0)[0], "c")

    def test_removing_a_voice_never_lowers_its_gaps(self):
        def stab_gap(f):
            return sum(intent.excess(g) for g in intent.gaps(example(), f) if g["voice"] == "stab")
        f = features()
        f["stems"]["entries"].pop("stab")
        absent = stab_gap(f)
        for on in range(0, 64, 4):
            for off in range(on + 1, 65, 4):
                for rise, fall in ((0.0, 0.0), (4.0, 4.0), (off - on, off - on)):
                    f["stems"]["entries"]["stab"] = [run(on, off, rise, fall)]
                    self.assertGreaterEqual(absent, stab_gap(f), (on, off, rise, fall))

    def test_every_field_maps_to_a_feature(self):
        def paths(obj, prefix=""):
            if isinstance(obj, dict):
                for k, v in obj.items():
                    yield from paths(v, f"{prefix}.{k}" if prefix else k)
            elif isinstance(obj, list) and obj and isinstance(obj[0], dict):
                for v in obj:
                    yield from paths(v, prefix + "[]")
            else:
                yield prefix

        written = {re.sub(r"^tolerance\..*", "tolerance.<quantity>", p) for p in paths(example())}
        self.assertEqual(written, set(intent.FIELDS))
        allowed = ({f"sections[].{k}" for k in intent.SECTION_KEYS} | {f"voices[].runs[].{k}" for k in intent.RUN_KEYS}
                   | {f"payoff.{k}" for k in intent.PAYOFF_KEYS} | {"voices[].voice", "tolerance.<quantity>"})
        self.assertEqual(allowed, set(intent.FIELDS))

    def test_every_feature_is_measured_and_documented(self):
        f = features()
        for field, (feature, quantity) in intent.FIELDS.items():
            self.assertIn(f"`{field.split('.')[0].replace('<quantity>', '')}", DOC)
            if field == "tolerance.<quantity>":
                continue
            self.assertIn(feature.split(".")[0], ("mix", "stems"), field)
            self.assertIn(feature.split(".")[0], f, field)
            if quantity is not None:
                self.assertIn(quantity, intent.QUANTITIES)
        for q in intent.QUANTITIES:
            self.assertIn(f"`{q}`", DOC)
        for field in intent.FIELDS:
            self.assertIn(f"| `{field}", DOC.replace("`payoff.band`, `payoff.band_db`", "`payoff.band` | `payoff.band_db`"))


class MetricsTest(unittest.TestCase):
    def test_informational_metrics(self):
        m = intent.metrics(features(), example())
        self.assertEqual(m["sharpness"]["bass"], [{"on": 20, "off": 48, "rise": 4.0, "fall": 0.0}])
        self.assertEqual([(e["bar"], e["voice"], e["after"]) for e in m["entry_spacing"]],
                         [(0, "kick", 0), (20, "bass", 20), (32, "stab", 12)])
        # entries 0, 0, 20, 32 and exits 48, 48: all but bar 20 on the 8-bar grid
        self.assertEqual(m["grid8"], {"events": 6, "on_grid": 5, "share": 0.83})
        self.assertEqual(m["payoff"]["loudness_lu"], 2.0)
        self.assertEqual(m["payoff"]["sub_db"], 6.0)
        self.assertEqual(m["evolution"][2], {"bar": 32, "change_db": 2.5})
        self.assertEqual(m["kick"], {"voice": "kick", "per_voice": {"bass": {"duck_db": -6.0, "low_vs_kick_db": -8.0}}})


if __name__ == "__main__":
    unittest.main()
