"""Score one rendered track: K0 freeze and dropout, K2 jump, as events on the score's bar grid.

    score_track.py mix.wav --score score.json --out events.json   # bar grid from the score
    score_track.py mix.wav --score score.json --stems DIR --out events.json  # plus per-voice features
    score_track.py mix.wav --beats beats.json --out events.json   # madmom grid (corpus checks)
    score_track.py --train-k2                                     # the final K2 model, once
    score_track.py --validate                                     # Phase 0 corpus check

Only the detectors that passed Phase 0 are reported (critic/PHASE0_REPORT.md): K0 freeze and
dropout, K2 jump. K0 splice/jump, K2 freeze and K2 splice are not. Each event is
{type, bar, duration_bars, strength}; bars count from 0 at sample 0 on the grid.

Strength is 0..1 and reads the same way for every detector: 0.5 at the detector's
threshold, 1 at twice as far past it (capped).
- freeze: fz_dist / (2 * median loop distance of the run's beats), loop distance in dB.
- dropout: level step / (2 * drop_db), step in dB (low-band drops pass 60 dB, so read 1).
- jump: z / (2 * K2_JUMP_Z), z = the beat's IC robust-z'd by the file's own median and MAD.

With --score the output also holds the measured features of critic/features.py under
"features" (mix tables per section and per 4 bars; per voice when --stems names a directory
of per-voice WAVs). docs/critic-report.md describes them.

The composer runs this in the critic venv through a subprocess, never by import.
"""
import argparse
import hashlib
import io
import json
import subprocess
import sys
import time
from pathlib import Path

import numpy as np
import soundfile as sf
from scipy.signal import find_peaks

sys.path.insert(0, str(Path(__file__).resolve().parent))
import features as ft  # noqa: E402
import inject_faults as fi  # noqa: E402
import k0_detect as k0  # noqa: E402
import k2_surprise as k2  # noqa: E402

K2_FINAL = Path("/secondary/deaf-composition-data/k2/final")
K2_SEED = 0
SILENT_DBFS = -60.0     # a mix whose peak is below this is silent (same threshold as composer/gate.py)
BPB = k2.BEATS_PER_BAR  # 4/4 only: K2 was trained on 4-beat bars
# K2 jump threshold on a beat's IC, robust-z'd by the file's own median and MAD: a jump event
# is a local peak of that z at or above this value, at least one bar from a higher peak,
# whose 9-beat window lies past the warm-up and inside the file. Derived by `--validate`
# from the clean originals of the K0 training tracks only (out-of-fold Phase 0 seed-0
# models): the lowest z on K2_Z_GRID whose jump events stay within k0.TRAIN_FA_BUDGET
# false alarms per minute. No faulted file was used to set it.
K2_JUMP_Z = 16.0  # `--validate` on 2026-12-07: k2_jump_z_derived 16.0
K2_Z_GRID = np.round(np.arange(4.0, 40.01, 0.5), 2)


# ---------------------------------------------------------------- grids

def score_grid(score):
    """Beats [(t, position)] from a kabl-score: tempo_bpm, 4/4, bar 0 at sample 0."""
    if list(score.get("meter", [4, 4])) != [4, 4]:
        raise SystemExit(f"meter {score['meter']}: the critic handles 4/4 only")
    beat = 60.0 / float(score["tempo_bpm"])
    return [(k * beat, k % BPB + 1) for k in range(int(score["total_bars"]) * BPB)]


def beats_file_grid(path):
    bt = json.loads(Path(path).read_text())
    if not bt.get("ok"):
        raise SystemExit(f"{path}: beat tracking failed")
    return [(float(t), int(p)) for t, p in bt["beats"]]


def bar_of_time(downbeats, t):
    """Bar holding time t; bar 0 starts at the first downbeat (earlier times count as bar 0)."""
    return max(int(np.searchsorted(downbeats, t, side="right")) - 1, 0)


