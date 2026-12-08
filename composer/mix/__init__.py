"""Mix and master the per-voice stems of one attempt in REAPER, headless.

    python -m composer.mix <stems dir> --spec <spec.json> --out <wav> [--voices <dir>]
    python -m composer.mix --default-spec <patch.meta.json>     # print the default spec

The stems dir holds one `<voice>.wav` per voice (48 kHz stereo). The spec (docs/mix.md) sets
each voice's level, pan, filters, EQ, compression, ducking from the key voice and bus sends,
and the master chain. `render()` writes the spec as a REAPER project (our two JSFX plus
ReaLimit), renders it with `xvfb-run -a reaper -renderproject`, measures the result with the
composer's own BS.1770-4 meters and renders again with corrected gains until it sits at the
target loudness under the ceiling. Given a voices dir, the first pass also renders each
voice's track output (after its FX, fader and pan, before the master) as <voice>.wav there.
Everything is a pure function of the stems and the spec, so the same inputs give the same bytes.
"""
import base64
import fcntl
import json
import math
import os
import re
import shutil
import signal
import struct
import subprocess
import time
from contextlib import contextmanager
from pathlib import Path

from composer.gate import read_wav, true_peak_dbtp

SR = 48000
REAPER_TIMEOUT = 300
LOG_TAIL = 400
# REAPER's resource dir (config, the JSFX it loads) and the TMPDIR of xvfb-run: never on /.
RESOURCE = Path("/secondary/deaf-composition-data/reaper-mix")
TMPDIR = "/secondary/deaf-composition-data/scratch/tmp"
JSFX_SRC = Path(__file__).resolve().parent / "jsfx"
JSFX_DIR = "deaf-composition"
LOUDNESS_TOL = 0.2      # LU: the loudness loop stops once this close to the target
MAX_LIMIT_PASSES = 4
# REAPER rewrites its ini and caches in its resource dir, so renders at the same time each take
# a slot dir of their own under RESOURCE (slot-0 .. slot-<SLOTS-1>), locked for the render.
SLOTS = 8
SLOT_WAIT = 0.5         # s between tries when every slot is busy
TP_MARGIN = 0.05        # dB kept under the ceiling when the output trim is corrected
EQ_TYPES = ("peak", "low_shelf", "high_shelf")
_NAME = re.compile(r"[a-z][a-z0-9_-]*\Z")

# key: (low, high, default). Ranges are the JSFX slider ranges.
STRIP = {"level_db": (-60, 12, 0.0), "pan": (-1, 1, 0.0), "hp_hz": (0, 20000, 0.0), "lp_hz": (0, 20000, 0.0)}
BAND = {"freq_hz": (20, 20000, None), "gain_db": (-24, 24, None), "q": (0.1, 10, 1.0)}
COMP = {"threshold_db": (-60, 0, -18.0), "ratio": (1, 20, 2.0), "attack_ms": (0.1, 500, 10.0),
        "release_ms": (1, 5000, 100.0), "knee_db": (0, 24, 6.0), "makeup_db": (-24, 24, 0.0)}
DUCK = {"amount_db": (0, 24, 6.0), "attack_ms": (0.1, 500, 5.0), "release_ms": (1, 5000, 150.0)}
MASTER = {"hp_hz": (0, 20000, 0.0), "lp_hz": (0, 20000, 0.0), "input_lufs": (-40, -6, -20.0),
          "target_lufs": (-30, -6, -14.0), "ceiling_dbtp": (-6, 0, -1.0), "max_gr_db": (0, 24, 6.0)}
TOP = {"key_threshold_db": (-60, 0, -18.0)}


class SpecError(ValueError):
    pass


class MixFailed(RuntimeError):
    """REAPER failed, timed out or wrote no output; the message carries its log tail."""


def _num(d, table, where):
    out = {}
    for k, (lo, hi, default) in table.items():
        v = d.get(k, default)
        if v is None:
            raise SpecError(f"{where}.{k} is required")
        if isinstance(v, bool) or not isinstance(v, (int, float)) or not lo <= v <= hi:
            raise SpecError(f"{where}.{k} must be a number in {lo}..{hi}, not {v!r}")
        out[k] = float(v)
    return out


