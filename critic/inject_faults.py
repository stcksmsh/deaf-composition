#!/usr/bin/env python3
"""Build the fault-injection corpus for the critic.

For each reference track: track beats/downbeats (cached), then write
VERSIONS_PER_TRACK faulted versions with 2-3 faults each (splice, jump,
freeze, dropout), and a manifest that gives every fault's position in the
output file's timeline (seconds, samples, bar index) together with the
output file's bar grid. Clean originals are listed as negatives by path.

Same --seed gives a byte-identical manifest. See critic/README.md.
"""
import argparse
import hashlib
import json
import logging
import re
import sys
import time
import unicodedata
import zlib
from multiprocessing import Pool
from pathlib import Path

import numpy as np
import soundfile as sf
from scipy.signal import butter, resample_poly, sosfiltfilt

SOURCE_DIR = Path("/secondary/Programming/Github/ai-album/references/_raw")
DATA_ROOT = Path("/secondary/deaf-composition-data/critic")
REPO_MANIFEST = Path(__file__).resolve().parent / "data" / "manifest.json"

FAULT_TYPES = ("splice", "jump", "freeze", "dropout")
VERSIONS_PER_TRACK = 4
FAULTS_PER_VERSION = (2, 3)
MIN_SPACING_BARS = 16      # output bars between one fault's end and the next fault's start
LEAD_IN_BARS = 8           # earliest output bar for the first fault
TAIL_BARS = 4              # source bars that must remain after a fault's footprint
PLACEMENT_ATTEMPTS = 400
SPLICE_MIN_DIST_BARS = 32
SPLICE_FRACTION = (0.25, 0.75)  # off-bar cut/target point, as a fraction of the bar
JUMP_MIN_DIST_BARS = 16
JUMP_MIN_CONTRAST_DB = 6.0
JUMP_RMS_BARS = 2          # bars on each side of the jump used for the RMS contrast
JUMP_MIN_RMS_DB = -50.0    # both sides must be above this, so a jump is not into silence
FREEZE_LOOP_BARS = (1, 2)
FREEZE_SECONDS = (30.0, 60.0)
DROPOUT_BARS = 4
DROPOUT_GAIN_DB = -18.0
DROPOUT_LOWCUT_HZ = 250.0
DROPOUT_LOWCUT_ORDER = 8   # Butterworth order, applied forward-backward (zero phase)
MIN_TRACKED_BARS = 8

TRACKER = {
    "name": "madmom",
    "version": "0.17.dev0 (CPJKU/madmom@27f032e8947204902c675e5e341a3faf5dc86dae)",
    "method": "RNNDownBeatProcessor + DBNDownBeatTrackingProcessor(beats_per_bar=[3, 4], fps=100), "
              "mono mix resampled to 44.1 kHz",
    "reason": "all-in-one (allin1 1.1.0) needs natten<0.17.4 (natten1dav API); there is no CPU wheel "
              "for current torch and the source build of natten 0.17.3 fails, so allin1 does not run "
              "here. madmom (the next choice) installs from source and tracks a track in ~25 s on CPU.",
}

log = logging.getLogger("inject_faults")


def track_id(path):
    s = unicodedata.normalize("NFKD", Path(path).stem).encode("ascii", "ignore").decode().lower()
    return re.sub(r"[^a-z0-9]+", "-", s).strip("-")


# ---------------------------------------------------------------- beat grid

def track_beats(path, beats_dir):
    """Return the cached beat grid for `path`, computing it if needed.

    Failures are returned (ok=False) but not cached, so a rerun retries them.
    """
    cache = Path(beats_dir) / f"{track_id(path)}.json"
    if cache.exists():
        return json.loads(cache.read_text())
    try:
        from madmom.audio.signal import Signal
        from madmom.features.downbeats import DBNDownBeatTrackingProcessor, RNNDownBeatProcessor

        x, sr = sf.read(str(path), dtype="float32", always_2d=True)
        mono = x.mean(axis=1)
        if sr != 44100:
            mono = resample_poly(mono, 44100, sr)
        act = RNNDownBeatProcessor()(Signal(mono.astype(np.float32), sample_rate=44100))
        beats = DBNDownBeatTrackingProcessor(beats_per_bar=[3, 4], fps=100)(act)
        downbeats = [round(float(t), 2) for t, p in beats if int(p) == 1]
        if len(downbeats) < MIN_TRACKED_BARS + 1:
            raise ValueError(f"only {len(downbeats)} downbeats found")
    except Exception as e:  # any tracker failure skips the track, it does not stop the run
        return {"ok": False, "error": f"{type(e).__name__}: {e}"}
    grid = {"ok": True, "tracker": TRACKER,
            "beats": [[round(float(t), 2), int(p)] for t, p in beats],
            "downbeats": downbeats}
    cache.write_text(json.dumps(grid))
    return grid