# ---------------------------------------------------------------- K2 model

def _sha256(data):
    return hashlib.sha256(data).hexdigest()


def load_k2(k2_dir=K2_FINAL):
    """The final K2 model, checked against its manifest's sha256. Returns (model, mean, std)."""
    k2_dir = Path(k2_dir)
    man = json.loads((k2_dir / "manifest.json").read_text())
    data = (k2_dir / man["weights"]["file"]).read_bytes()
    if _sha256(data) != man["weights"]["sha256"]:
        raise SystemExit(f"{k2_dir}: weights do not match the manifest sha256")
    torch = k2.torch_setup(man["seed"])
    ck = torch.load(io.BytesIO(data), weights_only=True)
    model = k2.make_model(torch, k2.N_MELS + 2)
    model.load_state_dict(ck["state"])
    model.eval()
    return model, ck["mean"].numpy(), ck["std"].numpy()


def train_k2(data_root, out_dir, seed=K2_SEED, jobs=4):
    """Train one K2 model on every clean original of the Phase 0 corpus (bars grid, as Phase 0
    trained) and write model.pt and manifest.json to out_dir. Refuses to overwrite."""
    import torch
    out_dir = Path(out_dir)
    if (out_dir / "model.pt").exists():
        raise SystemExit(f"{out_dir}/model.pt exists; the final model is read-only")
    data_root = Path(data_root)
    items = [it for it in k2.load_items(data_root, "bars") if it["clean"]]
    k2.compute_features(items, data_root / "k2", jobs, "bars")
    tracks = sorted({it["track_id"] for it in items})
    mean, std = k2.normaliser(items, set(tracks))
    t0 = time.time()
    model = k2.train_model([(it["feats"] - mean) / std for it in items], seed)
    secs = time.time() - t0
    buf = io.BytesIO()
    torch.save({"state": model.state_dict(), "mean": torch.from_numpy(mean),
                "std": torch.from_numpy(std)}, buf)
    out_dir.mkdir(parents=True, exist_ok=True)
    (out_dir / "model.pt").write_bytes(buf.getvalue())
    commit = subprocess.run(["git", "-C", str(Path(__file__).parent), "describe", "--always", "--dirty",
                             "--abbrev=40"], capture_output=True, text=True, check=False).stdout.strip()
    man = {"seed": seed, "epochs": k2.EPOCHS, "context_beats": k2.CONTEXT, "hidden": k2.HIDDEN,
           "threads": k2.THREADS, "grid": "bars", "commit": commit, "train_seconds": round(secs, 1),
           "data": {"manifest": str(data_root / "manifest.json"),
                    "manifest_sha256": _sha256((data_root / "manifest.json").read_bytes()),
                    "clean_originals": tracks},
           "weights": {"file": "model.pt", "sha256": _sha256(buf.getvalue())}}
    (out_dir / "manifest.json").write_text(json.dumps(man, indent=1, sort_keys=True) + "\n")
    return man


# ---------------------------------------------------------------- detectors

def _strength(x):
    return round(float(min(1.0, max(0.0, x))), 2)


def k0_events(path, beats, p=k0.PARAMS):
    """Freeze and dropout events (with onset/offset seconds) from the Phase 0 K0 detectors."""
    y = k0.load_mono(path)
    fr = k0.frame_features(y)
    fr["duration"] = np.float64(len(y) / k0.SR)
    an = k0.beat_analysis(fr, {"beats": beats})
    out = []
    fz = k0.detect_freeze(an, p)
    dmin, _ = k0.loop_distance(an)
    runs = [(a, b) for a, b in k0._runs(dmin < p["fz_dist"]) if b - a + 1 >= p["fz_bars"] * an["bpb"]]
    assert len(fz) == 2 * len(runs)
    for (on, off), (a, b) in zip(zip(fz[::2], fz[1::2]), runs):
        d = float(np.median(dmin[a:b + 1]))
        out.append(("freeze", on["t"], off["t"], _strength(p["fz_dist"] / (2 * d) if d > 0 else 1.0)))
    dr = k0.detect_dropout(an, p)
    for on, off in zip(dr[::2], dr[1::2]):
        out.append(("dropout", on["t"], off["t"], _strength(on["score"] / (2 * p["drop_db"]))))
    return out


