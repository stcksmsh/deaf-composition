"""K0 cut detector: flag splices, unprepared jumps, freezes and dropouts.

Beat-synchronous features (MFCC, chroma, spectral flux, RMS), a self-similarity
matrix with Foote checkerboard novelty (kernels of 8, 16 and 32 beats), the
loudness jump at each candidate, and a pre-boundary ramp feature (trend of
energy, brightness and onset density over the 2-8 bars before it). A cut is
flagged where novelty is high (also against the file's own novelty) and no
ramp prepares it; a stumble in the beat grid flags off-bar splices. Freezes are runs of
near-identical beats at a fixed lag; dropouts are sudden level drops that come
back. Beat grids come from madmom run on each file itself, never from the
manifest; the manifest's bars are used only for scoring.

Thresholds are tuned on a seeded split of the source tracks and reported on
the held-out tracks; see critic/K0_REPORT.md.
"""
import argparse
import itertools
import json
import logging
import sys
import time
from multiprocessing import Pool
from pathlib import Path

import numpy as np
import soundfile as sf
from scipy.fft import dct
from scipy.signal import find_peaks, resample_poly

sys.path.insert(0, str(Path(__file__).resolve().parent))
import inject_faults as fi  # noqa: E402

log = logging.getLogger("k0_detect")

DATA_ROOT = fi.DATA_ROOT
SR = 22050
NFFT = 2048
HOP = 512
FPS = SR / HOP
MEL_FLOOR = 1e-2               # mel power floor, ~75 dB under a full-scale sine
N_MELS = 64
N_MFCC = 20
KERNELS = (8, 16, 32)          # Foote kernel widths, in beats
RAMP_BARS = range(2, 9)        # ramp windows, in bars before the candidate
LOW_HZ = 150.0                 # top of the "low band" used for high-pass dropouts
HIGH_HZ = 500.0                # bands above this must not move in a high-pass dropout
FREEZE_LAGS = (3, 4, 6, 8)     # candidate loop lengths, in beats (1-2 bars of 3/4 or 4/4)
FEATURES_VERSION = 2


# ---------------------------------------------------------------- frame features

def _mel_fb(n_mels=N_MELS, fmin=30.0, fmax=11000.0):
    hz = np.fft.rfftfreq(NFFT, 1 / SR)
    mel = lambda f: 2595 * np.log10(1 + f / 700)  # noqa: E731
    pts = 700 * (10 ** (np.linspace(mel(fmin), mel(fmax), n_mels + 2) / 2595) - 1)
    fb = np.zeros((len(hz), n_mels), np.float32)
    for m in range(n_mels):
        lo, c, hi = pts[m:m + 3]
        fb[:, m] = np.clip(np.minimum((hz - lo) / (c - lo), (hi - hz) / (hi - c)), 0, None)
    return fb, pts[1:-1]


_MEL_FB, MEL_CENTRES = _mel_fb()


def _chroma_map():
    hz = np.fft.rfftfreq(NFFT, 1 / SR)
    ok = (hz >= 55) & (hz <= 5000)
    pc = np.round(12 * np.log2(np.where(ok, hz, 440) / 440) + 69).astype(int) % 12
    cm = np.zeros((len(hz), 12), np.float32)
    cm[np.flatnonzero(ok), pc[ok]] = 1
    return cm