def _obj(d, allowed, where):
    if not isinstance(d, dict):
        raise SpecError(f"{where} must be an object")
    extra = sorted(set(d) - set(allowed))
    if extra:
        raise SpecError(f"{where}: unknown keys {extra}")
    return d


def _eq(bands, where):
    if not isinstance(bands, list) or len(bands) > 4:
        raise SpecError(f"{where} must be a list of at most 4 bands")
    out = []
    for i, b in enumerate(bands):
        w = f"{where}[{i}]"
        _obj(b, ["type", *BAND], w)
        if b.get("type") not in EQ_TYPES:
            raise SpecError(f"{w}.type must be one of {EQ_TYPES}")
        out.append({"type": b["type"], **_num(b, BAND, w)})
    return out


def _dyn(d, table, where):
    return None if d is None else _num(_obj(d, table, where), table, where)


def _strip(d, where, extra=()):
    _obj(d, [*STRIP, "eq", "comp", "duck", *extra], where)
    return {**_num(d, STRIP, where), "eq": _eq(d.get("eq", []), where + ".eq"),
            "comp": _dyn(d.get("comp"), COMP, where + ".comp"),
            "duck": _dyn(d.get("duck"), DUCK, where + ".duck")}


def check_spec(spec, voices):
    """The spec with every default filled in; SpecError names the first problem. voices: the
    stems' voice names. A voice the spec leaves out gets a neutral strip."""
    _obj(spec, ["key", "key_threshold_db", "voices", "buses", "master"], "spec")
    buses = spec.get("buses", {})
    if not isinstance(buses, dict):
        raise SpecError("buses must be an object")
    out_buses = {}
    for name, b in buses.items():
        if not _NAME.match(name) or name in voices:
            raise SpecError(f"bus name {name!r} must be a lowercase name that is not a voice")
        out_buses[name] = _strip(b, f"buses.{name}")
    vs = _obj(spec.get("voices", {}), voices, "voices")
    out_voices = {}
    for name in voices:
        d = vs.get(name, {})
        w = f"voices.{name}"
        s = _strip(d, w, ("sends", "main"))
        sends = _obj(d.get("sends", {}), out_buses, w + ".sends")
        s["sends"] = {b: _num({"level_db": v}, {"level_db": (-60, 12, None)}, f"{w}.sends.{b}")["level_db"]
                      for b, v in sorted(sends.items())}
        s["main"] = d.get("main", True)
        if not isinstance(s["main"], bool):
            raise SpecError(f"{w}.main must be true or false")
        out_voices[name] = s
    key = spec.get("key", "kick")
    if key is not None and not isinstance(key, str):
        raise SpecError("key must be a voice name or null")
    m = _obj(spec.get("master", {}), [*MASTER, "eq", "comp"], "master")
    master = {**_num(m, MASTER, "master"), "eq": _eq(m.get("eq", []), "master.eq"),
              "comp": _dyn(m.get("comp"), COMP, "master.comp")}
    return {"key": key, **_num(spec, TOP, "spec"), "voices": out_voices, "buses": out_buses, "master": master}


def default_spec(voices):
    """The default mix for {voice: kabl package}: the kick keys the ducks; bass and the other
    pitched voices duck under it and are high-passed out of its way; a gentle glue
    compressor on the master; -14 LUFS under a -1 dBTP ceiling."""
    key = "kick" if "kick" in voices else next((v for v in sorted(voices) if "kick" in v), None)
    vs = {}
    for name, pkg in sorted(voices.items()):
        if name == key:
            vs[name] = {"hp_hz": 30, "eq": [{"type": "peak", "freq_hz": 250, "gain_db": -2, "q": 1.0}]}
        elif pkg == "drum-kit":
            vs[name] = {"hp_hz": 120}
        elif pkg == "sequenced-part-sub" or "bass" in name or "sub" in name:
            vs[name] = {"hp_hz": 30, "eq": [{"type": "peak", "freq_hz": 250, "gain_db": -2, "q": 1.0}],
                        "duck": {"amount_db": 6, "attack_ms": 3, "release_ms": 120}}
        else:
            vs[name] = {"hp_hz": 150, "eq": [{"type": "peak", "freq_hz": 400, "gain_db": -2, "q": 0.8}],
                        "duck": {"amount_db": 4, "attack_ms": 5, "release_ms": 160}}
    return {"key": key, "key_threshold_db": -18, "voices": vs, "buses": {},
            "master": {"hp_hz": 25, "input_lufs": -20, "eq": [],
                       "comp": {"threshold_db": -14, "ratio": 2, "attack_ms": 30, "release_ms": 150, "knee_db": 6},
                       "target_lufs": -14, "ceiling_dbtp": -1, "max_gr_db": 6}}