def k2_spikes(x, sr, beat_times, model, mean, std):
    """Robust-z IC per beat (NaN in the warm-up), or None if the track is too short for K2."""
    dur = len(x) / sr
    beat_times = np.asarray([t for t in beat_times if t < dur])
    if len(k2.valid_centres(len(beat_times))) == 0:
        return beat_times, None
    feats = k2.beat_features(x, sr, beat_times, dur)
    ic = k2.information_content(model, (feats - mean) / std)
    med = np.nanmedian(ic)
    mad = 1.4826 * np.nanmedian(np.abs(ic - med))
    if not mad > 0:  # IC without spread (e.g. near-silence): no usable z
        return beat_times, None
    return beat_times, (ic - med) / mad


def jump_peaks(z, thr):
    """Beat indices of IC peaks >= thr, at least one bar apart, with a full spike window."""
    zz = np.where(np.isnan(z), -np.inf, z)
    pk, _ = find_peaks(np.r_[-np.inf, zz, -np.inf], height=thr, distance=BPB)
    pk = pk - 1
    c = k2.valid_centres(len(z))
    return [int(i) for i in pk if c[0] <= i <= c[-1]]


# ---------------------------------------------------------------- scoring

def analyse(path, beats, k2_model, jump_z):
    """Events with seconds (internal), plus summary and notes."""
    x, sr = sf.read(str(path), dtype="float32", always_2d=True)
    tb = np.array([t for t, _ in beats])
    downbeats = np.array([t for t, pos in beats if pos == 1])
    dur = len(x) / sr
    notes = []
    peak = float(np.max(np.abs(x))) if x.size else 0.0
    if peak < 10 ** (SILENT_DBFS / 20):
        n_bars = len(downbeats)
        notes.append(f"silent mix (peak under {SILENT_DBFS:g} dBFS): detectors not run")
        return [("dropout", 0.0, None, 1.0)], {"bars": n_bars, "k2_ran": False}, notes
    raw = []
    if np.sum(tb < dur) >= 2 * BPB:
        raw += k0_events(path, beats)
    else:
        notes.append("track shorter than 2 bars: no K0 events")
    _, z = k2_spikes(x.mean(axis=1), sr, [t for t, _ in beats], *k2_model)
    if z is None:
        notes.append(f"no jump events: track shorter than the K2 context ({k2.CONTEXT + 2 * k2.HALF_WIN + 1}"
                     " beats) or its IC has no spread")
    else:
        for i in jump_peaks(z, jump_z):
            raw.append(("jump", float(tb[i]), float(tb[i]), _strength(z[i] / (2 * jump_z))))
    summary = {"bars": len(downbeats), "k2_ran": z is not None}
    return raw, summary, notes


def to_events(raw, downbeats, n_bars):
    ev = []
    for ty, on, off, s in raw:
        b = min(bar_of_time(downbeats, on), max(n_bars - 1, 0))
        e = n_bars if off is None else bar_of_time(downbeats, off)  # None: to the end
        ev.append({"type": ty, "bar": b, "duration_bars": max(e - b, 0), "strength": s})
    return sorted(ev, key=lambda e: (e["bar"], e["type"], -e["strength"]))


