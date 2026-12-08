import json
import tempfile
import unittest
from pathlib import Path

import numpy as np

from composer import report
from composer.tests.test_gate import SR, write_wav

K2_FINAL = Path("/secondary/deaf-composition-data/k2/final/manifest.json")


def busy_events(n=30):
    types = ("freeze", "dropout", "jump")
    ev = [{"type": types[i % 3], "bar": 4 * i, "duration_bars": 0 if i % 3 == 2 else 8,
           "strength": round(0.3 + 0.02 * i, 2)} for i in range(n)]
    return {"schema": "critic-events/1", "events": ev,
            "summary": {"bars": 160, "k2_ran": True, "freeze_events": 10, "freeze_bars": 80,
                        "dropout_events": 10, "dropout_bars": 80, "jump_events": 10},
            "notes": [], "thresholds": {"fz_dist_db": 0.5, "jump_z": 16.0}}


BANDS0 = {"sub": -30.0, "low": -31.5, "lowmid": -40.0, "mid": -42.0, "high": -60.0, "air": -90.0}


def mix_row(**kw):
    return {"lufs": -14.0, "peak_dbfs": -1.2, "crest_db": 9.5, "bands_db": dict(BANDS0), "centroid_hz": 420,
            "width": 0.21, "onsets_per_bar": 8.0, **kw}


def share(*pct):
    return dict(zip(report.BANDS, pct, strict=True))


def features(stems=True):
    """A critic-features/1 dict as critic/features.py writes it: 16 bars, two sections."""
    f = {"schema": "critic-features/1", "bar_seconds": 1.818182, "block_bars": 4, "change_bars": 8,
         "bands_hz": {"sub": [20, 60], "low": [60, 250], "lowmid": [250, 500], "mid": [500, 2000],
                      "high": [2000, 6000], "air": [6000, 20000]},
         "mix": {"track": {"bars": 16, "lufs": -14.2, "st_max_lufs": -12.9, "lra_lu": 4.4, "true_peak_dbtp": -0.9,
                           "peak_dbfs": -1.2},
                 "sections": [{"name": "intro", "start_bar": 0, "bars": 8, "short": False, "st_max_lufs": -20.1,
                               "true_peak_dbtp": -6.0, **mix_row(lufs=-21.5)},
                              {"name": "drop", "start_bar": 8, "bars": 8, "short": False, "st_max_lufs": -12.9,
                               "true_peak_dbtp": -0.9, **mix_row(centroid_hz=None)}],
                 "blocks": [{"bar": 4 * i, **mix_row(lufs=-21.5 + 2 * i)} for i in range(4)],
                 "change": [{"bar": 8, "change_db": 7.3}]},
         "stems": None, "notes": ["no stems given: per-voice data absent"]}
    if stems:
        f["notes"] = []
        kick = {"lufs": -18.0, "centroid_hz": 90}
        f["stems"] = {
            "voices": ["bass", "kick"], "kick": "kick",
            "sections": [{"name": "intro", "start_bar": 0, "kick_onsets_per_bar": 4.0, "kick_ducking": {},
                          "voices": {"bass": {"lufs": None},
                                     "kick": {**kick, "band_share_pct": share(100, 100, 100, 100, 100, None)}}},
                         {"name": "drop", "start_bar": 8, "kick_onsets_per_bar": 4.0,
                          "kick_ducking": {"bass": {"duck_db": -8.2, "low_vs_kick_db": -3.1}},
                          "voices": {"bass": {"lufs": -17.0, "centroid_hz": 70,
                                              "band_share_pct": share(61, 40, 22, 3, 0, None)},
                                     "kick": {**kick, "band_share_pct": share(39, 60, 78, 97, 100, None)}}}],
            "entries": {"bass": [{"on_bar": 8, "off_bar": 16, "rise_bars": 0.0, "fall_bars": 0.25,
                                  "level_in_dbfs": -20.1, "level_out_dbfs": -20.3}],
                        "kick": []}}
    return f