# --- REAPER project ---

def _db(v):
    return 10 ** (v / 20)


def _fmt(v):
    return f"{v:.10g}"


def _js(name, values):
    """A JSFX block; slider values in order, the rest of REAPER's 64 slots unset."""
    vals = [_fmt(v) for v in values] + ["-"] * (64 - len(values))
    return [f'<JS {JSFX_DIR}/{name}.jsfx ""', " ".join(vals), ">"]


def _eq_fx(gain_db, hp, lp, bands):
    vals = [gain_db, hp, lp]
    for i in range(4):
        b = bands[i] if i < len(bands) else None
        vals += [EQ_TYPES.index(b["type"]) + 1, b["freq_hz"], b["gain_db"], b["q"]] if b else [0, 1000, 0, 1]
    return _js("dc_eq", vals)


def _dyn_fx(comp, duck, key_db):
    c = comp or {k: v[2] for k, v in COMP.items()} | {"ratio": 1.0}
    d = duck or {k: v[2] for k, v in DUCK.items()} | {"amount_db": 0.0}
    return _js("dc_dyn", [c["threshold_db"], c["ratio"], c["attack_ms"], c["release_ms"], c["knee_db"],
                          c["makeup_db"], d["amount_db"], d["attack_ms"], d["release_ms"], key_db])


def _realimit():
    """ReaLimit with its own defaults (threshold 0 dB, ceiling 0 dBFS): a VST state header for
    2 in / 2 out with no plugin data. REAPER shows a modal dialog (a hang under xvfb) for a
    VST block without a header."""
    head = b"tmlr" + bytes.fromhex("ef5eedfe") + struct.pack("<I", 2) + struct.pack("<2Q", 1, 2)
    head += struct.pack("<I", 2) + struct.pack("<2Q", 1, 2) + struct.pack("<Q", 0) + struct.pack("<I", 0x100000)
    return ['<VST "VST: ReaLimit (Cockos)" realimit.vst.so 0 "" 1919708532<56535472726C6D747265616C696D6974> ""',
            base64.b64encode(head).decode(), "AFByb2dyYW0gMQAQAAAA", ">"]


def _indent(lines, n):
    return [" " * n + ln for ln in lines]


