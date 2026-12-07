"""Synthetic-audio tests for critic/k0_detect.py with the tuned PARAMS.

Tracks are built at 120 BPM in 4/4 (2 s bars) from a kick, hats, a snare and a
pad, with per-bar random variation so that only an injected freeze repeats
exactly. The detector gets the nominal beat grid (what an ideal tracker would
report), so these tests exercise the features and thresholds, not madmom; the
glitch test passes the true, stumbling grid of a spliced output instead.
"""
import sys
import unittest
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import k0_detect as k0  # noqa: E402

SR = k0.SR
BEAT = 0.5
BAR = 4 * BEAT


def _tone(freqs, n, rng, bright):
    t = np.arange(n) / SR
    x = sum(np.sin(2 * np.pi * f * h * t + rng.uniform(0, 6.3)) / h ** (2 - bright)
            for f in freqs for h in range(1, 8))
    return x / (len(freqs) * 3)


def section_bar(kind, rng):
    """One 2 s bar of section A or B; every call differs a little (random hat
    accents, a random lead note), like a played or sequenced track."""
    n = int(BAR * SR)
    x = np.zeros(n)
    t = np.arange(int(0.25 * SR)) / SR
    kick = np.sin(2 * np.pi * (50 + 80 * np.exp(-t * 30)) * t) * np.exp(-t * 12)
    for b in range(4):
        s = int(b * BEAT * SR)
        x[s:s + len(kick)] += kick
        h = int((b + 0.5) * BEAT * SR)
        hl = int(0.05 * SR)
        x[h:h + hl] += rng.standard_normal(hl) * np.exp(-np.arange(hl) / SR * 80) * rng.uniform(0.1, 0.3)
    if kind == "A":
        pad = _tone([130.8, 164.8, 196.0], n, rng, 0.0)
        lead = 523.3 * 2 ** (rng.integers(0, 5) / 12)
    else:
        pad = _tone([185.0, 233.1, 277.2], n, rng, 1.0)
        lead = 880.0 * 2 ** (rng.integers(0, 5) / 12)
        for b in (1, 3):  # snare
            s, sl = int(b * BEAT * SR), int(0.15 * SR)
            x[s:s + sl] += rng.standard_normal(sl) * np.exp(-np.arange(sl) / SR * 25) * 0.5
        x += rng.standard_normal(n) * 0.05
    tl = np.arange(int(BEAT * SR)) / SR
    s = int(rng.integers(0, 4) * BEAT * SR)
    x[s:s + len(tl)] += 0.3 * np.sin(2 * np.pi * lead * tl) * np.exp(-tl * 4)
    return x + 0.4 * pad + 0.02 * rng.standard_normal(n)  # noise bed: no band sits at the floor


def track(kinds, seed=0):
    rng = np.random.default_rng(seed)
    return np.concatenate([section_bar(c, rng) for c in kinds]) * 0.5


def analyse(y):
    dur = len(y) / SR
    nbeats = int(dur / BEAT)
    grid = {"beats": [[i * BEAT, i % 4 + 1] for i in range(nbeats)]}
    fr = k0.frame_features(y.astype(np.float32))
    fr["duration"] = np.float64(dur)
    return k0.beat_analysis(fr, grid)


def flagged_near(flags, t, types=None, onset=True):
    """A flag within +-1 bar of time t."""
    return [f for f in flags if abs(np.floor(f["t"] / BAR) - np.floor(t / BAR)) <= 1
            and (types is None or f["type"] in types) and f["onset"] == onset]


class K0SyntheticTest(unittest.TestCase):
    def test_hard_splice_flagged(self):
        a, b = track("A" * 40, seed=1), track("B" * 40, seed=2)
        cut_a, cut_b = int(20.6 * BAR * SR), int(12.3 * BAR * SR)
        y = np.concatenate([a[:cut_a], b[cut_b:]])
        flags = k0.detect(analyse(y))
        self.assertTrue(flagged_near(flags, cut_a / SR), flags)

    def test_offbar_splice_flagged_by_glitch(self):
        """A splice inside one section, off-bar on both sides, given its true (stumbling)
        beat grid: the glitch cue flags it; with glitch skipped no glitch flag remains."""
        a, b = track("A" * 40, seed=11), track("A" * 40, seed=12)
        cut_t, src_t = 20.6 * BAR, 12.45 * BAR
        y = np.concatenate([a[:int(cut_t * SR)], b[int(src_t * SR):]])
        n_a = int(np.ceil(cut_t / BEAT))
        k0_b = int(np.ceil(src_t / BEAT))
        beats = [[i * BEAT, i % 4 + 1] for i in range(n_a)]
        beats += [[cut_t + k * BEAT - src_t, k % 4 + 1] for k in range(k0_b, int((len(b) / SR) / BEAT))]
        fr = k0.frame_features(y.astype(np.float32))
        fr["duration"] = np.float64(len(y) / SR)
        an = k0.beat_analysis(fr, {"beats": beats})
        self.assertTrue(flagged_near(k0.detect(an), cut_t, {"glitch"}))
        self.assertFalse(flagged_near(k0.detect(an, skip=("glitch",)), cut_t, {"glitch"}))

    def test_dropout_flagged(self):
        y = track("A" * 36, seed=3)
        s, e = int(16 * BAR * SR), int(20 * BAR * SR)
        y[s:e] *= 10 ** (-18 / 20)
        flags = k0.detect(analyse(y))
        self.assertTrue(flagged_near(flags, 16 * BAR, {"dropout"}), flags)
        self.assertTrue(flagged_near(flags, 20 * BAR, {"dropout"}, onset=False), flags)

    def test_freeze_flagged(self):
        rng = np.random.default_rng(4)
        loop = section_bar("A", rng)
        y = np.concatenate([track("A" * 16, seed=5), np.tile(loop * 0.5, 20), track("A" * 16, seed=6)])
        flags = k0.detect(analyse(y))
        self.assertTrue(flagged_near(flags, 17 * BAR, {"freeze"}), flags)  # first seam

    def test_ramped_transition_not_flagged(self):
        """A switch from A to B at a bar line, prepared by an 8-bar riser, is not a fault;
        the same switch without the riser is flagged (so the ramp is what saves it)."""
        a, b = track("A" * 32, seed=7), track("B" * 16, seed=8)
        sw = int(32 * BAR * SR)
        plain = np.concatenate([a, b])
        n = int(8 * BAR * SR)
        t = np.arange(n) / SR
        riser = np.random.default_rng(9).standard_normal(n) * (t / t[-1]) ** 2 * 0.5
        riser = np.diff(np.r_[0, riser]) * (0.2 + t / t[-1])  # brightening, rising noise
        ramped = plain.copy()
        ramped[sw - n:sw] += riser
        ramped[sw - n:sw] *= np.linspace(0.5, 1.4, n)  # and a level ramp
        self.assertTrue(flagged_near(k0.detect(analyse(plain)), 32 * BAR, {"cut"}))
        flags = k0.detect(analyse(ramped))
        self.assertFalse([f for f in flags if 30 * BAR <= f["t"] <= 34 * BAR], flags)


if __name__ == "__main__":
    unittest.main()
