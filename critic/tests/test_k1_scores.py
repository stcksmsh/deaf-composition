"""K1 score and statistics functions (pure numpy). Run: /secondary/hyst-env/brain/bin/python -m pytest critic/tests/test_k1_scores.py"""
import sys
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import k1_analyze as k  # noqa: E402


def test_beat_means_bins_and_nan():
    beats = [0.0, 1.0, 2.0, 3.0]
    t = [0.0, 0.5, 1.0, 1.5, 2.5]
    v = [1.0, 3.0, np.nan, 4.0, 7.0]
    assert np.allclose(k.beat_means(t, v, beats), [2.0, 4.0, 7.0])
    assert np.isnan(k.beat_means([0.5], [1.0], beats)[1])


def test_scores_peak_at_a_step():
    Z = np.zeros((20, 3))
    Z[10:] = 5.0
    d, c = k.score_deriv(Z), k.score_cp(Z)
    assert np.nanargmax(d) == 10 and d[10] == 5.0
    assert np.nanargmax(c) == 10 and np.isnan(c[:k.CP_W]).all()


def test_event_score_excludes_edges_and_nan():
    s = np.arange(20.0)
    assert k.event_score(s, 10) == 14.0
    assert k.event_score(s, 2) is None and k.event_score(s, 17) is None
    s[8] = np.nan
    assert k.event_score(s, 10) is None
    assert 10 not in k.eligible(s) and 13 in k.eligible(s)


def test_auc():
    assert k.auc([3, 4], [1, 2]) == 1.0
    assert k.auc([1], [1]) == 0.5
    assert k.auc([1, 2], [3, 4]) == 0.0


def test_colocation_detects_planted_peaks_and_is_seeded():
    rng = np.random.default_rng(1)
    files = []
    for _ in range(5):
        s = rng.random(200)
        idx = [40, 100, 160]
        s[idx] = 10.0
        files.append((s, idx))
    o, p, n, ex = k.colocation(files, 500, np.random.default_rng(0))
    assert n == 15 and ex == 0 and o == 10.0 and p < 0.01
    flat = [(rng.random(200), [40, 100, 160]) for _ in range(5)]
    p1 = k.colocation(flat, 500, np.random.default_rng(3))[1]
    p2 = k.colocation(flat, 500, np.random.default_rng(3))[1]
    assert p1 == p2 and p1 > 0.01
