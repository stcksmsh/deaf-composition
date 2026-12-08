"""critic/features.py on synthetic signals with known answers."""
import json
import sys
import tempfile
import unittest
from pathlib import Path

import numpy as np
import soundfile as sf

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import features as ft  # noqa: E402

SR = 48000
BPM = 120.0                # 1 bar = 2 s
BAR = 2 * SR
BEAT = BAR // 4

MIX_KEYS = {"lufs", "peak_dbfs", "crest_db", "bands_db", "centroid_hz", "width", "onsets_per_bar"}
SECTION_KEYS = MIX_KEYS | {"name", "start_bar", "bars", "short", "st_max_lufs", "true_peak_dbtp"}
TRACK_KEYS = {"lufs", "st_max_lufs", "lra_lu", "true_peak_dbtp", "peak_dbfs", "bars"}


def score(bars, sections=None):
    s = {"tempo_bpm": BPM, "meter": [4, 4], "total_bars": bars}
    if sections:
        s["sections"] = [{"name": n, "start_bar": a, "bars": b} for n, a, b in sections]
    return s


def sine(bars, hz=1000.0, amp=0.1, phase=0.0):
    n = np.arange(bars * BAR)
    return amp * np.sin(2 * np.pi * hz * n / SR + phase)


def band_noise(bars, lo, hi, seed=0, amp=0.1):
    """White noise kept only between lo and hi Hz, scaled to RMS amp."""
    rng = np.random.default_rng(seed)
    spec = np.fft.rfft(rng.standard_normal(bars * BAR))
    f = np.fft.rfftfreq(bars * BAR, 1 / SR)
    spec[(f < lo) | (f >= hi)] = 0
    y = np.fft.irfft(spec, bars * BAR)
    return amp * y / np.sqrt(np.mean(y ** 2))


def clicks(bars, per_bar, amp=0.5):
    y = np.zeros(bars * BAR)
    burst = amp * np.exp(-np.arange(480) / 60.0) * np.random.default_rng(1).standard_normal(480)
    for k in range(bars * per_bar):
        a = k * BAR // per_bar
        y[a:a + 480] += burst
    return y


def kick_and_bass(bars, ducked):
    """A kick stem (60 Hz thump on every beat) and a 45 Hz bass that dips for 80 ms after each
    kick when ducked."""
    t = np.arange(BEAT) / SR
    thump = 0.5 * np.sin(2 * np.pi * 60 * t) * np.exp(-t / 0.08)
    kick = np.tile(thump, bars * 4)
    bass = 0.2 * np.sin(2 * np.pi * 45 * np.arange(bars * BAR) / SR)
    if ducked:
        g = np.ones(BEAT)
        g[:int(0.08 * SR)] = 0.05
        g[int(0.08 * SR):int(0.15 * SR)] = np.linspace(0.05, 1, int(0.15 * SR) - int(0.08 * SR))
        bass *= np.tile(g, bars * 4)
    return kick, bass


class FeaturesTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.dir = Path(tempfile.mkdtemp())

    def wav(self, name, x, folder=None):
        d = self.dir / (folder or "")
        d.mkdir(parents=True, exist_ok=True)
        x = np.asarray(x, np.float32)
        if x.ndim == 1:
            x = np.stack([x, x], axis=1)
        sf.write(d / name, x, SR, subtype="FLOAT")
        return d / name

    def run_ft(self, x, sc, stems=None, name="mix.wav"):
        folder = None
        if stems is not None:
            folder = f"stems-{name}"
            for v, y in stems.items():
                self.wav(f"stem-{v}.wav", y, folder)
        return ft.features(self.wav(name, x), sc, self.dir / folder if folder else None)

    def test_minus_20_lufs_1k_sine(self):
        f = self.run_ft(sine(16), score(16, [("a", 0, 8), ("b", 8, 8)]), name="sine.wav")
        m = f["mix"]
        self.assertEqual(set(m["track"]), TRACK_KEYS)
        self.assertAlmostEqual(m["track"]["lufs"], -20.0, delta=0.1)
        self.assertAlmostEqual(m["track"]["st_max_lufs"], -20.0, delta=0.1)
        self.assertAlmostEqual(m["track"]["lra_lu"], 0.0, delta=0.1)
        self.assertAlmostEqual(m["track"]["peak_dbfs"], -20.0, delta=0.05)
        self.assertAlmostEqual(m["track"]["true_peak_dbtp"], -20.0, delta=0.05)
        for s in m["sections"]:
            self.assertEqual(set(s), SECTION_KEYS)
            self.assertAlmostEqual(s["lufs"], -20.0, delta=0.1)
            self.assertAlmostEqual(s["st_max_lufs"], -20.0, delta=0.1)
            self.assertFalse(s["short"])
        self.assertEqual([b["bar"] for b in m["blocks"]], [0, 4, 8, 12])
        for b in m["blocks"]:
            self.assertEqual(set(b), MIX_KEYS | {"bar"})
            self.assertAlmostEqual(b["lufs"], -20.0, delta=0.1)
            self.assertAlmostEqual(b["crest_db"], 3.0, delta=0.1)        # a sine: peak over RMS = sqrt 2
            self.assertAlmostEqual(b["bands_db"]["mid"], -23.0, delta=0.2)  # mean square 0.005
            self.assertLess(max(v for k, v in b["bands_db"].items() if k != "mid"), -60)
            self.assertAlmostEqual(b["centroid_hz"], 1000, delta=15)
            self.assertEqual(b["width"], 0.0)
            self.assertLessEqual(b["onsets_per_bar"], 0.25)  # at most the start of the tone
        self.assertEqual(f["stems"], None)
        self.assertIn("no stems given: per-voice data absent", f["notes"])

    def test_band_limited_noise_lands_in_its_band(self):
        for name, lo, hi in ft.BANDS:
            with self.subTest(band=name):
                f = self.run_ft(band_noise(8, lo, hi), score(8), name=f"noise-{name}.wav")
                b = f["mix"]["sections"][0]["bands_db"]
                self.assertAlmostEqual(b[name], -20.0, delta=0.5)  # all of the RMS 0.1 noise
                others = max(v for k, v in b.items() if k != name)
                self.assertLess(others, b[name] - 15)
                c = f["mix"]["sections"][0]["centroid_hz"]
                self.assertTrue(lo * 0.8 <= c <= hi, c)

    def test_true_peak_between_samples(self):
        # fs/4 at 45 degrees: every sample sits at 0.707 of the waveform's peak
        x = sine(8, hz=SR / 4, amp=0.5, phase=np.pi / 4)
        t = self.run_ft(x, score(8), name="tp.wav")["mix"]["track"]
        self.assertAlmostEqual(t["peak_dbfs"], 20 * np.log10(0.5 * np.sqrt(0.5)), delta=0.05)
        self.assertAlmostEqual(t["true_peak_dbtp"], 20 * np.log10(0.5), delta=0.3)

    def test_stereo_width(self):
        a, b = band_noise(8, 100, 8000, seed=1), band_noise(8, 100, 8000, seed=2)
        for x, want in ((np.stack([a, a], 1), 0.0), (np.stack([a, b], 1), 0.5), (np.stack([a, -a], 1), 1.0)):
            f = self.run_ft(x, score(8), name=f"width{want}.wav")
            self.assertAlmostEqual(f["mix"]["sections"][0]["width"], want, delta=0.02)

    def test_onset_density(self):
        for per_bar in (4, 8):
            f = self.run_ft(clicks(8, per_bar), score(8), name=f"clicks{per_bar}.wav")
            for b in f["mix"]["blocks"]:
                self.assertEqual(b["onsets_per_bar"], per_bar)

    def test_step_change_at_bar_8(self):
        x = np.concatenate([band_noise(8, 60, 250), band_noise(24, 2000, 6000, seed=3)])
        ch = self.run_ft(x, score(32), name="step.wav")["mix"]["change"]
        self.assertEqual([c["bar"] for c in ch], [8, 16, 24])
        self.assertGreater(ch[0]["change_db"], 20)
        self.assertLess(ch[1]["change_db"], 1)
        self.assertLess(ch[2]["change_db"], 1)

    def test_short_track_and_short_section(self):
        x = band_noise(8, 100, 8000)
        f = self.run_ft(x, score(8, [("hit", 0, 1), ("rest", 1, 7)]), name="short.wav")
        hit = f["mix"]["sections"][0]
        self.assertTrue(hit["short"])
        self.assertIsNone(hit["st_max_lufs"])
        self.assertIsNotNone(hit["lufs"])
        self.assertFalse(f["mix"]["sections"][1]["short"])
        self.assertEqual(f["mix"]["change"], [])
        self.assertTrue(any("short-term" in n and "hit" in n for n in f["notes"]))
        self.assertTrue(any("no change measure" in n for n in f["notes"]))

    def test_silent_mix(self):
        f = self.run_ft(np.zeros(8 * BAR), score(8), name="silent.wav")
        t = f["mix"]["track"]
        self.assertIsNone(t["lufs"])
        self.assertIsNone(t["peak_dbfs"])
        s = f["mix"]["sections"][0]
        self.assertIsNone(s["lufs"])
        self.assertIsNone(s["crest_db"])
        self.assertEqual(s["bands_db"]["mid"], ft.FLOOR_DB)
        self.assertTrue(any("silent mix" in n for n in f["notes"]))
        json.dumps(f, allow_nan=False)

    def test_per_voice_loudness_and_band_share(self):
        kick, bass = kick_and_bass(8, ducked=False)
        hat = band_noise(8, 6000, 20000, seed=4, amp=0.05)
        stems = {"kick": kick, "bass": bass, "hat": np.r_[np.zeros(4 * BAR), hat[:4 * BAR]]}
        f = self.run_ft(kick + bass + stems["hat"], score(8, [("a", 0, 4), ("b", 4, 4)]), stems, name="voices.wav")
        st = f["stems"]
        self.assertEqual(st["voices"], ["bass", "hat", "kick"])
        a, b = st["sections"]
        self.assertIsNone(a["voices"]["hat"]["lufs"])
        self.assertIsNotNone(b["voices"]["hat"]["lufs"])
        self.assertGreater(b["voices"]["hat"]["band_share_pct"]["air"], 95)
        self.assertGreater(a["voices"]["bass"]["band_share_pct"]["sub"], 50)  # 45 Hz: the sub band
        self.assertGreater(a["voices"]["kick"]["band_share_pct"]["low"], 50)  # 60 Hz: the low band
        self.assertGreater(b["voices"]["hat"]["centroid_hz"], 6000)

    def test_kick_ducking(self):
        for ducked in (True, False):
            kick, bass = kick_and_bass(8, ducked)
            f = self.run_ft(kick + bass, score(8), {"kick": kick, "bass": bass}, name=f"duck{ducked}.wav")
            sec = f["stems"]["sections"][0]
            self.assertEqual(f["stems"]["kick"], "kick")
            self.assertEqual(sec["kick_onsets_per_bar"], 4)
            d = sec["kick_ducking"]["bass"]["duck_db"]
            if ducked:
                self.assertLess(d, -10)
            else:
                self.assertAlmostEqual(d, 0.0, delta=1.0)
            self.assertNotIn("kick", sec["kick_ducking"])

    def test_no_kick_stem(self):
        f = self.run_ft(sine(8), score(8), {"pad": sine(8)}, name="nokick.wav")
        self.assertIsNone(f["stems"]["kick"])
        self.assertNotIn("kick_ducking", f["stems"]["sections"][0])
        self.assertTrue(any("kick ducking absent" in n for n in f["notes"]))

    def test_hard_cut_and_fade_in(self):
        noise = band_noise(16, 100, 8000, seed=5, amp=0.2)
        cut = np.r_[np.zeros(4 * BAR), noise[4 * BAR:12 * BAR], np.zeros(4 * BAR)]
        ramp = np.r_[np.zeros(4 * BAR), np.linspace(0, 1, 4 * BAR), np.ones(4 * BAR), np.linspace(1, 0, 4 * BAR)]
        fade = noise * ramp
        f = self.run_ft(cut + fade, score(16), {"cut": cut, "fade": fade}, name="shape.wav")
        e = f["stems"]["entries"]
        self.assertEqual(len(e["cut"]), 1)
        c = e["cut"][0]
        self.assertEqual((c["on_bar"], c["off_bar"]), (4, 12))
        self.assertEqual((c["rise_bars"], c["fall_bars"]), (0.0, 0.0))
        self.assertEqual(len(e["fade"]), 1)
        d = e["fade"][0]
        self.assertEqual(d["on_bar"], 4)
        self.assertGreaterEqual(d["rise_bars"], 2.5)  # a linear 4-bar fade reaches -3 dB at 2.8 bars
        self.assertLessEqual(d["rise_bars"], 4.0)
        self.assertGreaterEqual(d["fall_bars"], 2.5)

    def test_deterministic(self):
        kick, bass = kick_and_bass(16, ducked=True)
        sc = score(16, [("a", 0, 8), ("b", 8, 8)])
        a = json.dumps(self.run_ft(kick + bass, sc, {"kick": kick, "bass": bass}, name="det.wav"), sort_keys=True)
        b = json.dumps(self.run_ft(kick + bass, sc, {"kick": kick, "bass": bass}, name="det.wav"), sort_keys=True)
        self.assertEqual(a, b)


if __name__ == "__main__":
    unittest.main()