def project(spec, stems, out, key_db, gains, stems_out=False):
    """REAPER project text. stems: {voice: (path, seconds)}; key_db: absolute key threshold;
    gains: None for no master chain, else {trim, drive, out} in dB with drive None for the
    chain without the limiter. stems_out: `out` is a dir and REAPER renders the master to
    <out>/Master.wav and each voice's track output to <out>/<voice>.wav."""
    # RENDER_STEMS 1 is "master mix + stems (selected tracks)", named by RENDER_PATTERN.
    pattern, stems_mode = ("$track", 1) if stems_out else ("", 0)
    lines = ['<REAPER_PROJECT 0.1 "7.75/linux-x86_64" 0',
             f'  RENDER_FILE "{out}"', f'  RENDER_PATTERN "{pattern}"', f"  RENDER_FMT 0 2 {SR}", "  RENDER_1X 0",
             "  RENDER_RANGE 1 0 0 0 1000", "  RENDER_RESAMPLE 3 0 1", "  RENDER_ADDTOPROJ 0",
             f"  RENDER_STEMS {stems_mode}", "  RENDER_DITHER 0", f"  SAMPLERATE {SR} 1 0",
             # 32-bit float WAV
             "  <RENDER_CFG", "    ZXZhdyAAAQ==", "  >", "  MASTER_NCH 2 2"]
    m = spec["master"]
    if gains is not None:
        fx = _eq_fx(gains["trim"], m["hp_hz"], m["lp_hz"], m["eq"]) + _dyn_fx(m["comp"], None, key_db)
        if gains["drive"] is not None:
            fx += _eq_fx(gains["drive"], 0, 0, []) + _realimit() + _eq_fx(gains["out"], 0, 0, [])
        lines += ["  <MASTERFXLIST", *_indent(fx, 4), "  >"]
    names = sorted(stems)
    buses = sorted(spec["buses"])
    index = {n: i for i, n in enumerate(names + buses)}
    key = spec["key"] if spec["key"] in stems else None
    for name in names + buses:
        s = spec["voices"][name] if name in stems else spec["buses"][name]
        duck = s["duck"] if key is not None and s["duck"] and s["duck"]["amount_db"] > 0 else None
        t = [f'NAME "{name}"', f"VOLPAN {_fmt(_db(s['level_db']))} {_fmt(s['pan'])} -1 -1 1",
             # PERF 3 turns off media buffering and anticipative FX: with them on, REAPER
             # renders the same project to different samples from one run to the next.
             f"NCHAN {4 if duck else 2}", "PERF 3"]
        if stems_out and name in stems:
            t.append("SEL 1")
        if duck:  # the key voice's stem, before its own FX and fader, into channels 3/4
            t.append(f"AUXRECV {index[key]} 1 1 0 0 0 0 0 2 -1:U 4177951 -1 ''")
        if name in buses:
            for v in names:
                if name in spec["voices"][v]["sends"]:
                    t.append(f"AUXRECV {index[v]} 0 {_fmt(_db(spec['voices'][v]['sends'][name]))} "
                             f"0 0 0 0 0 0 -1:U 4177951 -1 ''")
        main = spec["voices"][name]["main"] if name in stems else True
        t.append(f"MAINSEND {int(main)} 0")
        fx = _eq_fx(0, s["hp_hz"], s["lp_hz"], s["eq"]) + _dyn_fx(s["comp"], duck, key_db)
        t += ["<FXCHAIN", *_indent(fx, 2), ">"]
        if name in stems:
            path, secs = stems[name]
            t += ["<ITEM", "  POSITION 0", f"  LENGTH {_fmt(secs)}", "  <SOURCE WAVE", f'    FILE "{path}"',
                  "  >", ">"]
        lines += ["  <TRACK", *_indent(t, 4), "  >"]
    return "\n".join(lines + [">"]) + "\n"


# --- rendering ---

def run_reaper(cmd, timeout=None):
    """subprocess.run, but a timeout kills the whole process group (xvfb-run, Xvfb, reaper)."""
    p = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, start_new_session=True)
    try:
        out, err = p.communicate(timeout=timeout)
    except subprocess.TimeoutExpired:
        os.killpg(p.pid, signal.SIGKILL)
        out, err = p.communicate()
        raise subprocess.TimeoutExpired(cmd, timeout, output=out, stderr=err) from None
    return subprocess.CompletedProcess(cmd, p.returncode, out, err)


def _tail(text):
    """The end of REAPER's log without the JACK connection noise it prints on every start."""
    text = text.decode(errors="replace") if isinstance(text, bytes) else (text or "")
    lines = [ln for ln in text.splitlines() if ln.strip() and "jack" not in ln.lower()]
    return "\n".join(lines)[-LOG_TAIL:]


def install_jsfx(resource=RESOURCE):
    """Copy our JSFX into REAPER's Effects folder, atomically, only when they changed."""
    d = resource / "Effects" / JSFX_DIR
    d.mkdir(parents=True, exist_ok=True)
    for src in sorted(JSFX_SRC.glob("*.jsfx")):
        dst = d / src.name
        if not dst.exists() or dst.read_bytes() != src.read_bytes():
            tmp = d / f".{src.name}.{os.getpid()}"
            shutil.copyfile(src, tmp)
            os.replace(tmp, dst)


@contextmanager
def slot(resource=RESOURCE):
    """A REAPER resource dir under `resource` that no other render is using, held (by an
    exclusive flock, released when the process dies) until the block ends."""
    while True:
        for i in range(SLOTS):
            d = Path(resource) / f"slot-{i}"
            d.mkdir(parents=True, exist_ok=True)
            fd = os.open(d / ".lock", os.O_CREAT | os.O_RDWR)
            try:
                fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError:
                os.close(fd)
                continue
            try:
                yield d
            finally:
                os.close(fd)  # closing the descriptor releases the lock
            return
        time.sleep(SLOT_WAIT)


def reaper_cmd(rpp, resource=RESOURCE):
    return ["env", f"TMPDIR={TMPDIR}", "xvfb-run", "-a", "reaper", "-cfgfile", str(resource / "reaper.ini"),
            "-renderproject", str(rpp)]


