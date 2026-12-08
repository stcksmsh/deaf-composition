import struct
import tempfile
import unittest
from pathlib import Path

import numpy as np

from composer import gate

SR = 48000
SCORE = {"tempo_bpm": 120.0, "meter": [4, 4], "total_bars": 4}  # 8.0 s
ROSTER = ["kick", "pad"]


def write_wav(path, x, sr=SR):
    """Stereo float32 WAV, as kabl-render writes it."""
    x = np.asarray(x, np.float32)
    if x.ndim == 1:
        x = np.stack([x, x], axis=1)
    body = x.tobytes()
    fmt = struct.pack("<HHIIHH", 3, x.shape[1], sr, sr * 4 * x.shape[1], 4 * x.shape[1], 32)
    Path(path).write_bytes(b"RIFF" + struct.pack("<I", 4 + 8 + len(fmt) + 8 + len(body)) + b"WAVE"
                           + b"fmt " + struct.pack("<I", len(fmt)) + fmt
                           + b"data" + struct.pack("<I", len(body)) + body)


def tone(seconds=8.0, amp=0.5, hz=220.0, phase=0.0):
    n = np.arange(int(seconds * SR))
    return amp * np.sin(2 * np.pi * hz * n / SR + phase)


class GateTest(unittest.TestCase):
    def setUp(self):
        self.dir = Path(tempfile.mkdtemp())

    def render(self, mix=None, stems=None):
        write_wav(self.dir / "mix.wav", tone() if mix is None else mix)
        paths = {}
        for v in ROSTER:
            paths[v] = self.dir / f"{v}.wav"
            write_wav(paths[v], (stems or {}).get(v, tone(amp=0.2)))
        return self.dir / "mix.wav", paths

    def checks(self, failures):
        return [f["check"] for f in failures]

    def test_clean_render_passes(self):
        mix, stems = self.render()
        self.assertEqual(gate.check(mix, stems, SCORE, ROSTER), [])

    def test_silent_mix(self):
        mix, stems = self.render(mix=np.zeros(8 * SR))
        self.assertEqual(self.checks(gate.check(mix, stems, SCORE, ROSTER)), ["silent_mix"])

    def test_one_silent_stem(self):
        mix, stems = self.render(stems={"pad": tone(amp=10 ** (-70 / 20))})
        f = gate.check(mix, stems, SCORE, ROSTER)
        self.assertEqual(self.checks(f), ["silent_stem"])
        self.assertIn("'pad'", f[0]["detail"])

    def test_inter_sample_true_peak(self):
        # fs/4 sine at 45 degrees: samples land at 0.707 of the crest, so the sample peak is
        # about -3.3 dBFS while the true peak is about -0.3 dBTP.
        x = tone(amp=10 ** (-0.3 / 20), hz=SR / 4, phase=np.pi / 4)
        mix, stems = self.render(mix=x)
        self.assertLess(gate.sample_peak_db(x[:, None]), -0.5)
        f = gate.check(mix, stems, SCORE, ROSTER)
        self.assertEqual(self.checks(f), ["true_peak"])
        self.assertAlmostEqual(gate.true_peak_dbtp(x[:, None]), -0.3, delta=0.1)

    def test_runtime_12_percent_long(self):
        mix, stems = self.render(mix=tone(seconds=8.0 * 1.12))
        f = gate.check(mix, stems, SCORE, ROSTER)
        self.assertEqual(self.checks(f), ["runtime"])
        self.assertIn("+12 %", f[0]["detail"])

    def test_missing_roster_stem_names_the_voice(self):
        mix, stems = self.render()
        del stems["kick"]
        f = gate.check(mix, stems, SCORE, ROSTER)
        self.assertEqual(self.checks(f), ["render_failure"])
        self.assertIn("'kick'", f[0]["detail"])

    def test_render_failure(self):
        mix, stems = self.render()
        self.assertEqual(self.checks(gate.check(mix, stems, SCORE, ROSTER, exit_code=1)), ["render_failure"])
        (self.dir / "mix.wav").write_bytes(b"not a wav")
        self.assertEqual(self.checks(gate.check(mix, stems, SCORE, ROSTER)), ["render_failure"])
        self.assertEqual(self.checks(gate.check(self.dir / "none.wav", stems, SCORE, ROSTER)), ["render_failure"])

    def test_unreadable_detail_has_no_path(self):
        _, stems = self.render()
        f = gate.check(self.dir / "none.wav", stems, SCORE, ROSTER)
        self.assertNotIn(str(self.dir), f[0]["detail"])
        self.assertNotIn("none.wav", f[0]["detail"])

    def test_nan_or_inf_samples(self):
        x = tone()
        x[1000] = np.nan
        y = tone(amp=0.2)
        y[5] = np.inf
        mix, stems = self.render(mix=x, stems={"pad": y})
        f = gate.check(mix, stems, SCORE, ROSTER)
        self.assertEqual(self.checks(f), ["invalid_samples", "invalid_samples"])
        self.assertIn("mix", f[0]["detail"])
        self.assertIn("'pad'", f[1]["detail"])
        # runtime is still checked on a file with invalid samples
        mix, stems = self.render(mix=np.full(int(8.0 * 1.12 * SR), np.nan))
        self.assertEqual(self.checks(gate.check(mix, stems, SCORE, ROSTER)), ["invalid_samples", "runtime"])

    def test_zero_frame_files_are_silent(self):
        mix, stems = self.render(stems={"pad": np.zeros(0)})
        f = gate.check(mix, stems, SCORE, ROSTER)
        self.assertEqual(self.checks(f), ["silent_stem"])
        self.assertIn("'pad'", f[0]["detail"])
        mix, stems = self.render(mix=np.zeros(0))
        self.assertEqual(self.checks(gate.check(mix, stems, SCORE, ROSTER)), ["silent_mix", "runtime"])

    def test_float_clipping_is_measured_not_clamped(self):
        x = tone(amp=2.0)
        mix, _ = self.render(mix=x)
        y, sr = gate.read_wav(mix)
        self.assertEqual(sr, SR)
        self.assertAlmostEqual(gate.sample_peak_db(y), 20 * np.log10(2.0), places=3)

    def test_pcm16(self):
        p = self.dir / "pcm.wav"
        x = (tone(seconds=0.1, amp=0.5) * 32767).astype("<i2")
        fmt = struct.pack("<HHIIHH", 1, 1, SR, SR * 2, 2, 16)
        p.write_bytes(b"RIFF" + struct.pack("<I", 36 + x.nbytes) + b"WAVE" + b"fmt " + struct.pack("<I", 16)
                      + fmt + b"data" + struct.pack("<I", x.nbytes) + x.tobytes())
        y, _ = gate.read_wav(p)
        self.assertAlmostEqual(float(np.max(np.abs(y))), 0.5, places=3)

    def test_zero_bit_wav_is_a_render_failure(self):
        mix, stems = self.render()
        fmt = struct.pack("<HHIIHH", 3, 2, SR, 0, 0, 0)
        body = np.zeros(16, np.float32).tobytes()
        mix.write_bytes(b"RIFF" + struct.pack("<I", 4 + 8 + len(fmt) + 8 + len(body)) + b"WAVE"
                        + b"fmt " + struct.pack("<I", len(fmt)) + fmt
                        + b"data" + struct.pack("<I", len(body)) + body)
        f = gate.check(mix, stems, SCORE, ROSTER)
        self.assertEqual(self.checks(f), ["render_failure"])
        self.assertIn("0 bits", f[0]["detail"])


if __name__ == "__main__":
    unittest.main()
