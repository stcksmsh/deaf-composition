"""composer.mix: spec checks without REAPER, then real headless REAPER renders of synthetic stems."""
import hashlib
import json
import re
import struct
import subprocess
import tempfile
import threading
import unittest
from pathlib import Path

import numpy as np

from composer import export, mix
from composer.gate import read_wav, true_peak_dbtp

SR = 48000
KICK_EVERY = 1.0  # s; the bass has released fully before the next kick


def write_stem(path, x):
    """A 48 kHz stereo float32 WAV, the format kabl-render writes stems in."""
    data = np.stack([x, x], 1).astype("<f4").tobytes()
    body = (b"WAVE" + b"fmt " + struct.pack("<IHHIIHH", 16, 3, 2, SR, SR * 8, 8, 32)
            + b"data" + struct.pack("<I", len(data)) + data)
    Path(path).write_bytes(b"RIFF" + struct.pack("<I", len(body)) + body)


def kick(seconds, amp=0.8):
    x = np.zeros(int(SR * seconds))
    t = np.arange(int(0.2 * SR)) / SR
    hit = amp * np.sin(2 * np.pi * (50 * t + 100 / 30 * (1 - np.exp(-t * 30)))) * np.exp(-t * 15)
    for k in range(int(seconds / KICK_EVERY)):
        s = int(k * KICK_EVERY * SR)
        x[s:s + len(hit)] = hit
    return x


def sine(seconds, hz=110.0, amp=0.3):
    return amp * np.sin(2 * np.pi * hz * np.arange(int(SR * seconds)) / SR)


def rms_db(x):
    return 10 * np.log10(np.mean(x ** 2) + 1e-20)


def sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def dips(y, kicks):
    """Per kick after the first: how far y falls within 50 ms of the kick, against the 20 ms
    just before it."""
    w = int(0.020 * SR)
    out = []
    for k in range(1, kicks):
        s = int(k * KICK_EVERY * SR)
        before = rms_db(y[s - w:s])
        after = min(rms_db(y[a:a + w]) for a in range(s, s + int(0.050 * SR) - w + 1, w // 4))
        out.append(before - after)
    return out


class SpecTest(unittest.TestCase):
    def test_defaults_fill_and_absent_voices_are_neutral(self):
        s = mix.check_spec({}, ["kick", "bass"])
        self.assertEqual(s["key"], "kick")
        self.assertEqual(s["voices"]["bass"]["level_db"], 0.0)
        self.assertIsNone(s["voices"]["bass"]["duck"])
        self.assertEqual(s["master"]["target_lufs"], -14.0)
        self.assertEqual(s["master"]["ceiling_dbtp"], -1.0)

    def test_rejects_bad_specs(self):
        bad = [{"voices": {"bass": {"level": 1}}},                       # unknown key
               {"voices": {"pad": {}}},                                  # no such stem
               {"voices": {"bass": {"pan": True}}},                      # bool is not a number
               {"voices": {"bass": {"pan": 2}}},                         # out of range
               {"voices": {"bass": {"eq": [{"type": "notch", "freq_hz": 100, "gain_db": 0}]}}},
               {"voices": {"bass": {"sends": {"verb": -6}}}},            # send to a missing bus
               {"buses": {"bass": {}}},                                  # bus named like a voice
               {"master": {"ceiling_dbtp": 1}}]
        for spec in bad:
            with self.subTest(spec=spec), self.assertRaises(mix.SpecError):
                mix.check_spec(spec, ["kick", "bass"])

    def test_default_spec_ducks_pitched_voices_under_the_kick(self):
        spec = mix.default_spec({"kick": "drum-kit", "hats": "drum-kit", "bass": "sequenced-part-sub",
                                 "stab": "analog-voice"})
        self.assertEqual(spec["key"], "kick")
        self.assertIsNone(spec["voices"]["hats"].get("duck"))
        self.assertGreater(spec["voices"]["bass"]["duck"]["amount_db"], 0)
        self.assertGreater(spec["voices"]["stab"]["duck"]["amount_db"], 0)
        mix.check_spec(spec, ["kick", "hats", "bass", "stab"])

    def test_default_spec_without_a_kick_has_no_key(self):
        spec = mix.default_spec({"bass": "sequenced-part-sub", "pad": "analog-voice"})
        self.assertIsNone(spec["key"])


class RenderTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.dir = Path(self.tmp.name)
        self.stems = self.dir / "stems"
        self.stems.mkdir()

    def tearDown(self):
        self.tmp.cleanup()

    def render(self, spec, name="mix.wav", voices=None):
        out = self.dir / name
        return mix.render(self.stems, spec, out, voices=voices), out

    def test_master_reaches_target_loudness_under_the_ceiling(self):
        # Quiet stems: without the master chain this mix sits near -30 LUFS.
        write_stem(self.stems / "kick.wav", kick(8, amp=0.1))
        write_stem(self.stems / "bass.wav", sine(8, amp=0.03))
        report, out = self.render({})
        x, sr = read_wav(out)
        self.assertEqual((sr, x.shape), (SR, (8 * SR, 2)))
        self.assertAlmostEqual(export.integrated_lufs(x, sr), -14.0, delta=0.5)
        self.assertLessEqual(true_peak_dbtp(x), -1.0)
        self.assertEqual(report["shortfall_lu"], 0.0)
        self.assertTrue(out.with_suffix(".rpp").exists())

    def test_max_gain_reduction_leaves_the_mix_quieter_and_says_so(self):
        # A quiet tone with loud 1 ms clicks: reaching -14 LUFS would take far more than
        # 1 dB of limiting, so the stage stays quieter and records the shortfall.
        x = sine(8, hz=220, amp=0.02)
        for k in range(8):
            x[k * SR:k * SR + SR // 1000] = 0.9
        write_stem(self.stems / "click.wav", x)
        report, out = self.render({"master": {"max_gr_db": 1}})
        x, sr = read_wav(out)
        self.assertLessEqual(true_peak_dbtp(x), -1.0)
        self.assertTrue(report["limited_by_max_gr"])
        self.assertGreater(report["shortfall_lu"], 0.5)
        self.assertAlmostEqual(report["lufs"], export.integrated_lufs(x, sr), delta=0.01)

    def bass_dips(self, duck):
        """The bass's dip at each kick. The kick is the key but is not in the mix, so the
        output is the bass."""
        write_stem(self.stems / "kick.wav", kick(6))
        write_stem(self.stems / "bass.wav", sine(6))
        spec = {"voices": {"kick": {"main": False}, "bass": {"duck": duck}}}
        _, out = self.render(spec, f"duck-{bool(duck)}.wav")
        return dips(read_wav(out)[0][:, 0], 6)

    def test_bass_ducks_under_the_kick(self):
        for dip in self.bass_dips({"amount_db": 6, "attack_ms": 5, "release_ms": 150}):
            self.assertGreaterEqual(dip, 3.0)

    def test_no_ducking_without_a_duck(self):
        for dip in self.bass_dips(None):
            self.assertLess(abs(dip), 1.0)

    def test_no_kick_and_a_silent_stem_still_mix(self):
        write_stem(self.stems / "bass.wav", sine(4))
        write_stem(self.stems / "pad.wav", np.zeros(4 * SR))
        spec = mix.default_spec({"bass": "sequenced-part-sub", "pad": "analog-voice"})
        report, out = self.render(spec, voices=self.dir / "voices")
        self.assertIsNone(report["key"])
        self.assertIn('NAME "pad"', out.with_suffix(".rpp").read_text())
        self.assertAlmostEqual(report["lufs"], -14.0, delta=0.5)
        # without a key every voice is still rendered; the silent one as silence
        pad, sr = read_wav(self.dir / "voices" / "pad.wav")
        self.assertEqual((sr, pad.shape), (SR, (4 * SR, 2)))
        self.assertLess(float(abs(pad).max()), 1e-6)  # the filters leave only rounding noise
        self.assertGreater(float(abs(read_wav(self.dir / "voices" / "bass.wav")[0]).max()), 0.1)

    def test_post_fx_bass_ducks_under_the_kick_and_the_raw_stem_does_not(self):
        write_stem(self.stems / "kick.wav", kick(6))
        write_stem(self.stems / "bass.wav", sine(6))
        spec = {"voices": {"bass": {"duck": {"amount_db": 6, "attack_ms": 5, "release_ms": 150}}}}
        self.render(spec, voices=self.dir / "voices")
        self.assertEqual(sorted(p.name for p in (self.dir / "voices").iterdir()), ["bass.wav", "kick.wav"])
        for dip in dips(read_wav(self.dir / "voices" / "bass.wav")[0][:, 0], 6):
            self.assertGreaterEqual(dip, 3.0)
        for dip in dips(read_wav(self.stems / "bass.wav")[0][:, 0], 6):
            self.assertLess(abs(dip), 1.0)

    def test_post_fx_voices_carry_the_fader_and_pan_but_not_the_master(self):
        write_stem(self.stems / "bass.wav", sine(2))
        write_stem(self.stems / "pad.wav", sine(2, hz=440))
        spec = {"voices": {"bass": {"level_db": -12, "sends": {"verb": 0}}, "pad": {"pan": -1}},
                "buses": {"verb": {}}}
        self.render(spec, voices=self.dir / "voices")
        raw = read_wav(self.stems / "bass.wav")[0]
        bass = read_wav(self.dir / "voices" / "bass.wav")[0]
        self.assertAlmostEqual(rms_db(raw) - rms_db(bass), 12.0, delta=0.5)
        pad = read_wav(self.dir / "voices" / "pad.wav")[0]
        self.assertLess(rms_db(pad[:, 1]), rms_db(pad[:, 0]) - 40)
        self.assertFalse((self.dir / "voices" / "verb.wav").exists())  # a bus is not a voice

    def test_every_track_renders_without_buffering_or_anticipative_fx(self):
        write_stem(self.stems / "kick.wav", kick(1))
        write_stem(self.stems / "bass.wav", sine(1))
        spec = {"voices": {"bass": {"sends": {"verb": -12}}}, "buses": {"verb": {}}}
        _, out = self.render(spec)
        tracks = out.with_suffix(".rpp").read_text().split("<TRACK")[1:]
        self.assertEqual(len(tracks), 3)
        for t in tracks:
            self.assertIn("\n    PERF 3\n", t)

    def test_same_stems_and_spec_give_the_same_bytes(self):
        write_stem(self.stems / "kick.wav", kick(4))
        write_stem(self.stems / "bass.wav", sine(4))
        spec = mix.default_spec({"kick": "drum-kit", "bass": "sequenced-part-sub"})
        _, a = self.render(spec, "a.wav", voices=self.dir / "va")
        _, b = self.render(json.loads(json.dumps(spec)), "b.wav", voices=self.dir / "vb")
        self.assertEqual(sha(a), sha(b))
        for v in ("kick.wav", "bass.wav"):
            self.assertEqual(sha(self.dir / "va" / v), sha(self.dir / "vb" / v))
        # rendering the voices leaves the mastered mix as it was without them
        _, c = self.render(spec, "c.wav")
        self.assertEqual(sha(a), sha(c))


LOUD_MASTER = {"target_lufs": -14.0, "ceiling_dbtp": -1.0, "input_lufs": -20.0, "max_gr_db": 6.0}


class LoudnessTest(unittest.TestCase):
    def test_gains_are_those_of_the_last_rendered_pass(self):
        rendered = []

        def go(g):  # a master whose true peak stays 0.5 dB over the ceiling whatever the gains
            rendered.append(g)
            return (-30.0, -8.0) if g is None or g["drive"] is None else (-14.0, -0.5)

        g, rep = mix._loudness(go, LOUD_MASTER)
        self.assertEqual(rep["passes"], 2 + mix.MAX_LIMIT_PASSES)
        self.assertEqual(g, rendered[-1])
        self.assertEqual(rep["true_peak_dbtp"], -0.5)

    def test_converged_gains_are_kept(self):
        rendered = []

        def go(g):
            rendered.append(g)
            return (-30.0, -8.0) if g is None or g["drive"] is None else (-14.0, -1.2)

        g, rep = mix._loudness(go, LOUD_MASTER)
        self.assertEqual(rep["passes"], 3)
        self.assertEqual(g, rendered[-1])


def stub_reaper(seen, barrier):
    """A REAPER stand-in that records its -cfgfile, waits for the other render, and writes
    a quiet tone to the project's RENDER_FILE."""
    def runner(cmd, timeout=None):
        if timeout != mix.REAPER_TIMEOUT:
            raise AssertionError("REAPER must run with its timeout")
        seen.append(cmd[cmd.index("-cfgfile") + 1])
        barrier.wait()
        out = re.search(r'RENDER_FILE "(.*)"', Path(cmd[-1]).read_text()).group(1)
        write_stem(out, sine(1, amp=0.1))
        return subprocess.CompletedProcess(cmd, 0, "", "")
    return runner


class SlotTest(unittest.TestCase):
    def test_renders_at_the_same_time_get_their_own_resource_dir(self):
        with tempfile.TemporaryDirectory() as t:
            t = Path(t)
            (t / "stems").mkdir()
            write_stem(t / "stems" / "bass.wav", sine(1))
            seen, errors = [], []
            # each render waits inside REAPER for the other: with one shared slot the second
            # could not get in and the barrier would break
            runner = stub_reaper(seen, threading.Barrier(2, timeout=10))

            def one(name):
                try:
                    mix.render(t / "stems", {}, t / name, runner=runner, resource=t / "res")
                except (mix.MixFailed, mix.SpecError, threading.BrokenBarrierError) as e:
                    errors.append(e)

            threads = [threading.Thread(target=one, args=(f"{n}.wav",)) for n in ("a", "b")]
            for th in threads:
                th.start()
            for th in threads:
                th.join()
            self.assertEqual(errors, [])
            self.assertEqual(len({str(Path(c).parent) for c in seen}), 2)
            self.assertTrue(all(Path(c).parent.parent == t / "res" for c in seen))
            for c in seen:
                self.assertTrue((Path(c).parent / "Effects" / mix.JSFX_DIR / "dc_eq.jsfx").exists())

    def test_a_free_slot_is_reused(self):
        with tempfile.TemporaryDirectory() as t:
            with mix.slot(Path(t)) as a:
                pass
            with mix.slot(Path(t)) as b:
                self.assertEqual(a, b)


class FailureTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.dir = Path(self.tmp.name)
        (self.dir / "stems").mkdir()
        write_stem(self.dir / "stems" / "bass.wav", sine(1))

    def tearDown(self):
        self.tmp.cleanup()

    def test_reaper_failure_carries_the_log_tail(self):
        def runner(cmd, **_):
            return subprocess.CompletedProcess(cmd, 1, "", "jack: no server\nreaper: cannot open project\n")

        with self.assertRaisesRegex(mix.MixFailed, "status 1: reaper: cannot open project"):
            mix.render(self.dir / "stems", {}, self.dir / "m.wav", runner=runner)

    def test_reaper_timeout_is_a_failure(self):
        def runner(cmd, timeout):
            self.assertEqual(timeout, mix.REAPER_TIMEOUT)
            raise subprocess.TimeoutExpired(cmd, timeout, stderr=b"stuck")

        with self.assertRaisesRegex(mix.MixFailed, "timed out.*stuck"):
            mix.render(self.dir / "stems", {}, self.dir / "m.wav", runner=runner)

    def test_no_output_is_a_failure(self):
        def runner(cmd, **_):
            return subprocess.CompletedProcess(cmd, 0, "", "")

        with self.assertRaisesRegex(mix.MixFailed, "no output"):
            mix.render(self.dir / "stems", {}, self.dir / "m.wav", runner=runner)


if __name__ == "__main__":
    unittest.main()