def _track_beats_job(args):
    return track_beats(*args)


# ---------------------------------------------------------------- planning

def _rms_db(ms):
    return 10.0 * np.log10(ms + 1e-12)


def bar_window_rms(x, db, nbars):
    """Return f(a, b) giving the RMS in dB of the mono mix over source bars [a, b)."""
    mono = x.mean(axis=1) if x.ndim == 2 else x
    sq = np.concatenate([[0.0], np.cumsum(mono.astype(np.float64) ** 2)])

    def rms(a, b):
        lo, hi = db[a], db[b]
        return float(_rms_db((sq[hi] - sq[lo]) / max(hi - lo, 1)))
    return rms


def _jump_targets(s, nbars, rms):
    """Source bars a jump from bar s may land on."""
    before = rms(s - JUMP_RMS_BARS, s)
    if before < JUMP_MIN_RMS_DB:
        return before, []
    out = []
    for t in range(0, nbars - max(JUMP_RMS_BARS, TAIL_BARS) + 1):
        if abs(t - s) < JUMP_MIN_DIST_BARS:
            continue
        after = rms(t, t + JUMP_RMS_BARS)
        if after >= JUMP_MIN_RMS_DB and abs(after - before) >= JUMP_MIN_CONTRAST_DB:
            out.append(t)
    return before, out


def has_jump_contrast(nbars, rms):
    """True if any bar pair in the track satisfies the jump rules."""
    return any(_jump_targets(s, nbars, rms)[1]
               for s in range(max(JUMP_RMS_BARS, LEAD_IN_BARS), nbars - TAIL_BARS + 1))