def score_track(path, beats, k2_model, jump_z=K2_JUMP_Z):
    """The events.json object for one WAV on the given beat grid."""
    raw, summary, notes = analyse(path, beats, k2_model, jump_z)
    downbeats = np.array([t for t, pos in beats if pos == 1])
    events = to_events(raw, downbeats, summary["bars"])
    for ty in ("freeze", "dropout", "jump"):
        sel = [e for e in events if e["type"] == ty]
        summary[f"{ty}_events"] = len(sel)
        if ty != "jump":
            summary[f"{ty}_bars"] = sum(e["duration_bars"] for e in sel)
    return {"schema": "critic-events/1", "events": events, "summary": summary, "notes": notes,
            "thresholds": {"fz_dist_db": k0.PARAMS["fz_dist"], "fz_bars": k0.PARAMS["fz_bars"],
                           "drop_db": k0.PARAMS["drop_db"], "drop_low_db": k0.PARAMS["drop_low_db"],
                           "drop_shape_db": k0.PARAMS["drop_shape"], "jump_z": jump_z}}


def dumps(obj):
    return json.dumps(obj, indent=1, sort_keys=True) + "\n"


# ---------------------------------------------------------------- Phase 0 corpus check

def validate(data_root, jobs=6):
    """K0 freeze/dropout recall and false alarms on the Phase 0 held-out tracks (seed-0 split),
    and K2 jump coincidence with out-of-fold Phase 0 seed-0 models. Derives K2_JUMP_Z first
    from the clean originals of the K0 training tracks."""
    from multiprocessing import Pool
    data_root = Path(data_root)
    m = json.loads((data_root / "manifest.json").read_text())
    split = json.loads((data_root / "k0" / "summary_no_glitch.json").read_text())["split"]
    train, test = set(split["train"]), set(split["test"])
    files = [("clean", n["track_id"], n["path"], data_root / "beats" / f"{n['track_id']}.json", None)
             for n in m["negatives"] if n["track_id"] in train | test]
    files += [("version", v["track_id"], v["path"],
               data_root / "k0" / "beats" / f"{v['track_id']}-v{v['version']}.json", v)
              for v in m["versions"]]
    with Pool(jobs) as pool:
        res = pool.map(_validate_job, [(f, str(data_root)) for f in files], chunksize=1)
    clean = [r for f, r in zip(files, res) if f[0] == "clean"]

    def fa_jumps(rows, thr):
        n = sum(sum(1 for i in r["jump_peaks"] if r["z"][i] >= thr) for r in rows)
        return n, n / (sum(r["dur"] for r in rows) / 60)

    budget = k0.TRAIN_FA_BUDGET
    tr = [r for r in clean if r["track"] in train]
    jump_z = next(float(t) for t in K2_Z_GRID if fa_jumps(tr, t)[1] <= budget)
    out = {"k2_jump_z_derived": jump_z, "train_fa_budget": budget, "k0_test_tracks": sorted(test)}
    jz = K2_JUMP_Z
    out["k2_jump_z_used"] = jz

    def hit(times, bars_s, t):
        return k0.hit([{"t": u} for u in times], np.asarray(bars_s), t)

    def by_type(r, ty):
        if ty == "jump":
            return [r["tb"][i] for i in r["jump_peaks"] if r["z"][i] >= jz]
        return [on for t, on, _, _ in r["k0"] if t == ty]

    for name, tracks in (("held_out", test), ("all_25", train | test)):
        rec = {}
        for f, r in zip(files, res):
            if f[0] != "version" or f[1] not in tracks:
                continue
            for flt in f[4]["faults"]:
                if flt["type"] not in ("freeze", "dropout", "jump"):
                    continue
                t = k0.scoring_points(flt)[0]
                d = rec.setdefault(flt["type"], {"n": 0, "hits": 0})
                d["n"] += 1  # a hit: an event of the fault's own type within +-1 bar
                d["hits"] += hit(by_type(r, flt["type"]), f[4]["bars_s"], t)
        for d in rec.values():
            d["recall"] = round(d["hits"] / d["n"], 4)
        cl = [r for r in clean if r["track"] in tracks]
        minutes = sum(r["dur"] for r in cl) / 60
        fa = {ty: sum(len(by_type(r, ty)) for r in cl) for ty in ("freeze", "dropout", "jump")}
        out[name] = {"recall": rec, "clean_minutes": round(minutes, 2), "false_alarms": fa,
                     "fa_per_min": {k: round(v / minutes, 3) for k, v in fa.items()}}
    # chance: share of held-out version bars within +-1 bar of some jump event
    near = tot = 0
    for f, r in zip(files, res):
        if f[0] == "version" and f[1] in test:
            bars_s = np.asarray(f[4]["bars_s"])
            eb = {k0.bar_at(bars_s, u) for u in by_type(r, "jump")}
            near += sum(any(abs(b - e) <= 1 for e in eb) for b in range(len(bars_s)))
            tot += len(bars_s)
    out["held_out"]["jump_chance_coincidence"] = round(near / tot, 4)
    return out


