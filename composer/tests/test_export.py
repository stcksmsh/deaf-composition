import json
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import numpy as np

from composer import export
from composer.gate import read_wav

SR = 48000


def rec(brief, seed, events=(), outcome="first_try", mix=None):
    return {"brief": brief, "seed": seed, "run_id": f"phase1-first/{brief}/{seed}", "outcome": outcome,
            "events": [{"type": t, "bar": 0, "duration_bars": 1, "strength": s} for t, s in events], "mix": mix}


def sine(seconds, amp, freq=997.0, channels=2):
    t = np.arange(int(SR * seconds)) / SR
    return np.repeat((amp * np.sin(2 * np.pi * freq * t))[:, None], channels, axis=1)


class SelectTest(unittest.TestCase):
    def pool(self):
        # badness of attempt i is i * 0.1 from dropout and jump; freezes do not count
        recs = [rec("b", i, [("dropout", 0.05 * i), ("jump", 0.05 * i), ("freeze", 1.0)]) for i in range(12)]
        return [*recs, rec("b", 99, outcome="failed")]

    def test_formula_sums_dropout_and_jump_strengths_only(self):
        self.assertAlmostEqual(export.badness(rec("b", 1, [("dropout", 0.6), ("jump", 0.7), ("freeze", 1.0)])), 1.3)
        self.assertEqual(export.badness(rec("b", 1)), 0)

    def test_best_five_are_the_lowest_and_failed_are_left_out(self):
        picks = export.select(self.pool(), seed=0)
        self.assertEqual(len(picks), 10)
        self.assertEqual(sorted(r["seed"] for p, r in picks if p == "best"), [0, 1, 2, 3, 4])
        randoms = [r["seed"] for p, r in picks if p == "random"]
        self.assertEqual(len(randoms), 5)
        self.assertTrue(all(5 <= s <= 11 for s in randoms))
        self.assertNotIn(99, [r["seed"] for _, r in picks])

    def test_shuffle_is_determined_by_the_seed(self):
        order = [[(p, r["seed"]) for p, r in export.select(self.pool(), seed=s)] for s in (7, 7, 8)]
        self.assertEqual(order[0], order[1])
        self.assertNotEqual(order[0], order[2])


class LoudnessTest(unittest.TestCase):
    def test_full_scale_sine_on_one_channel_reads_minus_3_01(self):
        # BS.1770-4: a 0 dBFS 997 Hz sine in the left channel only measures -3.01 LKFS
        x = sine(5, 1.0)
        x[:, 1] = 0
        self.assertAlmostEqual(export.integrated_lufs(x, SR), -3.01, delta=0.05)

    def test_relative_gate_ignores_quiet_passages(self):
        # ungated, 5 s quiet after 5 s loud would read 3 LU lower; only the 0.4 s blocks
        # straddling the join still count
        loud, quiet = sine(5, 0.1), sine(5, 0.001)
        self.assertAlmostEqual(export.integrated_lufs(np.vstack([loud, quiet]), SR),
                               export.integrated_lufs(loud, SR), delta=0.2)

    def test_target_drops_when_a_file_would_peak_over_the_ceiling(self):
        self.assertEqual(export.common_target([(-20.0, -10.0)]), -14.0)
        self.assertAlmostEqual(export.common_target([(-20.0, -10.0), (-30.0, -3.0)]), -28.0)


class MainTest(unittest.TestCase):
    def test_key_maps_every_file_and_files_match_loudness(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp = Path(tmp)
            recs = []
            for i in range(12):
                mix = tmp / f"mix{i}.wav"
                export.write_wav24(mix, sine(3, 0.02 * (i + 1), freq=200 + 50 * i), SR)
                recs.append(rec("b", i, [("jump", 0.01 * i)], mix=str(mix)))
            out = tmp / "listen"
            with mock.patch.object(export, "records", return_value=recs):
                self.assertEqual(export.main(["--seed", "3", "--out", str(out)]), 0)
            key = json.loads((out / "key.json").read_text())
            wavs = sorted(p.name for p in out.glob("*.wav"))
            self.assertEqual(wavs, [f"{i:02d}.wav" for i in range(1, 11)])
            self.assertEqual(sorted(key["files"]), wavs)
            self.assertEqual(len({(f["brief"], f["seed"]) for f in key["files"].values()}), 10)
            measured = [export.integrated_lufs(*read_wav(out / w)) for w in wavs]
            self.assertLessEqual(max(measured) - min(measured), 0.5)
            self.assertAlmostEqual(measured[0], key["target_lufs"], delta=0.05)


if __name__ == "__main__":
    unittest.main()