def _try_place(types, db, sr, nbars, rms, rng):
    """One random placement of `types` in order. Returns ops or None if it does not fit."""
    hi = max(MIN_SPACING_BARS, nbars // (len(types) + 1))
    cur, out = 0, 0  # source bar of the next output downbeat, and its output bar index
    ops = []
    for i, ftype in enumerate(types):
        lo = LEAD_IN_BARS if i == 0 else MIN_SPACING_BARS
        gap = int(rng.integers(lo, max(lo, hi) + 1))
        s, o = cur + gap, out + gap
        if ftype == "jump":
            if s + TAIL_BARS > nbars or s < JUMP_RMS_BARS:
                return None
            before, cands = _jump_targets(s, nbars, rms)
            if not cands:
                return None
            t = int(cands[rng.integers(len(cands))])
            ops.append({"type": "jump", "s": s, "o": o, "t": t, "rms_before_db": before,
                        "rms_after_db": rms(t, t + JUMP_RMS_BARS)})
            cur, out = t, o
        elif ftype == "splice":
            if s + 1 + TAIL_BARS > nbars:
                return None
            cands = [t for t in range(nbars - TAIL_BARS) if abs(t - s) >= SPLICE_MIN_DIST_BARS]
            if not cands:
                return None
            t = int(cands[rng.integers(len(cands))])
            f, g = (float(v) for v in rng.uniform(*SPLICE_FRACTION, size=2))
            ops.append({"type": "splice", "s": s, "o": o, "t": t, "f": f, "g": g})
            cur, out = t + 1, o + 1
        elif ftype == "freeze":
            L = int(rng.integers(FREEZE_LOOP_BARS[0], FREEZE_LOOP_BARS[1] + 1))
            if s + L + TAIL_BARS > nbars:
                return None
            loop_s = (db[s + L] - db[s]) / sr
            m = max(2, int(round(float(rng.uniform(*FREEZE_SECONDS)) / loop_s)))
            while m * loop_s < FREEZE_SECONDS[0]:
                m += 1
            while m * loop_s > FREEZE_SECONDS[1] and m > 2:
                m -= 1
            if not FREEZE_SECONDS[0] <= m * loop_s <= FREEZE_SECONDS[1]:
                return None
            ops.append({"type": "freeze", "s": s, "o": o, "L": L, "m": m})
            cur, out = s + L, o + m * L
        elif ftype == "dropout":
            if s + DROPOUT_BARS + TAIL_BARS > nbars:
                return None
            mode = ("gain", "lowcut")[int(rng.integers(2))]
            ops.append({"type": "dropout", "s": s, "o": o, "mode": mode})
            cur, out = s + DROPOUT_BARS, o + DROPOUT_BARS
        else:
            raise ValueError(ftype)
    return ops


def _place(types, db, sr, nbars, rms, rng):
    for _ in range(PLACEMENT_ATTEMPTS):
        ops = _try_place(types, db, sr, nbars, rms, rng)
        if ops is not None:
            return ops
    return None


def plan_version(x, sr, db, rng, types=None):
    """Plan the faults of one version.

    x: source audio (n,) or (n, ch); db: source downbeats in samples.
    Returns (ops, notes). ops is [] when nothing fits.
    """
    db = np.asarray(db, dtype=np.int64)
    nbars = len(db) - 1  # complete bars only
    rms = bar_window_rms(x, db, nbars)
    notes = []
    if types is None:
        k = int(rng.integers(FAULTS_PER_VERSION[0], FAULTS_PER_VERSION[1] + 1))
        types = [str(t) for t in rng.permutation(FAULT_TYPES)[:k]]
    types = list(types)
    requested = list(types)

    def substitute_jump(reason):
        unused = [t for t in FAULT_TYPES if t not in types and t != "jump"] or ["splice", "freeze", "dropout"]
        new = unused[int(rng.integers(len(unused)))]
        types[types.index("jump")] = new
        notes.append(f"jump substituted by {new}: {reason}")

    if "jump" in types and not has_jump_contrast(nbars, rms):
        substitute_jump(f"no bar pair with >= {JUMP_MIN_CONTRAST_DB} dB RMS contrast")
    ops = _place(types, db, sr, nbars, rms, rng)
    if ops is None and "jump" in types:
        substitute_jump("no placement with a contrasting jump target fits")
        ops = _place(types, db, sr, nbars, rms, rng)
    while ops is None and len(types) > 1:
        dropped = types.pop()
        notes.append(f"too short for {len(types) + 1} faults with the spacing rules: dropped {dropped}")
        ops = _place(types, db, sr, nbars, rms, rng)
    if ops is None:
        notes.append(f"too short for any fault ({nbars} bars): version skipped")
        ops = []
    return ops, notes, requested


# ---------------------------------------------------------------- rendering

def render(x, sr, db, ops):
    """Assemble the output from source segments. Dropouts are not applied here.

    Returns (y, out_db, faults): out_db are output downbeats in samples, and
    faults are manifest records positioned in the output timeline.
    """
    db = np.asarray(db, dtype=np.int64)
    n = len(x)
    segs, out_len, pos = [], 0, 0
    faults = []

    def play(a, b):
        nonlocal out_len
        segs.append((int(a), int(b), out_len))
        out_len += int(b) - int(a)

    def sec(v):
        return round(v / sr, 6)

    for op in ops:
        s, kind = op["s"], op["type"]
        if kind == "jump":
            t = op["t"]
            play(pos, db[s])
            start = end = out_len
            pos = db[t]
            params = {"src_from_bar": s, "src_from_s": sec(db[s]), "src_to_bar": t, "src_to_s": sec(db[t]),
                      "distance_bars": t - s, "rms_window_bars": JUMP_RMS_BARS,
                      "rms_before_db": round(op["rms_before_db"], 3), "rms_after_db": round(op["rms_after_db"], 3),
                      "contrast_db": round(op["rms_after_db"] - op["rms_before_db"], 3)}
        elif kind == "splice":
            t, f, g = op["t"], op["f"], op["g"]
            cut = int(db[s] + round(f * (db[s + 1] - db[s])))
            target = int(db[t] + round(g * (db[t + 1] - db[t])))
            play(pos, cut)
            start = end = out_len
            pos = target
            params = {"src_cut_bar": s, "src_cut_s": sec(cut), "cut_bar_fraction": round(f, 6),
                      "src_target_bar": t, "src_target_s": sec(target), "target_bar_fraction": round(g, 6),
                      "distance_bars": t - s, "crossfade": False}
        elif kind == "freeze":
            L, m = op["L"], op["m"]
            play(pos, db[s])
            start = out_len
            for _ in range(m):
                play(db[s], db[s + L])
            end = out_len
            pos = db[s + L]
            loop = int(db[s + L] - db[s])
            params = {"src_loop_start_bar": s, "src_loop_start_s": sec(db[s]), "loop_bars": L,
                      "loop_s": sec(loop), "copies": m, "duration_s": sec(m * loop),
                      "first_repeat_s": sec(start + loop), "first_repeat_bar": op["o"] + L}
        else:  # dropout
            start = out_len + int(db[s] - pos)
            play(pos, db[s + DROPOUT_BARS])
            end = out_len
            pos = db[s + DROPOUT_BARS]
            params = {"src_start_bar": s, "src_start_s": sec(db[s]), "bars": DROPOUT_BARS, "mode": op["mode"]}
            params.update({"gain_db": DROPOUT_GAIN_DB} if op["mode"] == "gain" else
                          {"cutoff_hz": DROPOUT_LOWCUT_HZ, "filter": f"butterworth highpass order "
                           f"{DROPOUT_LOWCUT_ORDER}, zero phase"})
        faults.append({"type": kind, "start_s": sec(start), "end_s": sec(end), "start_sample": int(start),
                       "end_sample": int(end), "bar_index": op["o"], "params": params})
    play(pos, n)

    y = np.concatenate([x[a:b] for a, b, _ in segs])
    out_db = np.concatenate([o + db[(db >= a) & (db < b)] - a for a, b, o in segs]).astype(np.int64)
    for fr in faults:  # the planned bar must be where the sample actually landed
        bar = int(np.searchsorted(out_db, fr["start_sample"], side="right")) - 1
        if bar != fr["bar_index"]:
            raise AssertionError(f"{fr['type']} planned at bar {fr['bar_index']} landed in bar {bar}")
        fr["end_bar_index"] = int(np.searchsorted(out_db, fr["end_sample"], side="right")) - 1
    return y, out_db, faults


def apply_dropouts(y, sr, faults):
    """Apply dropout faults in place: instant on and off at the recorded samples."""
    for fr in faults:
        if fr["type"] != "dropout":
            continue
        a, b = fr["start_sample"], fr["end_sample"]
        if fr["params"]["mode"] == "gain":
            y[a:b] *= 10.0 ** (DROPOUT_GAIN_DB / 20.0)
        else:
            pad = int(sr)  # filter a padded window so the region itself has no filter edge transient
            lo, hi = max(0, a - pad), min(len(y), b + pad)
            sos = butter(DROPOUT_LOWCUT_ORDER, DROPOUT_LOWCUT_HZ, "highpass", fs=sr, output="sos")
            y[a:b] = sosfiltfilt(sos, y[lo:hi], axis=0)[a - lo:b - lo]
    return y


def make_version(x, sr, db, rng, types=None):
    ops, notes, requested = plan_version(x, sr, db, rng, types)
    y, out_db, faults = render(x, sr, db, ops)
    return apply_dropouts(y, sr, faults), out_db, faults, notes, requested


# ---------------------------------------------------------------- corpus

def _secs(samples, sr):
    return [round(int(v) / sr, 6) for v in samples]


def process_track(args):
    path, grid, seed, faulted_dir = args
    tid = track_id(path)
    if not grid["ok"]:
        return [], [f"{tid}: beat tracker failed ({grid['error']}): track skipped"]
    x, sr = sf.read(str(path), dtype="float32", always_2d=True)
    db = np.array([int(round(t * sr)) for t in grid["downbeats"] if t * sr < len(x)], dtype=np.int64)
    versions, notes = [], []
    for v in range(VERSIONS_PER_TRACK):
        rng = np.random.default_rng([seed, zlib.crc32(tid.encode()), v])
        y, out_db, faults, vnotes, requested = make_version(x, sr, db, rng)
        notes += [f"{tid} v{v}: {n}" for n in vnotes]
        if not faults:
            continue
        out = Path(faulted_dir) / f"{tid}__v{v}.wav"
        sf.write(str(out), np.clip(y, -1.0, 1.0), sr, subtype="PCM_16")
        versions.append({"id": f"{tid}__v{v}", "track_id": tid, "version": v, "path": str(out),
                         "source_path": str(path), "sr": sr, "duration_s": round(len(y) / sr, 6),
                         "requested_types": requested, "notes": vnotes,
                         "bars_s": _secs(out_db, sr), "faults": faults})
    if not versions:
        notes.append(f"{tid}: no version fits any fault: track skipped")
    return versions, notes


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--seed", type=int, default=0)
    ap.add_argument("--data-root", type=Path, default=DATA_ROOT)
    ap.add_argument("--source-dir", type=Path, default=SOURCE_DIR)
    ap.add_argument("--manifest", type=Path, default=REPO_MANIFEST, help="repo copy of the manifest")
    ap.add_argument("--jobs", type=int, default=6)
    args = ap.parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(message)s")
    log.info("seed=%d data_root=%s source_dir=%s", args.seed, args.data_root, args.source_dir)
    t0 = time.time()

    paths = sorted(args.source_dir.glob("*.wav"))
    if not paths:
        sys.exit(f"no .wav files in {args.source_dir}")
    ids = [track_id(p) for p in paths]
    if len(set(ids)) != len(ids):
        sys.exit("track ids collide; rename the sources")
    beats_dir, faulted_dir = args.data_root / "beats", args.data_root / "faulted"
    beats_dir.mkdir(parents=True, exist_ok=True)
    faulted_dir.mkdir(parents=True, exist_ok=True)

    with Pool(args.jobs) as pool:
        grids = pool.map(_track_beats_job, [(p, beats_dir) for p in paths])
        log.info("beat grids ready (%.0f s)", time.time() - t0)
        results = pool.map(process_track, [(p, g, args.seed, faulted_dir) for p, g in zip(paths, grids)])

    versions, notes, negatives = [], [], []
    for p, g, (vs, ns) in zip(paths, grids, results):
        versions += vs
        notes += ns
        info = sf.info(str(p))
        sr = info.samplerate
        negatives.append({"track_id": track_id(p), "path": str(p), "sr": sr,
                          "bars_s": [round(t, 6) for t in g["downbeats"]] if g["ok"] else None,
                          "beat_tracker_ok": g["ok"]})
    counts = {t: sum(f["type"] == t for v in versions for f in v["faults"]) for t in FAULT_TYPES}
    manifest = {
        "generator": "critic/inject_faults.py", "seed": args.seed, "beat_tracker": TRACKER,
        "params": {k: v for k, v in globals().items() if k.isupper() and isinstance(v, (int, float, tuple))},
        "conventions": {
            "timeline": "start_s/end_s/start_sample/end_sample/bar_index refer to the faulted output file",
            "bars_s": "output downbeat times; bar i spans bars_s[i]..bars_s[i+1] (last bar ends at duration_s)",
            "splice/jump": "instantaneous: start_s == end_s at the discontinuity",
            "freeze": "start_s = start of the first of `copies` identical loop copies, end_s = end of the last",
            "dropout": "start_s/end_s = the 4-bar region, switched on and off instantly",
            "end_bar_index": "bar containing end_s; spacing rule: next.bar_index - prev.end_bar_index >= 16",
        },
        "counts": {"tracks": len(paths), "tracks_with_versions": len({v["track_id"] for v in versions}),
                   "versions": len(versions), "negatives": len(negatives), "faults": counts},
        "log": notes, "negatives": negatives, "versions": versions,
    }
    text = json.dumps(manifest, indent=1, sort_keys=True) + "\n"
    for dest in (args.manifest, args.data_root / "manifest.json"):
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_text(text)
    for n in notes:
        log.info("note: %s", n)
    log.info("versions=%d negatives=%d faults=%s", len(versions), len(negatives), counts)
    log.info("manifest sha256=%s", hashlib.sha256(text.encode()).hexdigest())
    log.info("runtime %.1f s", time.time() - t0)


if __name__ == "__main__":
    main()
