"""Synthetic-audio tests for critic/inject_faults.py. No reference files needed.

A ramp (value = source sample index) is rendered through the same plan as the
audio, so every discontinuity in the output can be located to the sample and
compared with the manifest records.
"""
import sys
import unittest
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import inject_faults as fi  # noqa: E402

SR = 8000


def synth_track(nbars=220, contrast=True, seed=1):
    """Noise track with slightly uneven bars (~2 s), a pickup, and 12-bar loud/quiet blocks."""
    rng = np.random.default_rng(seed)
    lengths = 16000 + (np.arange(nbars + 1) % 3) * 137
    db = 3000 + np.concatenate([[0], np.cumsum(lengths)])
    n = int(db[-1]) + 5000
    amp = np.full(n, 0.5)
    if contrast:
        for k in range(nbars + 1):
            if (k // 12) % 2:
                amp[db[k]:db[k + 1] if k + 1 < len(db) else n] = 0.05
    x = rng.standard_normal((n, 2)) * amp[:, None] * 0.3
    return x, db


def rms_db(a):
    return 10 * np.log10(np.mean(a.astype(np.float64) ** 2) + 1e-12)


class FaultPlacementTest(unittest.TestCase):
    def check_version(self, x, db, ops, notes=None):
        db = np.asarray(db)
        ramp = np.arange(len(x), dtype=np.float64)
        r, out_db_r, faults_r = fi.render(ramp, SR, db, ops)
        y0, out_db, faults = fi.render(x, SR, db, ops)
        y = fi.apply_dropouts(y0.copy(), SR, faults)
        self.assertEqual(faults, faults_r)
        np.testing.assert_array_equal(out_db, out_db_r)
        dbset = set(db.tolist())
        # every output downbeat is a source downbeat
        for d in out_db:
            self.assertIn(int(r[d]), dbset)
        # bars in the manifest match the output downbeats
        self.assertEqual(len(y), len(r))

        expected_breaks = set()
        for fr in faults:
            a, b, bar = fr["start_sample"], fr["end_sample"], fr["bar_index"]
            self.assertAlmostEqual(fr["start_s"], a / SR, places=5)
            self.assertAlmostEqual(fr["end_s"], b / SR, places=5)
            self.assertLessEqual(out_db[bar], a)
            self.assertLess(a, out_db[bar + 1])
            self.assertLessEqual(out_db[fr["end_bar_index"]], b)
            p = fr["params"]
            if fr["type"] == "splice":
                expected_breaks.add(a)
                self.assertNotIn(a, set(out_db.tolist()))  # off-bar
                src_before = int(np.searchsorted(db, r[a - 1], side="right")) - 1
                src_after = int(np.searchsorted(db, r[a], side="right")) - 1
                self.assertEqual(src_before, p["src_cut_bar"])
                self.assertEqual(src_after, p["src_target_bar"])
                self.assertGreaterEqual(abs(src_after - src_before), 32)
                self.assertNotIn(int(r[a]), dbset)
            elif fr["type"] == "jump":
                expected_breaks.add(a)
                self.assertEqual(out_db[bar], a)  # on the bar line
                self.assertEqual(r[a], db[p["src_to_bar"]])
                self.assertEqual(r[a - 1] + 1, db[p["src_from_bar"]])
                self.assertGreaterEqual(abs(p["src_to_bar"] - p["src_from_bar"]), 16)
                mono = y.mean(axis=1)
                before = rms_db(mono[out_db[bar - 2]:out_db[bar]])
                after = rms_db(mono[out_db[bar]:out_db[bar + 2]])
                self.assertGreaterEqual(abs(after - before), 6.0)
            elif fr["type"] == "freeze":
                self.assertEqual(out_db[bar], a)
                loop = int(db[p["src_loop_start_bar"] + p["loop_bars"]] - db[p["src_loop_start_bar"]])
                self.assertEqual(b - a, loop * p["copies"])
                self.assertTrue(30.0 <= (b - a) / SR <= 60.0)
                self.assertGreaterEqual(p["copies"], 2)
                for k in range(p["copies"]):
                    seg = r[a + k * loop:a + (k + 1) * loop]
                    np.testing.assert_array_equal(seg, ramp[db[p["src_loop_start_bar"]]:][:loop])
                    if k:
                        expected_breaks.add(a + k * loop)
                self.assertEqual(r[b], db[p["src_loop_start_bar"] + p["loop_bars"]])  # resumes after the loop
            elif fr["type"] == "dropout":
                self.assertEqual(out_db[bar], a)
                self.assertEqual(out_db[bar + 4], b)
                self.assertEqual(fr["end_bar_index"], bar + 4)
                np.testing.assert_array_equal(y[a - 1], y0[a - 1])  # untouched right up to the edge
                np.testing.assert_array_equal(y[b], y0[b])
                if p["mode"] == "gain":
                    np.testing.assert_allclose(y[a:b], y0[a:b] * 10 ** (-18 / 20))
                else:
                    spec = lambda s: np.abs(np.fft.rfft(s.mean(axis=1))) ** 2  # noqa: E731
                    f = np.fft.rfftfreq(b - a, 1 / SR)
                    low = f < 150
                    drop = 10 * np.log10(spec(y[a:b])[low].sum() / spec(y0[a:b])[low].sum())
                    self.assertLess(drop, -20)
        breaks = set((np.nonzero(np.diff(r) != 1)[0] + 1).tolist())
        self.assertEqual(breaks, expected_breaks)
        for prev, nxt in zip(faults, faults[1:]):
            self.assertGreaterEqual(nxt["bar_index"] - prev["end_bar_index"], 16)
        return faults

    def test_each_type_lands_at_recorded_bar(self):
        x, db = synth_track()
        seen = set()
        for seed in range(12):
            for types in (["splice", "jump", "freeze"], ["dropout", "splice", "jump"],
                          ["freeze", "dropout"], ["jump", "dropout", "freeze"]):
                ops, notes, _ = fi.plan_version(x, SR, db, np.random.default_rng(seed), types)
                self.assertEqual([o["type"] for o in ops], types, notes)
                for fr in self.check_version(x, db, ops):
                    seen.add((fr["type"], fr["params"].get("mode")))
        self.assertEqual(seen, {("splice", None), ("jump", None), ("freeze", None),
                                ("dropout", "gain"), ("dropout", "lowcut")})

    def test_random_versions(self):
        x, db = synth_track()
        for seed in range(20):
            y, out_db, faults, notes, requested = fi.make_version(x, SR, db, np.random.default_rng(seed))
            self.assertIn(len(faults), (2, 3))
            self.assertEqual(len({f["type"] for f in faults}), len(faults))
            ops, _, _ = fi.plan_version(x, SR, db, np.random.default_rng(seed))
            self.check_version(x, db, ops)

    def test_same_seed_same_output(self):
        x, db = synth_track()
        a = fi.make_version(x, SR, db, np.random.default_rng([0, 7, 1]))
        b = fi.make_version(x, SR, db, np.random.default_rng([0, 7, 1]))
        np.testing.assert_array_equal(a[0], b[0])
        self.assertEqual(a[2], b[2])

    def test_no_contrast_substitutes_jump(self):
        x, db = synth_track(contrast=False)
        ops, notes, requested = fi.plan_version(x, SR, db, np.random.default_rng(0), ["jump", "freeze"])
        self.assertNotIn("jump", [o["type"] for o in ops])
        self.assertEqual(len(ops), 2)
        self.assertTrue(any("jump substituted" in n for n in notes))
        self.check_version(x, db, ops)

    def test_short_track_places_what_fits(self):
        x, db = synth_track(nbars=40)
        ops, notes, _ = fi.plan_version(x, SR, db, np.random.default_rng(0), ["dropout", "freeze", "jump"])
        self.assertGreaterEqual(len(ops), 1)
        self.assertLess(len(ops), 3)
        self.assertTrue(any("dropped" in n for n in notes))
        self.check_version(x, db, ops)
        x, db = synth_track(nbars=10)
        ops, notes, _ = fi.plan_version(x, SR, db, np.random.default_rng(0), ["dropout", "splice"])
        self.assertEqual(ops, [])
        self.assertTrue(any("skipped" in n for n in notes))


if __name__ == "__main__":
    unittest.main()
