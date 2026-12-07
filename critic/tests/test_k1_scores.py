"""K1 score and statistics functions (pure numpy). Run: cd critic/tests && /secondary/hyst-env/brain/bin/python -m unittest test_k1_scores"""
import sys
import unittest
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import k1_analyze as k  # noqa: E402


class ScoresTest(unittest.TestCase):
    def test_beat_means_bins_and_nan(self):
        beats = [0.0, 1.0, 2.0, 3.0]
        t = [0.0, 0.5, 1.0, 1.5, 2.5]
        v = [1.0, 3.0, np.nan, 4.0, 7.0]
        assert np.allclose(k.beat_means(t, v, beats), [2.0, 4.0, 7.0])
        assert np.isnan(k.beat_means([0.5], [1.0], beats)[1])

    def test_scores_peak_at_a_step(self):
        Z = np.zeros((20, 3))
        Z[10:] = 5.0
        d, c = k.score_deriv(Z), k.score_cp(Z)
        assert np.nanargmax(d) == 10 and d[10] == 5.0
        assert np.nanargmax(c) == 10 and np.isnan(c[:k.CP_W]).all()

    def test_bar_beats_split_each_bar_in_four(self):
        b = k.bar_beats([1.0, 3.0, 4.0], 8.0)
        assert np.allclose(b, [1.0, 1.5, 2.0, 2.5, 3.0, 3.25, 3.5, 3.75, 4.0, 5.0, 6.0, 7.0])
        assert k.bar_of([1.0, 3.0, 4.0], 3.0) == 1 and k.bar_of([1.0, 3.0, 4.0], 0.5) == -1

    def test_event_score_is_max_over_bar_and_its_neighbours(self):
        s = np.arange(40.0)                               # 10 bars of 4 beats
        assert k.event_score(s, 5) == 27.0                # bars 4..6 = beats 16..27
        assert k.event_score(s, 0) is None and k.event_score(s, 9) is None and k.event_score(s, -1) is None
        s[18] = np.nan
        assert k.event_score(s, 5) is None and k.event_score(s, 3) is None
        assert 5 not in k.eligible(s) and 7 in k.eligible(s)

    def test_auc(self):
        assert k.auc([3, 4], [1, 2]) == 1.0
        assert k.auc([1], [1]) == 0.5
        assert k.auc([1, 2], [3, 4]) == 0.0

    def test_colocation_detects_planted_peaks_and_is_seeded(self):
        rng = np.random.default_rng(1)
        files = []
        for _ in range(5):
            s = rng.random(200)                               # 50 bars
            bars = [10, 25, 40]
            s[[4 * b for b in bars]] = 10.0
            files.append((s, bars))
        o, p, n, ex = k.colocation(files, 500, np.random.default_rng(0))
        assert n == 15 and ex == 0 and o == 10.0 and p < 0.01
        flat = [(rng.random(200), [10, 25, 40]) for _ in range(5)]
        p1 = k.colocation(flat, 500, np.random.default_rng(3))[1]
        p2 = k.colocation(flat, 500, np.random.default_rng(3))[1]
        assert p1 == p2 and p1 > 0.01

    def test_freeze_onset_is_the_first_seam(self):
        m = {"versions": [{"id": "x__v0", "bars_s": [0.0, 2.0], "faults": [
            {"type": "freeze", "start_s": 10.0, "end_s": 40.0, "params": {"first_repeat_s": 12.0}},
            {"type": "splice", "start_s": 50.0, "end_s": 50.0, "params": {}}]}]}
        (_, _, ev), = k.load_faults(m)
        assert ev == [(12.0, "freeze"), (40.0, "freeze@end"), (50.0, "splice")]


if __name__ == "__main__":
    unittest.main()