def _validate_job(args):
    (_, track, path, beats_path, _), data_root = args
    beats = beats_file_grid(beats_path)
    fold = _fold_model(Path(data_root), track)
    x, sr = sf.read(path, dtype="float32", always_2d=True)
    tb, z = k2_spikes(x.mean(axis=1), sr, [t for t, _ in beats], *fold)
    return {"track": track, "dur": len(x) / sr, "k0": k0_events(path, beats),
            "tb": tb, "z": z, "jump_peaks": [] if z is None else jump_peaks(z, float(K2_Z_GRID[0]))}


_FOLDS = {}


def _fold_model(data_root, track):
    """The Phase 0 seed-0 fold model that never saw `track`."""
    import torch
    if not _FOLDS:
        torch = k2.torch_setup(K2_SEED)
        for f in range(k2.N_FOLDS):
            ck = torch.load(data_root / "k2" / f"model_seed{K2_SEED}_fold{f}.pt", weights_only=False)
            model = k2.make_model(torch, k2.N_MELS + 2)
            model.load_state_dict(ck["state"])
            model.eval()
            for t in ck["test"]:
                _FOLDS[t] = (model, ck["mean"], ck["std"])
    return _FOLDS[track]


# ---------------------------------------------------------------- main

def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("wav", nargs="?", type=Path)
    g = ap.add_mutually_exclusive_group()
    g.add_argument("--score", type=Path, help="score.json (kabl-score/1): the bar grid")
    g.add_argument("--beats", type=Path, help="madmom beats JSON instead of the score grid")
    ap.add_argument("--stems", type=Path, help="directory of per-voice WAVs for per-voice features (with --score)")
    ap.add_argument("--out", type=Path, help="events.json")
    ap.add_argument("--k2-dir", type=Path, default=K2_FINAL)
    ap.add_argument("--data-root", type=Path, default=fi.DATA_ROOT)
    ap.add_argument("--train-k2", action="store_true", help="train the final K2 model into --k2-dir")
    ap.add_argument("--validate", action="store_true", help="Phase 0 corpus check; prints JSON")
    args = ap.parse_args(argv)
    if args.train_k2:
        print(dumps(train_k2(args.data_root, args.k2_dir)), end="")
        return
    if args.validate:
        print(dumps(validate(args.data_root)), end="")
        return
    if not (args.wav and args.out and (args.score or args.beats)):
        ap.error("need mix.wav, --out and one of --score or --beats")
    if args.stems and not args.score:
        ap.error("--stems needs --score: features use the score's sections")
    score = json.loads(args.score.read_text()) if args.score else None
    beats = score_grid(score) if score else beats_file_grid(args.beats)
    t0 = time.time()
    res = score_track(args.wav, beats, load_k2(args.k2_dir))
    if score:
        res["features"] = ft.features(args.wav, score, args.stems)
    args.out.write_text(dumps(res))
    print(f"{len(res['events'])} events in {time.time() - t0:.1f} s -> {args.out}", file=sys.stderr)


if __name__ == "__main__":
    main()