class ReportTest(unittest.TestCase):
    def test_busy_report_shows_everything(self):
        ev = busy_events()
        ev["features"] = features()
        failures = [{"check": "true_peak", "detail": "mix true peak -0.21 dBTP is above -0.5 dBTP "
                                                     "(sample peak -0.80 dBFS)"},
                    {"check": "silent_stem", "detail": "stem 'pad2' is silent (peak -75.0 dBFS)"}]
        rep, txt = report.build(failures, ev)
        self.assertGreater(report.count_numbers(txt), 40)  # no number cap any more
        self.assertIn(report.FREEZE_SENTENCE, txt)
        self.assertEqual(rep["freeze_note"], report.FREEZE_SENTENCE)
        self.assertEqual(len(rep["events"]), len(ev["events"]))
        self.assertEqual([e["bar"] for e in rep["events"]], sorted(e["bar"] for e in ev["events"]))
        self.assertEqual(rep["counts"], {"freeze": 10, "dropout": 10, "jump": 10})
        self.assertIn("Gate: FAIL", txt)
        self.assertIn("- true_peak: mix true peak -0.21 dBTP is above -0.5 dBTP (sample peak -0.80 dBFS)", txt)
        self.assertIn("- silent_stem: stem 'pad2' is silent (peak -75.0 dBFS)", txt)
        self.assertEqual(rep["gate"]["failures"], failures)
        for e in ev["events"]:  # every Phase 0 event is in the text
            span = f" for {e['duration_bars']} bars" if e["type"] != "jump" else ""
            self.assertIn(f"- {e['type']} at bar {e['bar']}{span}, strength {e['strength']:g}\n", txt)
        self.assertIn("Critic over 160 bars: 10 freeze (80 bars), 10 dropout, 10 jump", txt)
        self.assertEqual(rep["features"]["mix"], ev["features"]["mix"])

    def test_feature_layout(self):
        ev = {"events": [], "summary": {"bars": 16}, "notes": [], "features": features()}
        rep, txt = report.build([], ev)
        lines = txt.splitlines()
        self.assertIn("Mix over 16 bars: -14.2 LUFS integrated, short-term max -12.9 LUFS, loudness range 4.4 LU, "
                      "true peak -0.9 dBTP, sample peak -1.2 dBFS.", lines)
        head = lines.index("Sections (stmax = loudest 3 s, LUFS; TP = true peak dBTP; short = under 3 s):")
        self.assertEqual(lines[head + 1].split(), ["section", "stmax", "TP", "LUFS", "peak", "crest", "sub", "low",
                                                   "lowmid", "mid", "high", "air", "centroid", "width", "onsets"])
        self.assertEqual(lines[head + 2].split(), ["intro", "0-8", "-20.1", "-6", "-21.5", "-1.2", "9.5", "-30",
                                                   "-31.5", "-40", "-42", "-60", "-90", "420", "0.21", "8"])
        self.assertEqual(lines[head + 3].split()[13], "-")  # an absent value
        blk = lines.index("Every 4 bars (bar = the block's first bar):")
        self.assertEqual([ln.split()[:2] for ln in lines[blk + 2:blk + 6]],
                         [["0", "-21.5"], ["4", "-19.5"], ["8", "-17.5"], ["12", "-15.5"]])
        self.assertIn("(bar N: the block from N against the one before): 8: 7.3", txt)
        self.assertIn("- drop 8: bass -17 70Hz 61 40 22 3 0 -; kick -18 90Hz 39 60 78 97 100 -", lines)
        self.assertIn("- intro 0: bass -; kick -18 90Hz 100 100 100 100 100 -", lines)
        self.assertIn("- drop 8 (kick 4 onsets/bar): bass duck -8.2 vs kick -3.1", lines)
        self.assertIn("- intro 0 (kick 4 onsets/bar): no other voice sounding", lines)
        self.assertIn("- bass: 8-16 rise 0 fall 0.25 level -20.1 -20.3", lines)
        self.assertIn("- kick: never above -60 dBFS in a bar", lines)
        self.assertEqual(rep["features"]["stems"], ev["features"]["stems"])

    def test_no_stems_and_no_features(self):
        ev = {"events": [], "summary": {"bars": 16}, "notes": [], "features": features(stems=False)}
        _, txt = report.build([], ev)
        self.assertIn("Per-voice data: absent (no stems measured).", txt)
        self.assertIn("Note: no stems given: per-voice data absent", txt)
        self.assertNotIn("Kick ducking", txt)
        rep, txt = report.build([], {"events": [], "summary": {"bars": 16}, "notes": []})
        self.assertIsNone(rep["features"])
        self.assertIn("Features: absent.", txt)

    def test_byte_identical(self):
        ev = busy_events()
        ev["features"] = features()
        a = report.build([{"check": "runtime", "detail": "mix runs 9.0 s"}], ev)
        b = report.build([{"check": "runtime", "detail": "mix runs 9.0 s"}], json.loads(json.dumps(ev)))
        self.assertEqual(a[1], b[1])
        self.assertEqual(json.dumps(a[0], indent=2), json.dumps(b[0], indent=2))

    def test_many_failures_all_shown_without_paths(self):
        root = "/data/run2026-12-07/take 3/0042"
        failures = [{"check": "render_failure", "detail": "renderer exited with status 137"}]
        failures += [{"check": "render_failure",
                      "detail": f"stem 'v{i}' unreadable: {root}/v{i}_48000_32.wav ({root}/v{i}_48000_32.wav "
                                f"truncated at 1234 of 5678 bytes)"} for i in range(10)]
        ev = busy_events()
        ev["notes"] = [f"note {i}: {root}/x{i}.wav has 1 2 3 4 5 6 7 8 9 10" for i in range(6)]
        ev["features"] = features()
        ev["features"]["notes"] = [f"stem read from {root}/v1.wav"]
        rep, txt = report.build(failures, ev)
        self.assertNotIn("/data", txt)
        self.assertNotIn("/data", json.dumps(rep))
        self.assertIn("renderer exited with status 137", txt)
        self.assertEqual(len(rep["gate"]["failures"]), len(failures))
        self.assertIn("- render_failure: stem 'v9' unreadable: <file> truncated at 1234 of 5678 bytes)", txt)
        self.assertEqual(len(rep["notes"]), len(ev["notes"]))
        self.assertEqual(len(rep["events"]), len(ev["events"]))
        self.assertIn("Note: stem read from <file>", txt)

    def test_count_numbers(self):
        self.assertEqual(report.count_numbers({"a": 1, "b": [2.5, True, "pad2 at -3.5 dB, bar 12"]}), 4)

    def test_quiet_report_passes_gate(self):
        rep, txt = report.build([], {"events": [], "summary": {"bars": 64}, "notes": []})
        self.assertTrue(rep["gate"]["pass"])
        self.assertEqual(rep["events"], [])
        self.assertIn("Gate: PASS", txt)
        self.assertIn(report.FREEZE_SENTENCE, txt)

    def test_run_critic_subprocess(self):
        self.assertTrue(report.CRITIC_PY.exists(), f"critic venv missing: {report.CRITIC_PY}")
        self.assertTrue(K2_FINAL.exists(), f"K2 model missing: {K2_FINAL}")
        d = Path(tempfile.mkdtemp())
        rng = np.random.default_rng(0)
        write_wav(d / "mix.wav", 0.1 * rng.standard_normal(16 * SR))  # 8 bars at 120 bpm
        (d / "score.json").write_text(json.dumps({"tempo_bpm": 120.0, "meter": [4, 4], "total_bars": 8}))
        ev = report.run_critic(d / "mix.wav", d / "score.json", d / "events.json")
        self.assertEqual(ev["summary"]["bars"], 8)
        self.assertFalse(ev["summary"]["k2_ran"])
        self.assertEqual(len(ev["features"]["mix"]["blocks"]), 2)
        self.assertIsNone(ev["features"]["stems"])
        (d / "stems").mkdir()
        write_wav(d / "stems" / "stem-kick.wav", 0.1 * rng.standard_normal(16 * SR))
        ev = report.run_critic(d / "mix.wav", d / "score.json", d / "events.json", stems=d / "stems")
        self.assertEqual(ev["features"]["stems"]["voices"], ["kick"])
        _, txt = report.build([], ev)
        self.assertIn("Every 4 bars", txt)


if __name__ == "__main__":
    unittest.main()