def canonical_wav(src, dst):
    """Copy only the fmt and data chunks: REAPER's bext chunk carries the render time."""
    data = Path(src).read_bytes()
    chunks, pos = {}, 12
    while pos + 8 <= len(data):
        cid, size = data[pos:pos + 4], struct.unpack("<I", data[pos + 4:pos + 8])[0]
        chunks.setdefault(cid, data[pos:pos + 8 + size + (size & 1)])
        pos += 8 + size + (size & 1)
    if data[:4] != b"RIFF" or b"fmt " not in chunks or b"data" not in chunks:
        raise MixFailed(f"REAPER wrote an unreadable WAV: {src}")
    body = b"WAVE" + chunks[b"fmt "] + chunks[b"data"]
    Path(dst).write_bytes(b"RIFF" + struct.pack("<I", len(body)) + body)


def _measure(path):
    # Imported here: composer.export imports composer.run, which imports this module.
    from composer import export

    x, sr = read_wav(path)
    return float(export.integrated_lufs(x, sr)), float(true_peak_dbtp(x))


def _load_stems(stems_dir, spec_in):
    """(checked spec, {voice: (path, seconds)}, absolute key threshold in dBFS)."""
    paths = {p.stem: p.resolve() for p in sorted(Path(stems_dir).glob("*.wav"))}
    if not paths:
        raise SpecError(f"no stems (*.wav) in {stems_dir}")
    spec = check_spec(spec_in, list(paths))
    stems, key_db = {}, -120.0
    for name, p in paths.items():
        x, sr = read_wav(p)
        if sr != SR or x.shape[1] != 2:
            raise SpecError(f"stem '{name}' is {sr} Hz with {x.shape[1]} channels, not {SR} Hz stereo")
        stems[name] = (p, len(x) / sr)
        if name == spec["key"]:
            peak = float(abs(x).max()) if x.size else 0.0
            key_db = 20 * math.log10(peak) + spec["key_threshold_db"] if peak > 0 else 0.0
    return spec, stems, key_db


def _loudness(go, m):
    """Render passes until the master sits at the target loudness under the ceiling, or the
    drive reaches its cap. go(gains) renders and returns (LUFS, dBTP)."""
    target, ceiling = m["target_lufs"], m["ceiling_dbtp"]
    raw_lufs, _ = go(None)
    if not math.isfinite(raw_lufs):  # silence: nothing to stage or drive
        g = {"trim": 0.0, "drive": 0.0, "out": ceiling}
        lufs, tp = go(g)
        return g, {"lufs": lufs, "true_peak_dbtp": tp, "raw_lufs": raw_lufs, "limiter_gr_db": 0.0,
                   "limited_by_max_gr": False, "passes": 2}
    trim = m["input_lufs"] - raw_lufs
    pre_lufs, pre_tp = go({"trim": trim, "drive": None})
    # ReaLimit holds the signal at 0 dBFS and the output trim sets the ceiling, so the
    # limiter's largest gain reduction is about the pre-limiter true peak plus the drive.
    cap = m["max_gr_db"] - pre_tp
    g = {"trim": trim, "drive": min(cap, target - ceiling - pre_lufs), "out": ceiling}
    passes = 2
    for i in range(MAX_LIMIT_PASSES):
        lufs, tp = go(g)
        passes += 1
        over = tp - ceiling + TP_MARGIN if tp > ceiling else 0.0
        done = not over and (abs(target - lufs) <= LOUDNESS_TOL or (lufs < target and g["drive"] >= cap))
        if done or i == MAX_LIMIT_PASSES - 1:  # g stays the gains of the pass that was rendered
            break
        g = {"trim": trim, "drive": min(cap, g["drive"] + (target - lufs) + over), "out": g["out"] - over}
    return g, {"lufs": lufs, "true_peak_dbtp": tp, "raw_lufs": raw_lufs,
               "limiter_gr_db": max(0.0, pre_tp + g["drive"]), "limited_by_max_gr": g["drive"] >= cap,
               "passes": passes}


def _round(v):
    """JSON has no infinity: a silent render's loudness is null."""
    return round(v, 2) if math.isfinite(v) else None


