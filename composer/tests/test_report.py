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

    def test_count_numbers(self):
        self.assertEqual(report.count_numbers({"a": 1, "b": [2.5, True, "pad2 at -3.5 dB, bar 12"]}), 4)

    def test_quiet_report_passes_gate(self):
        rep, txt = report.build([], {"events": [], "summary": {"bars": 64}, "notes": []})
        self.assertTrue(rep["gate"]["pass"])
        self.assertEqual(rep["events_not_shown"], 0)
        self.assertIn(report.FREEZE_SENTENCE, txt)

    @unittest.skipUnless(report.CRITIC_PY.exists() and K2_FINAL.exists(), "critic venv or K2 model missing")
    def test_run_critic_subprocess(self):
        d = Path(tempfile.mkdtemp())
        rng = np.random.default_rng(0)
        write_wav(d / "mix.wav", 0.1 * rng.standard_normal(16 * SR))  # 8 bars at 120 bpm
        (d / "score.json").write_text(json.dumps({"tempo_bpm": 120.0, "meter": [4, 4], "total_bars": 8}))
        ev = report.run_critic(d / "mix.wav", d / "score.json", d / "events.json")
        self.assertEqual(ev["summary"]["bars"], 8)
        self.assertFalse(ev["summary"]["k2_ran"])


if __name__ == "__main__":
    unittest.main()
