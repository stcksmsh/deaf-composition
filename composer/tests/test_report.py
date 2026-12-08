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


def arrays(obj):
    if isinstance(obj, list):
        yield obj
        for v in obj:
            yield from arrays(v)
    elif isinstance(obj, dict):
        for v in obj.values():
            yield from arrays(v)


class ReportTest(unittest.TestCase):
    def test_busy_report_is_compact(self):
        ev = busy_events()
        failures = [{"check": "true_peak", "detail": "mix true peak -0.21 dBTP is above -0.5 dBTP "
                                                     "(sample peak -0.80 dBFS)"},
                    {"check": "silent_stem", "detail": "stem 'pad2' is silent (peak -75.0 dBFS)"}]
        rep, txt = report.build(failures, ev)
        self.assertLessEqual(report.count_numbers(rep), 40)
        self.assertLessEqual(report.count_numbers(txt), 40)
        self.assertIn(report.FREEZE_SENTENCE, txt)
        self.assertEqual(rep["freeze_note"], report.FREEZE_SENTENCE)
        self.assertTrue(all(len(a) <= len(ev["events"]) for a in arrays(rep)))
        self.assertGreater(rep["events_not_shown"], 0)
        self.assertEqual(len(rep["events"]) + rep["events_not_shown"], len(ev["events"]))
        # the strongest events are kept, listed by bar
        kept = min(e["strength"] for e in rep["events"])
        self.assertTrue(all(e["strength"] <= kept for e in ev["events"] if e not in rep["events"]))
        self.assertEqual([e["bar"] for e in rep["events"]], sorted(e["bar"] for e in rep["events"]))
        self.assertIn("Gate: FAIL", txt)
        self.assertIn("freeze at bar", txt)

    def test_many_failures_stay_within_budget(self):
        root = "/data/run2026-12-07/take 3/0042"
        failures = [{"check": "render_failure", "detail": "renderer exited with status 137"}]
        failures += [{"check": "render_failure",
                      "detail": f"stem 'v{i}' unreadable: {root}/v{i}_48000_32.wav ({root}/v{i}_48000_32.wav "
                                f"truncated at 1234 of 5678 bytes)"} for i in range(10)]
        ev = busy_events()
        ev["notes"] = [f"note {i}: {root}/x{i}.wav has 1 2 3 4 5 6 7 8 9 10" for i in range(6)]
        rep, txt = report.build(failures, ev)
        self.assertLessEqual(report.count_numbers(rep), 40)
        self.assertLessEqual(report.count_numbers(txt), 40)
        self.assertNotIn("/data", txt)
        self.assertNotIn("/data", json.dumps(rep))
        self.assertIn("renderer exited with status 137", txt)
        shown = rep["gate"]["failures"]
        self.assertLessEqual(len(shown), report.MAX_FAILURES)
        self.assertEqual(len(shown) + rep["gate"]["failures_not_shown"], len(failures))
        self.assertIn(f"+{rep['gate']['failures_not_shown']} more failures", txt)
        self.assertEqual(len(rep["notes"]) + rep["notes_not_shown"], len(ev["notes"]))
        self.assertEqual(len(rep["events"]) + rep["events_not_shown"], len(ev["events"]))

    def test_count_numbers(self):
        self.assertEqual(report.count_numbers({"a": 1, "b": [2.5, True, "pad2 at -3.5 dB, bar 12"]}), 4)

    def test_quiet_report_passes_gate(self):
        rep, txt = report.build([], {"events": [], "summary": {"bars": 64}, "notes": []})
        self.assertTrue(rep["gate"]["pass"])
        self.assertEqual(rep["events_not_shown"], 0)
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


if __name__ == "__main__":
    unittest.main()