def render(stems_dir, spec, out, *, voices=None, runner=run_reaper, resource=RESOURCE):
    """Mix and master <stems_dir>/<voice>.wav by the spec into `out` (32-bit float WAV) and
    its project into <out>.rpp; with `voices`, also each voice's post-FX track output into
    <voices>/<voice>.wav. Returns the mastering report. Raises SpecError for a bad spec or
    stems, MixFailed when REAPER fails, times out or writes nothing. REAPER runs in a slot
    dir of `resource` of its own, so renders may run at the same time."""
    out = Path(out)
    spec, stems, key_db = _load_stems(stems_dir, spec)
    with slot(resource) as d:
        return _render(spec, stems, key_db, out, runner, d, None if voices is None else Path(voices))


def _render(spec, stems, key_db, out, runner, resource, voices=None):
    install_jsfx(resource)
    tmp_wav, rpp = out.with_name(out.stem + ".pass.wav"), out.with_suffix(".rpp")
    pass_dir = out.with_name(out.stem + ".voices.pass")

    def go(gains):
        # The voices come from the first pass, the raw mix: a track's output does not depend
        # on the master chain, and REAPER renders the same master with or without stems.
        with_voices = voices is not None and gains is None
        tmp_wav.unlink(missing_ok=True)
        if with_voices:
            shutil.rmtree(pass_dir, ignore_errors=True)
            pass_dir.mkdir()
        rpp.write_text(project(spec, stems, pass_dir if with_voices else tmp_wav, key_db, gains, with_voices),
                       encoding="utf-8")
        try:
            p = runner(reaper_cmd(rpp, resource), timeout=REAPER_TIMEOUT)
        except subprocess.TimeoutExpired as e:
            raise MixFailed(f"REAPER timed out after {REAPER_TIMEOUT} s: {_tail(e.stderr)}") from None
        if p.returncode != 0:
            raise MixFailed(f"REAPER exited with status {p.returncode}: {_tail(p.stdout + p.stderr)}")
        if with_voices and (pass_dir / "Master.wav").exists():
            os.replace(pass_dir / "Master.wav", tmp_wav)
        if not tmp_wav.exists():
            raise MixFailed(f"REAPER wrote no output: {_tail(p.stdout + p.stderr)}")
        return _measure(tmp_wav)

    m = spec["master"]
    try:
        gains, rep = _loudness(go, m)
        canonical_wav(tmp_wav, out)
        if voices is not None:
            voices.mkdir(parents=True, exist_ok=True)
            for v in stems:
                if not (pass_dir / f"{v}.wav").exists():
                    raise MixFailed(f"REAPER wrote no track output for voice '{v}'")
                canonical_wav(pass_dir / f"{v}.wav", voices / f"{v}.wav")
    finally:
        tmp_wav.unlink(missing_ok=True)
        shutil.rmtree(pass_dir, ignore_errors=True)
    rpp.write_text(project(spec, stems, out, key_db, gains), encoding="utf-8")
    lufs = rep["lufs"]
    short = m["target_lufs"] - lufs if math.isfinite(lufs) and lufs < m["target_lufs"] - LOUDNESS_TOL else 0.0
    tp = rep["true_peak_dbtp"]
    overshoot = tp - m["ceiling_dbtp"] if math.isfinite(tp) and tp > m["ceiling_dbtp"] else 0.0
    return {"lufs": _round(lufs), "true_peak_dbtp": _round(rep["true_peak_dbtp"]),
            "target_lufs": m["target_lufs"], "ceiling_dbtp": m["ceiling_dbtp"], "raw_lufs": _round(rep["raw_lufs"]),
            "trim_db": round(gains["trim"], 2), "drive_db": round(gains["drive"], 2), "out_db": round(gains["out"], 2),
            "limiter_gr_db": round(rep["limiter_gr_db"], 2), "max_gr_db": m["max_gr_db"],
            "limited_by_max_gr": rep["limited_by_max_gr"], "shortfall_lu": round(short, 2),
            "true_peak_overshoot_db": round(overshoot, 2),
            "passes": rep["passes"], "key": spec["key"] if spec["key"] in stems else None}


def load_spec(path):
    try:
        return json.loads(Path(path).read_text(encoding="utf-8"))
    except json.JSONDecodeError as e:
        raise SpecError(f"{path}: not JSON: {e}") from None
