"""Synthetic-audio tests for critic/k2_surprise.py. No reference files needed.

A GRU is trained on music-like synthetic material (random bars, each repeated
1-4 times), then:
a repeated 1-bar loop must give a lower IC variance than varied material, and a
hard cut to unrelated material (filtered noise) must give an IC spike at the cut.
"""
import sys
import unittest
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import k2_surprise as k2  # noqa: E402

SR = 16000
BEAT = 0.5  # 120 bpm


def varied(n_beats, rng):
    """One random note (pitch, level, decay) per beat, plus a kick on each downbeat."""
    n = int(BEAT * SR)
    t = np.arange(n) / SR
    out = []
    for k in range(n_beats):
        f = 110 * 2 ** (rng.integers(0, 36) / 12)
        env = np.exp(-t * rng.uniform(2, 12)) * rng.uniform(0.1, 0.6)
        x = env * np.sin(2 * np.pi * f * t)
        if k % 4 == 0:
            x += 0.5 * np.exp(-t * 30) * np.sin(2 * np.pi * 55 * t)
        out.append(x)
    return np.concatenate(out)


def phrases(n_bars, rng):
    """Music-like material: each random bar is played 1-4 times before the next one."""
    out = []
    while len(out) < n_bars:
        bar = varied(4, rng)
        out.extend([bar] * int(rng.integers(1, 5)))
    return np.concatenate(out[:n_bars])


def bars_for(n_beats):
    return list(np.arange(0, n_beats, 4) * BEAT)


def features(x):
    dur = len(x) / SR
    beats = k2.beat_grid(bars_for(int(round(dur / BEAT))), dur)
    return k2.beat_features(x, SR, beats, dur)


class K2SyntheticTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        rng = np.random.default_rng(0)
        train = [features(phrases(40, rng)) for _ in range(12)]
        cat = np.concatenate(train)
        cls.mean, cls.std = cat.mean(0), cat.std(0) + 1e-6
        cls.model = k2.train_model([(f - cls.mean) / cls.std for f in train], seed=0)
        cls.rng = rng

    def ic(self, x):
        return k2.information_content(self.model, (features(x) - self.mean) / self.std)

    def test_loop_flatter_than_varied(self):
        head = phrases(k2.CONTEXT // 4 + 2, self.rng)
        bar = varied(4, self.rng)
        looped = np.concatenate([head, np.tile(bar, 24)])
        fresh = np.concatenate([head, phrases(24, self.rng)])
        # skip the first 8 bars after the loop starts, when the context is still mixed
        s = k2.CONTEXT + 8 + 32
        var_loop = np.var(self.ic(looped)[s:-1])  # last beat is cut short by the file end
        var_fresh = np.var(self.ic(fresh)[s:-1])
        self.assertLess(var_loop, 0.5 * var_fresh)

    def test_hard_cut_spikes(self):
        a = phrases(k2.CONTEXT // 4 + 8, self.rng)
        noise = self.rng.standard_normal(int(32 * BEAT * SR))
        b = 0.3 * np.convolve(noise, np.ones(4) / 4, mode="same")  # unrelated: low-passed noise
        ic = self.ic(np.concatenate([a, b]))
        cut = k2.CONTEXT + 32
        before = ic[k2.CONTEXT:cut]
        self.assertGreater(ic[cut], np.max(before))
        self.assertGreater(ic[cut], np.median(before) + 5 * np.std(before))


if __name__ == "__main__":
    unittest.main()
