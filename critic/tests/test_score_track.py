"""score_track on synthetic WAVs with a known bar grid. Needs the final K2 model."""
import json
import sys
import tempfile
import unittest
from pathlib import Path

import numpy as np
import soundfile as sf

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import score_track as st  # noqa: E402

SR = 48000
BPM = 120.0            # 1 beat = 0.5 s, 1 bar = 2 s
BEAT = int(SR * 60 / BPM)


def music(bars, seed=0):
    """Stereo float32: per beat a decaying noise burst with its own level and colour, so no
    two beats match (no freeze) and the level is steady (no dropout)."""
    rng = np.random.default_rng(seed)
    out = []
    env = np.exp(-np.arange(BEAT) / (0.08 * SR))
    for _ in range(bars * 4):
        n = rng.standard_normal(BEAT)
        a = rng.uniform(0.0, 0.95)
        n = np.convolve(n, [1, a, a * a], mode="same")
        out.append(0.2 * 10 ** (rng.uniform(-4, 4) / 20) * (n * (0.3 + env)))
    x = np.concatenate(out).astype(np.float32)
    return np.stack([x, x], axis=1)


def bars_slice(b0, b1):
    return slice(b0 * 4 * BEAT, b1 * 4 * BEAT)


class ScoreTrackTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.dir = Path(tempfile.mkdtemp())
        manifest = st.K2_FINAL / "manifest.json"
        assert manifest.exists(), f"final K2 model missing: {manifest}"
        cls.k2 = st.load_k2()

    def wav(self, name, x):
        p = self.dir / name
        sf.write(p, x, SR, subtype="FLOAT")
        return p

    def score(self, path, bars):
        return st.score_track(path, st.score_grid({"tempo_bpm": BPM, "meter": [4, 4], "total_bars": bars}),
                              self.k2)

    def test_score_grid(self):
        g = st.score_grid({"tempo_bpm": 120.0, "meter": [4, 4], "total_bars": 2})
        self.assertEqual(g, [(0.0, 1), (0.5, 2), (1.0, 3), (1.5, 4), (2.0, 1), (2.5, 2), (3.0, 3), (3.5, 4)])
        with self.assertRaises(SystemExit):
            st.score_grid({"tempo_bpm": 120.0, "meter": [3, 4], "total_bars": 2})

    def test_events_shape_and_bars(self):
        x = music(64)
        x[bars_slice(20, 24)] *= 10 ** (-20 / 20)        # dropout: bars 20-23 at -20 dB
        x[bars_slice(41, 53)] = np.tile(x[bars_slice(40, 41)], (12, 1))  # bar 40 looped 12 more times
        p = self.wav("faults.wav", x)
        res = self.score(p, 64)
        for e in res["events"]:
            self.assertEqual(set(e), {"type", "bar", "duration_bars", "strength"})
            self.assertIn(e["type"], ("freeze", "dropout", "jump"))
            self.assertIsInstance(e["bar"], int)
            self.assertIsInstance(e["duration_bars"], int)
            self.assertTrue(0 <= e["strength"] <= 1)
        drop = [e for e in res["events"] if e["type"] == "dropout"]
        self.assertEqual([e["bar"] for e in drop], [20])  # the drop starts at 40 s
        # The comeback is found to within a beat (the next downbeat's attack leaks into the
        # last frames of the beat before it), so the length is 4 bars +- 1, as Phase 0 scored.
        self.assertLessEqual(abs(drop[0]["duration_bars"] - 4), 1)
        fz = [e for e in res["events"] if e["type"] == "freeze"]
        self.assertEqual(len(fz), 1)
        self.assertEqual(fz[0]["bar"], 41)       # the first repeat, at 82 s
        self.assertGreaterEqual(fz[0]["duration_bars"], 11)
        self.assertEqual(fz[0]["strength"], 1.0)  # an exact loop
        self.assertEqual(res["summary"]["bars"], 64)

    def test_deterministic(self):
        x = music(48, seed=1)
        x[bars_slice(30, 34)] *= 0.05
        p = self.wav("det.wav", x)
        a, b = st.dumps(self.score(p, 48)), st.dumps(self.score(p, 48))
        self.assertEqual(a, b)

    def test_short_track_has_no_jumps_and_says_so(self):
        p = self.wav("short.wav", music(8))
        res = self.score(p, 8)
        self.assertFalse(res["summary"]["k2_ran"])
        self.assertEqual(res["summary"]["jump_events"], 0)
        self.assertTrue(any("K2 context" in n for n in res["notes"]))

    def test_silent_mix_is_one_dropout(self):
        p = self.wav("silent.wav", np.zeros((16 * 4 * BEAT, 2), np.float32))
        res = self.score(p, 16)
        self.assertEqual(res["events"], [{"type": "dropout", "bar": 0, "duration_bars": 16, "strength": 1.0}])

    def test_cli(self):
        p = self.wav("cli.wav", music(8, seed=2))
        s = self.dir / "score.json"
        s.write_text(json.dumps({"tempo_bpm": BPM, "meter": [4, 4], "total_bars": 8}))
        out = self.dir / "events.json"
        st.main([str(p), "--score", str(s), "--out", str(out)])
        res = json.loads(out.read_text())
        self.assertEqual(res["schema"], "critic-events/1")
        self.assertEqual(res["features"]["schema"], "critic-features/1")
        self.assertEqual(len(res["features"]["mix"]["blocks"]), 2)
        self.assertIsNone(res["features"]["stems"])
        stems = self.dir / "stems"
        stems.mkdir()
        sf.write(stems / "stem-kick.wav", music(8, seed=2), SR, subtype="FLOAT")
        st.main([str(p), "--score", str(s), "--stems", str(stems), "--out", str(out)])
        self.assertEqual(json.loads(out.read_text())["features"]["stems"]["voices"], ["kick"])
        with self.assertRaises(SystemExit):
            st.main([str(p), "--beats", str(s), "--stems", str(stems), "--out", str(out)])


if __name__ == "__main__":
    unittest.main()
