"""afekt_adapter output shape and time alignment on a short synthetic WAV.

Run with the brain env: cd critic/tests && /secondary/hyst-env/brain/bin/python -m unittest test_k1_adapter
Skipped when the afekt repo, its checkpoint, torch, librosa or soundfile is unavailable (any python but the brain env).
"""
import importlib.util
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

import numpy as np

ADAPTER = Path(__file__).resolve().parents[1] / "afekt_adapter.py"
SR = 44100
DUR = 30.0
STEP_S = 20.0   # silence before, noise after: the RMS input lane must rise here
BPM = 120.0
AFEKT = Path("/secondary/Programming/Github/afekt/scripts")
CKPT = Path("/secondary/hyst-data/brain/b7/ckpt/phase/epoch_006.pt")   # braindump.CKPT
# the adapter runs under the test python, so that must be the afekt brain env (torch, librosa, soundfile)
AVAILABLE = (AFEKT.is_dir() and CKPT.is_file()
             and all(importlib.util.find_spec(m) for m in ("torch", "librosa", "soundfile")))


@unittest.skipUnless(AVAILABLE, "afekt repo, B7 checkpoint, torch, librosa or soundfile not available")
class AdapterTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        import soundfile as sf
        tmp = tempfile.TemporaryDirectory()
        cls.addClassCleanup(tmp.cleanup)
        d = Path(tmp.name)
        rng = np.random.default_rng(0)
        y = np.zeros(int(DUR * SR), np.float32)
        y[int(STEP_S * SR):] = 0.3 * rng.standard_normal(len(y) - int(STEP_S * SR)).astype(np.float32)
        wav, beats, out = d / "syn.wav", d / "beats.json", d / "syn.json"
        sf.write(wav, y, SR)
        beats.write_text(json.dumps({"beats": list(np.arange(0.0, DUR, 60.0 / BPM)), "tempo": BPM}))
        subprocess.run([sys.executable, str(ADAPTER), "--wav", str(wav), "--out", str(out), "--beats", str(beats), "--seed", "0"], check=True)
        cls.dump = json.loads(out.read_text())

    def test_shapes(self):
        dump = self.dump
        T = 1 + int(DUR * SR) // 441          # fast_features frames (centred STFT)
        n = (T * 30 + 99) // 100               # braindump 30 Hz grid
        L = dump["lanes"]
        assert dump["frames"] == T and dump["seed"] == 0
        for k in ("surprisal", "gain", "exponent"):
            assert len(L[k]["t"]) == n and np.array(L[k]["v"], float).shape == (n, 4)
        for k in ("arousal", "selfsimilarity", "input_rms"):
            assert len(L[k]["v"]) == n and len(L[k]["t"]) == n
        assert np.array(L["coherence"]["v"], float).shape == (len(range(0, T - 100 + 1, 10)), 4)
        assert np.array(L["layer_mean_re"]["v"], float).shape == (T, 4)

    def test_timestamps_within_one_frame(self):
        dump = self.dump
        L = dump["lanes"]
        t30 = np.array(L["surprisal"]["t"])
        frames = (10 * np.arange(len(t30))) // 3
        assert np.abs(t30 - frames / 100.0).max() <= 1 / 30          # stamp vs the 100 Hz frame it samples
        assert abs(t30[-1] - DUR) <= 1 / 30
        tc = np.array(L["coherence"]["t"])
        assert np.allclose(np.diff(tc), 0.1) and abs(tc[0] - 1.0) < 1e-9
        t100 = np.array(L["layer_mean_re"]["t"])
        assert np.allclose(np.diff(t100), 0.01) and abs(t100[-1] - DUR) <= 0.01

    def test_audio_event_lands_on_its_timestamp(self):
        dump = self.dump
        L = dump["lanes"]
        t = np.array(L["input_rms"]["t"])
        r = np.array(L["input_rms"]["v"], float)
        onset = t[np.argmax(r > 0.5 * r.max())]
        assert abs(onset - STEP_S) <= 1 / 30, onset

    def test_warmup_is_null_then_finite(self):
        dump = self.dump
        s = np.array(dump["lanes"]["surprisal"]["v"], float)
        t = np.array(dump["lanes"]["surprisal"]["t"])
        assert np.isnan(s[0]).all()
        assert np.isfinite(s[t > 2 * 800 / 100 + 0.1]).all()        # L4 horizon 800 frames: NaN before frame 1599


if __name__ == "__main__":
    unittest.main()