def load_mono(path):
    x, sr = sf.read(str(path), dtype="float32", always_2d=True)
    m = x.mean(axis=1)
    if sr != SR:
        g = np.gcd(sr, SR)
        m = resample_poly(m, SR // g, sr // g).astype(np.float32)
    return m


def frame_features(y):
    """Per-frame features; frame i is centred at i * HOP / SR seconds."""
    pad = np.pad(y, (NFFT // 2, NFFT // 2))
    frames = np.lib.stride_tricks.sliding_window_view(pad, NFFT)[::HOP]
    win = np.hanning(NFFT).astype(np.float32)
    hz = np.fft.rfftfreq(NFFT, 1 / SR)
    out = {k: [] for k in ("logmel", "chroma", "rms_db", "centroid", "low_db")}
    fb, cm = _MEL_FB, _chroma_map()
    for s in range(0, len(frames), 4096):  # chunks keep memory flat
        f = frames[s:s + 4096]
        p = np.abs(np.fft.rfft(f * win, axis=1)).astype(np.float32) ** 2
        tot = p.sum(axis=1) + 1e-10
        out["logmel"].append(10 * np.log10(p @ fb + MEL_FLOOR))
        c = p @ cm
        out["chroma"].append(c / (c.sum(axis=1, keepdims=True) + 1e-10))
        out["rms_db"].append(10 * np.log10(np.mean(f.astype(np.float64) ** 2, axis=1) + 1e-10))
        out["centroid"].append((p @ hz) / tot)
        out["low_db"].append(10 * np.log10(p[:, hz <= LOW_HZ].sum(axis=1) / NFFT + 1e-10))
    out = {k: np.concatenate(v).astype(np.float32) for k, v in out.items()}
    lm = out["logmel"]
    out["mfcc"] = dct(lm, type=2, norm="ortho", axis=1)[:, :N_MFCC].astype(np.float32)
    flux = np.r_[0, np.maximum(np.diff(lm, axis=0), 0).mean(axis=1)]
    out["flux"] = flux.astype(np.float32)
    return out


def cached_frames(path, cache_dir):
    cache = Path(cache_dir) / f"{fi.track_id(path)}.npz"
    if cache.exists():
        z = np.load(cache)
        if int(z["version"]) == FEATURES_VERSION:
            return {k: z[k] for k in z.files if k != "version"}
    y = load_mono(path)
    feats = frame_features(y)
    feats["duration"] = np.float64(len(y) / SR)
    cache.parent.mkdir(parents=True, exist_ok=True)
    np.savez(cache, version=FEATURES_VERSION, **feats)
    return feats


# ---------------------------------------------------------------- beat features

def _span_mean(x, starts, ends):
    """Mean of x over [starts[i], ends[i]) along axis 0, row k covering [k, k+1).

    Edges may be fractional (rows are weighted by overlap), so a span's mean
    moves smoothly with its edges: an exact repeat whose period is not a whole
    number of frames still gives near-equal means."""
    c = np.concatenate([np.zeros((1,) + x.shape[1:]), np.cumsum(x, axis=0, dtype=np.float64)])
    shape = (-1,) + (1,) * (x.ndim - 1)

    def at(e):
        e = np.clip(np.asarray(e, float), 0, len(x))
        i = np.minimum(np.floor(e).astype(int), len(x) - 1)
        return c[i] + (e - i).reshape(shape) * (c[i + 1] - c[i])

    ends, starts = np.asarray(ends, float), np.asarray(starts, float)
    return (at(ends) - at(starts)) / (ends - starts).reshape(shape)


def _db_mean(db, starts, ends):
    return 10 * np.log10(_span_mean(10 ** (db / 10), starts, ends) + 1e-10)


def _zscore(x):
    return (x - x.mean(axis=0)) / (x.std(axis=0) + 1e-6)


def foote_novelty(S, k):
    """Checkerboard novelty at every boundary j (between rows j-1 and j) of S, kernel width k."""
    n, h = len(S), k // 2
    g = np.exp(-0.5 * ((np.arange(h) + 0.5) / (h / 2)) ** 2)
    nov = np.zeros(n)
    for j in range(1, n):
        a = np.arange(max(0, j - h), j)
        b = np.arange(j, min(n, j + h))
        wa, wb = g[j - 1 - a], g[b - j]
        wa, wb = wa / wa.sum(), wb / wb.sum()
        nov[j] = wa @ S[np.ix_(a, a)] @ wa + wb @ S[np.ix_(b, b)] @ wb - 2 * wa @ S[np.ix_(a, b)] @ wb
    return nov


def beat_analysis(fr, grid):
    """Beat-level series, self-similarity and novelty for one file.

    Boundary j is the start of beat j (time tb[j]).
    """
    dur = float(fr["duration"])
    nfr = len(fr["flux"])
    tb = np.array([t for t, _ in grid["beats"]], float)
    pos = np.array([p for _, p in grid["beats"]], int)
    ibi = float(np.median(np.diff(tb)))
    edges = np.r_[tb, min(dur, tb[-1] + ibi)]
    fpos = np.clip(edges * FPS + 0.5, 0, nfr)  # frame k covers [k, k+1) here
    st, en = fpos[:-1], fpos[1:]
    keep = en > st + 1
    tb, pos, st, en = tb[keep], pos[keep], st[keep], en[keep]

    peaks, _ = find_peaks(fr["flux"], prominence=np.median(fr["flux"]) + 1e-6, distance=3)
    onset = np.zeros(nfr)
    onset[peaks] = FPS  # onsets per second once averaged over a span
    B = {
        "mfcc": _span_mean(fr["mfcc"], st, en),
        "logmel": _span_mean(fr["logmel"], st, en),
        "chroma": _span_mean(fr["chroma"], st, en),
        "rms_db": _db_mean(fr["rms_db"], st, en),
        "low_db": _db_mean(fr["low_db"], st, en),
        "bright": np.log2(_span_mean(fr["centroid"], st, en) + 1.0),
        "flux": _span_mean(fr["flux"], st, en),
        "density": _span_mean(onset, st, en),
    }
    X = np.hstack([_zscore(B["mfcc"][:, 1:]), _zscore(B["chroma"]),
                   _zscore(B["rms_db"][:, None]), _zscore(B["flux"][:, None])])
    Xn = X / (np.linalg.norm(X, axis=1, keepdims=True) + 1e-9)
    S = Xn @ Xn.T
    bar_of = np.maximum(np.cumsum(pos == 1) - 1, 0)
    nb = bar_of[-1] + 1
    bst = np.searchsorted(bar_of, np.arange(nb))
    ben = np.r_[bst[1:], len(bar_of)]
    bars = {"rms_db": _db_mean(B["rms_db"], bst, ben), "bright": _span_mean(B["bright"], bst, ben),
            "density": _span_mean(B["density"], bst, ben)}
    bpb = int(np.median(np.bincount(bar_of)))
    return {"tb": tb, "pos": pos, "bar_of": bar_of, "ibi": ibi, "bpb": bpb, "B": B, "X": X, "S": S,
            "nov": {k: foote_novelty(S, k) for k in KERNELS}, "bars": bars,
            "ramp": ramp_scores(bars, B, bar_of), "irr": beat_irregularity(tb),
            "duration": dur}


def ramp_scores(bars, B, bar_of):
    """Ramp before each bar line i: the largest trend of energy, brightness or
    onset density over the W = 2..8 bars before it. The trend is a line fitted
    to the beats of those bars; its score is the fitted change over the window,
    in units of the feature's spread over the file's bars (IQR / 1.35), times
    the fit's r^2, so a steady rise counts and beat-to-beat jitter does not.
    ramp[i] is NaN when bar i has fewer than 8 bars before it (no full window)."""
    nb = len(bars["rms_db"])
    bst = np.searchsorted(bar_of, np.arange(nb + 1))
    ramp = np.full(nb, np.nan)
    series = []
    for key, v in bars.items():
        q75, q25 = np.percentile(v, [75, 25])
        series.append(B[key] / ((q75 - q25) / 1.35 + 1e-6))
    for i in range(max(RAMP_BARS), nb):
        best = 0.0
        for W in RAMP_BARS:
            a, b = bst[i - W], bst[i]
            x = np.arange(b - a) - (b - a - 1) / 2
            for s in series:
                seg = s[a:b] - s[a:b].mean()
                slope = (x @ seg) / (x @ x)
                r2 = slope ** 2 * (x @ x) / (seg @ seg + 1e-12)
                best = max(best, abs(slope) * (b - a - 1) * r2)
        ramp[i] = best
    return ramp


# ---------------------------------------------------------------- detection

# What `tune` picks on the seed-0 training tracks (k0_detect.py --seed 0 re-tunes and
# logs them); detect() defaults to these, and the tests use them.
PARAMS = {
    "nov": 0.6,        # cut: min combined Foote novelty
    "nov_rel": 1.5,    # cut: min novelty relative to the file's 95th percentile
    "ramp": 3.0,       # cut: max ramp (spread units) for the cut to count as unprepared
    "irr": 0.2,        # glitch: min beat-interval irregularity
    "irr_nov": 0.0,    # glitch: min combined novelty within 2 beats
    "fz_dist": 0.5,    # freeze: max mean |log-mel difference| (dB), a beat vs the beat one loop later
    "fz_bars": 8,      # freeze: min run of near-identical beats, in bars
    "drop_db": 15.0,   # dropout: min broadband level step down (and back up), dB
    "drop_low_db": 60.0,  # dropout: same for the band below LOW_HZ
    "drop_shape": 5.0,    # dropout: max change of spectral shape across the step, dB
}


def _step_db(db, w):
    """step[j] = dB mean of beats [j, j+w) minus dB mean of beats [j-w, j); 0 where undefined."""
    n = len(db)
    c = np.r_[0, np.cumsum(10 ** (db / 10))]
    step = np.zeros(n)
    j = np.arange(w, n - w + 1)
    after = (c[j + w] - c[j]) / w
    before = (c[j] - c[j - w]) / w
    step[j] = 10 * np.log10(after + 1e-10) - 10 * np.log10(before + 1e-10)
    return step


def _local_max(x, r):
    return [j for j in range(len(x)) if x[j] > 0 and x[j] == x[max(0, j - r):j + r + 1].max()]


def _runs(mask):
    """(start, end_inclusive) of each run of True in mask."""
    d = np.diff(np.r_[0, mask.astype(int), 0])
    return list(zip(np.flatnonzero(d == 1), np.flatnonzero(d == -1) - 1))


def detect_cuts(an, p):
    """Splice/jump: a peak of combined novelty with no ramp before it. The peak must
    also stand out in its own file (>= nov_rel x the file's 95th percentile), so a
    track built from abrupt changes is held to its own norm."""
    tb, bar_of = an["tb"], an["bar_of"]
    nc = np.mean([an["nov"][k] for k in KERNELS], axis=0)
    floor = max(p["nov"], p["nov_rel"] * np.percentile(nc, 95))
    flags = []
    for j in _local_max(nc, 2):
        if nc[j] < floor:
            continue
        r = an["ramp"][bar_of[j]]
        if np.isnan(r) or r < p["ramp"]:  # NaN: under 8 bars in, novelty alone decides
            flags.append({"t": float(tb[j]), "type": "cut", "onset": True, "score": float(nc[j])})
    return flags


def beat_irregularity(tb):
    """irr[j] = |interval j - local median interval| / local median, interval j = tb[j]..tb[j+1]."""
    ibi = np.diff(tb)
    med = np.array([np.median(ibi[max(0, i - 8):i + 8]) for i in range(len(ibi))])
    return np.r_[np.abs(ibi - med) / med, 0.0]


def detect_glitch(an, p):
    """Splice timing cue: the beat grid tracked on the file itself stumbles (an interval far
    from the local tempo) where there is some novelty. An off-bar cut shifts the beat phase."""
    tb, irr = an["tb"], an["irr"]
    nc = np.mean([an["nov"][k] for k in KERNELS], axis=0)
    flags = []
    for j in _local_max(irr, 2):
        near = nc[max(0, j - 2):j + 3].max()
        if irr[j] >= p["irr"] and near >= p["irr_nov"]:
            flags.append({"t": float(tb[j]), "type": "glitch", "onset": True, "score": float(irr[j])})
    return flags


def loop_distance(an):
    """Per beat: the smallest mean |log-mel difference| (dB) to the beat one loop later
    over FREEZE_LAGS (inf where no lag fits), and the lag that gave it."""
    M, n = an["B"]["logmel"], len(an["tb"])
    dmin = np.full(n, np.inf)
    lag = np.zeros(n, int)
    for L in FREEZE_LAGS:
        d = np.full(n, np.inf)
        d[:n - L] = np.abs(M[L:] - M[:-L]).mean(axis=1)
        better = d < dmin
        dmin[better], lag[better] = d[better], L
    return dmin, lag


def detect_freeze(an, p):
    """Freeze: a run of at least fz_bars bars of beats matching the beat one loop length later."""
    tb, n = an["tb"], len(an["tb"])
    dmin, lag = loop_distance(an)
    flags = []
    for a, b in _runs(dmin < p["fz_dist"]):
        if b - a + 1 >= p["fz_bars"] * an["bpb"]:
            on, off = min(a + lag[a], n - 1), min(b + lag[b] + 1, n - 1)
            flags.append({"t": float(tb[on]), "type": "freeze", "onset": True, "score": float(b - a + 1)})
            flags.append({"t": float(tb[off]), "type": "freeze", "onset": False, "score": float(b - a + 1)})
    return flags


def detect_dropout(an, p):
    """Dropout: the broadband level falls by drop_db, or the low band (< LOW_HZ) by
    drop_low_db, and comes back by as much within 1-8 bars. The spectrum must keep
    its shape where it is not cut: a broadband drop must be even across the mel
    bands, a low-band drop must leave the bands above HIGH_HZ alone (both within
    drop_shape dB). A breakdown that takes instruments out changes the shape."""
    tb, bpb, M = an["tb"], an["bpb"], an["B"]["logmel"]
    high = MEL_CENTRES > HIGH_HZ
    flags = []
    for key, th in (("rms_db", p["drop_db"]), ("low_db", p["drop_low_db"])):
        step = _step_db(an["B"][key], bpb)

        def shape_kept(j):
            d = M[j:j + bpb].mean(axis=0) - M[max(0, j - bpb):j].mean(axis=0)
            dev = d.std() if key == "rms_db" else abs(d[high].mean())
            return dev <= p["drop_shape"]

        ups = [u for u in _local_max(step, bpb // 2) if step[u] >= th and shape_kept(u)]
        for j in _local_max(-step, bpb // 2):
            if -step[j] < th or not shape_kept(j):
                continue
            back = [u for u in ups if bpb <= u - j <= 8 * bpb]
            if back and not any(abs(f["t"] - tb[j]) < bpb * an["ibi"] for f in flags):
                flags.append({"t": float(tb[j]), "type": "dropout", "onset": True, "score": float(-step[j])})
                flags.append({"t": float(tb[back[0]]), "type": "dropout", "onset": False,
                              "score": float(step[back[0]])})
    return flags


DETECTORS = {"cut": detect_cuts, "glitch": detect_glitch, "freeze": detect_freeze, "dropout": detect_dropout}


def detect(an, p=PARAMS, skip=()):
    """All flags for one analysed file: dicts with t (s), type, onset (bool) and score.
    Detectors named in `skip` are left out."""
    return sorted((f for name, d in DETECTORS.items() if name not in skip for f in d(an, p)),
                  key=lambda f: f["t"])


# ---------------------------------------------------------------- scoring

def scoring_points(fault):
    """(onset_s, offset_s or None) the ear hears for a fault."""
    if fault["type"] == "freeze":
        return fault["params"]["first_repeat_s"], fault["end_s"]
    if fault["type"] == "dropout":
        return fault["start_s"], fault["end_s"]
    return fault["start_s"], None


def bar_at(bars_s, t):
    return int(np.searchsorted(bars_s, t, side="right")) - 1


def hit(flags, bars_s, t):
    """True if a flag lies within +-1 bar of time t, bars from the file's true grid."""
    b = bar_at(bars_s, t)
    return any(abs(bar_at(bars_s, f["t"]) - b) <= 1 for f in flags)


def split_tracks(track_ids, seed, n_test=10):
    ids = sorted(set(track_ids))
    perm = np.random.default_rng(seed).permutation(len(ids))
    test = sorted(ids[i] for i in perm[:n_test])
    return sorted(set(ids) - set(test)), test


def evaluate(results, manifest, tracks):
    """Recall per type (onset; offset reported apart) and false alarms per minute on the
    clean originals of `tracks`. results maps file id -> flags."""
    per = {t: {"n": 0, "onset_hits": 0, "offset_n": 0, "offset_hits": 0} for t in fi.FAULT_TYPES}
    early = 0
    for v in manifest["versions"]:
        if v["track_id"] not in tracks:
            continue
        bars_s, flags = np.asarray(v["bars_s"]), results[v["id"]]
        for f in v["faults"]:
            on, off = scoring_points(f)
            r = per[f["type"]]
            r["n"] += 1
            r["onset_hits"] += hit(flags, bars_s, on)
            early += bar_at(bars_s, on) < max(RAMP_BARS)
            if off is not None:
                r["offset_n"] += 1
                r["offset_hits"] += hit(flags, bars_s, off)
    n = sum(r["n"] for r in per.values())
    hits = sum(r["onset_hits"] for r in per.values())
    for r in per.values():
        r["recall"] = r["onset_hits"] / r["n"] if r["n"] else None
        r["offset_recall"] = r["offset_hits"] / r["offset_n"] if r["offset_n"] else None
    fa, minutes, fa_types = 0, 0.0, {}
    for neg in manifest["negatives"]:
        if neg["track_id"] not in tracks:
            continue
        flags = results[neg["track_id"]]
        fa += len(flags)
        minutes += sf.info(neg["path"]).duration / 60
        for f in flags:
            fa_types[f["type"]] = fa_types.get(f["type"], 0) + 1
    return {"tracks": len(tracks), "faults": n, "recall": hits / n if n else None, "per_type": per,
            "faults_under_8_bars_in": early, "clean_minutes": round(minutes, 2), "false_alarms": fa,
            "false_alarms_by_type": fa_types, "fa_per_min": fa / minutes if minutes else None}


# ---------------------------------------------------------------- tuning

GRID = {
    "cut": {"nov": [0.6, 0.7, 0.8, 1.0, 1.2, 1.4, 1.8, 9.9], "nov_rel": [0.0, 1.0, 1.25, 1.5, 2.0],
            "ramp": [0.5, 1.0, 1.5, 2.0, 2.5, 3.0, np.inf]},
    "glitch": {"irr": [0.1, 0.12, 0.15, 0.2, 0.25, 0.3, 99.0], "irr_nov": [0.0, 0.4, 0.6, 0.8]},
    "freeze": {"fz_dist": [0.25, 0.5, 0.75, 1.0, 1.5, 2.0], "fz_bars": [4, 8, 12, 16]},
    "dropout": {"drop_db": [6.0, 9.0, 12.0, 15.0, 99.0], "drop_low_db": [12.0, 20.0, 30.0, 40.0, 60.0, 99.0],
                "drop_shape": [1.0, 2.0, 3.0, 5.0, 99.0]},
}
TRAIN_FA_BUDGET = 0.8  # false alarms/min allowed on the training originals (margin under the 1.0 bar)


def tune(analyses, manifest, tracks, budget=TRAIN_FA_BUDGET):
    """Grid-search the thresholds on `tracks`: highest onset recall with false alarms/min
    on their clean originals <= budget (ties: fewer false alarms). Detectors are tuned
    jointly, since their hits overlap and their false alarms add up."""
    pts = [(v["id"], np.asarray(v["bars_s"]), scoring_points(f)[0])
           for v in manifest["versions"] if v["track_id"] in tracks for f in v["faults"]]
    vids = {fid for fid, _, _ in pts}
    minutes = sum(analyses[t]["duration"] for t in tracks) / 60
    options = []
    for name, grid in GRID.items():
        opts = []
        for combo in itertools.product(*grid.values()):
            p = dict(zip(grid, combo))
            flags = {fid: DETECTORS[name](analyses[fid], p) for fid in vids | set(tracks)}
            hits = np.array([hit(flags[fid], bars, t) for fid, bars, t in pts])
            opts.append((p, hits, sum(len(flags[t]) for t in tracks)))
        # drop options another one beats (same or more hits, same or fewer false alarms)
        options.append([o for i, o in enumerate(opts) if not any(
            (q[2] <= o[2]) and (q[1] >= o[1]).all() and ((q[2] < o[2]) or (q[1] > o[1]).any() or k < i)
            for k, q in enumerate(opts) if k != i)])
    best_key, best = None, None
    for combo in itertools.product(*options):
        fa = sum(c[2] for c in combo) / minutes
        if fa > budget:
            continue
        key = (np.logical_or.reduce([c[1] for c in combo]).mean(), -fa)
        if best_key is None or key > best_key:
            best_key, best = key, {k: v for c in combo for k, v in c[0].items()}
    return best


# ---------------------------------------------------------------- main

def analyse_file(args):
    path, beats_dir, frames_dir = args
    grid = fi.track_beats(path, beats_dir)
    if not grid["ok"]:
        return None
    an = beat_analysis(cached_frames(path, frames_dir), grid)
    an.pop("S")  # large, and only the plots need it
    return an


def _jsonable(p):
    return {k: (None if isinstance(v, float) and np.isinf(v) else v) for k, v in p.items()}


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--seed", type=int, default=0, help="seeds the train/test track split")
    ap.add_argument("--data-root", type=Path, default=DATA_ROOT)
    ap.add_argument("--jobs", type=int, default=6)
    ap.add_argument("--n-test", type=int, default=10, help="held-out source tracks")
    ap.add_argument("--no-glitch", action="store_true",
                    help="tune as usual, then score without the beat-stumble cue (which keys on the "
                         "injected off-bar phase shift); writes flags_no_glitch.json, summary_no_glitch.json")
    args = ap.parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(message)s")
    log.info("seed=%d data_root=%s", args.seed, args.data_root)
    t0 = time.time()

    manifest = json.loads((args.data_root / "manifest.json").read_text())
    out = args.data_root / "k0"
    frames_dir = out / "frames"
    files = {n["track_id"]: (n["path"], args.data_root / "beats") for n in manifest["negatives"]}
    files.update({v["id"]: (v["path"], out / "beats") for v in manifest["versions"]})
    (out / "beats").mkdir(parents=True, exist_ok=True)
    with Pool(args.jobs) as pool:
        res = pool.map(analyse_file, [(p, b, frames_dir) for p, b in files.values()], chunksize=1)
    analyses = dict(zip(files, res))
    failed = sorted(k for k, a in analyses.items() if a is None)
    for k in failed:
        log.info("beat tracker failed: %s excluded", k)
    analyses = {k: a for k, a in analyses.items() if a is not None}
    log.info("analysed %d files (%.0f s)", len(analyses), time.time() - t0)

    ok = [n["track_id"] for n in manifest["negatives"] if n["beat_tracker_ok"] and n["track_id"] in analyses]
    train, test = split_tracks(ok, args.seed, args.n_test)
    manifest = {**manifest, "versions": [v for v in manifest["versions"] if v["id"] in analyses]}
    params = tune(analyses, manifest, set(train))
    log.info("tuned on %d train tracks: %s", len(train), params)
    skip = ("glitch",) if args.no_glitch else ()
    flags = {k: detect(a, params, skip) for k, a in analyses.items()}
    summary = {
        "seed": args.seed, "skipped_detectors": list(skip), "split": {"train": train, "test": test}, "params": _jsonable(params),
        "train_fa_budget": TRAIN_FA_BUDGET, "excluded_files": failed,
        "train": evaluate(flags, manifest, set(train)), "test": evaluate(flags, manifest, set(test)),
    }
    t = summary["test"]
    summary["pass"] = bool(t["recall"] >= 0.7 and t["fa_per_min"] <= 1.0)
    sfx = "_no_glitch" if args.no_glitch else ""
    (out / f"flags{sfx}.json").write_text(json.dumps(flags, indent=1) + "\n")
    (out / f"summary{sfx}.json").write_text(json.dumps(summary, indent=1) + "\n")
    for part in ("train", "test"):
        s = summary[part]
        log.info("%s: recall %.3f (%s), fa/min %.2f", part, s["recall"],
                 ", ".join(f"{k} {v['recall']:.2f}" for k, v in s["per_type"].items() if v["n"]),
                 s["fa_per_min"])
    log.info("%s; wrote %s and %s (%.0f s)", "PASS" if summary["pass"] else "FAIL",
             out / f"flags{sfx}.json", out / f"summary{sfx}.json", time.time() - t0)


if __name__ == "__main__":
    main()
