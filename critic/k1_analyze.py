"""K1: is the afekt brain a critic? Per-beat discontinuity scores from its readouts, at injected faults vs chance and vs real section boundaries.

  /secondary/Programming/Github/ai-album/.venv/bin/python critic/k1_analyze.py --seed 0

Reads the adapter JSON under /secondary/deaf-composition-data/critic/k1/{clean,faulted}/ (critic/k1_run.py), the slice 2 manifest, and
references/_boundaries/*.manifest.json. Writes /secondary/deaf-composition-data/critic/k1/summary.json and critic/plots/k1_*.png.

Fixed before any fault result was looked at (also in K1_REPORT.md):
  lanes   surprisal L1..L4, arousal, selfsimilarity, coherence L1..L4 (10 lanes). Not used: gain/exponent (block-held functions of arousal),
          layer_mean_re (an oscillating trace whose beat mean carries no level), input_rms (an input, not a readout).
  beats   each slice 2 bar (bars_s, madmom downbeats; every track is 4/4) split into 4 equal beats, on each file's own timeline, for clean and
          faulted alike (the same grid is the model's beat-phase input, k1_run.py). Lane value at beat i = mean of its samples in
          [b_i, b_i+1). A beat is valid when all 10 lanes are finite.
  z       per file and lane, robust z over valid beats: (x - median) / (1.4826 MAD).
  scores  deriv (primary)  mean over lanes of |z[i] - z[i-1]|
          cp               mean over lanes of |mean z[i..i+3] - mean z[i-4..i-1]|  (4-beat change point at beat i)
          surp             robust z of the beat's max of the mean of the L1 and L2 surprisal (the model's own short-horizon surprise)
  event   score of an event (fault or boundary) at time t = max score over the beats of bars b - 1, b, b + 1, b = the bar holding t
          (+-1 bar). Excluded (counted) when any of those beats is invalid (warm-up NaN) or the window leaves the bar grid.
          Faults are scored at their onset: start_s, but first_repeat_s (the first loop seam) for freeze;
          freeze and dropout also at end_s, reported separately (freeze@end, dropout@end).
  colocation  mean event score over faults; null = the same number of positions per file drawn without replacement from that file's
          eligible bars; one-sided permutation p, N permutations with --seed.
  auc     P(fault event score > boundary event score), ties 0.5; boundaries = section starts (references/_boundaries) of the 25 clean
          originals, t = 0 dropped.
  pass    deriv: colocation p < 0.05 and AUC >= 0.7.
"""
import argparse
import json
from pathlib import Path

import numpy as np

CRITIC = Path("/secondary/deaf-composition-data/critic")
K1 = CRITIC / "k1"
MANIFEST = CRITIC / "manifest.json"
BOUNDS = Path("/secondary/Programming/Github/ai-album/references/_boundaries")
HERE = Path(__file__).resolve().parent
LANES = (("surprisal", 0), ("surprisal", 1), ("surprisal", 2), ("surprisal", 3), ("arousal", None), ("selfsimilarity", None),
         ("coherence", 0), ("coherence", 1), ("coherence", 2), ("coherence", 3))
BPB = 4    # beats per bar (every slice 2 track tracked 4/4)
CP_W = 4
SCORES = ("deriv", "cp", "surp")
PRIMARY = "deriv"
P_MAX, AUC_MIN = 0.05, 0.7


# ---- pure functions (tested in critic/tests/test_k1_scores.py) -------------------------------------------------------------------------

def beat_means(t, v, beats):
    """Samples (t, v) -> (len(beats) - 1,) mean of finite v in [b_i, b_i+1); NaN where none."""
    t, v, beats = np.asarray(t, float), np.asarray(v, float), np.asarray(beats, float)
    idx = np.searchsorted(beats, t, side="right") - 1
    nb = len(beats) - 1
    ok = (idx >= 0) & (idx < nb) & np.isfinite(v)
    s = np.bincount(idx[ok], v[ok], minlength=nb)
    c = np.bincount(idx[ok], minlength=nb)
    with np.errstate(invalid="ignore"):
        return np.where(c > 0, s / np.maximum(c, 1), np.nan)


def beat_max(t, v, beats):
    t, v, beats = np.asarray(t, float), np.asarray(v, float), np.asarray(beats, float)
    idx = np.searchsorted(beats, t, side="right") - 1
    nb = len(beats) - 1
    out = np.full(nb, -np.inf)
    ok = (idx >= 0) & (idx < nb) & np.isfinite(v)
    np.maximum.at(out, idx[ok], v[ok])
    return np.where(np.isfinite(out), out, np.nan)


def robust_z(x):
    x = np.asarray(x, float)
    f = np.isfinite(x)
    if f.sum() < 2:
        return np.full_like(x, np.nan)
    med = np.median(x[f])
    mad = 1.4826 * np.median(np.abs(x[f] - med))
    return (x - med) / (mad if mad > 0 else (np.std(x[f]) or 1.0))


def score_deriv(Z):
    """Z (nb, L) -> (nb,) mean over lanes of |Z[i] - Z[i-1]|; NaN at i = 0 or where any lane is NaN."""
    d = np.full(len(Z), np.nan)
    d[1:] = np.abs(np.diff(Z, axis=0)).mean(1)
    return d


def score_cp(Z, w=CP_W):
    """Z (nb, L) -> (nb,) mean over lanes of |mean Z[i..i+w-1] - mean Z[i-w..i-1]|; NaN where a window leaves the track or holds NaN."""
    n = len(Z)
    out = np.full(n, np.nan)
    for i in range(w, n - w + 1):
        out[i] = np.abs(Z[i:i + w].mean(0) - Z[i - w:i].mean(0)).mean()
    return out


def bar_beats(bars, duration):
    """Bar starts (s) + file duration -> beat starts: each bar split into BPB equal beats; the last bar ends at duration."""
    edges = np.append(np.asarray(bars, float), float(duration))
    return [float(b) for a, e in zip(edges[:-1], edges[1:]) for b in a + (e - a) * np.arange(BPB) / BPB]


def event_score(score, bar):
    """Max of the per-beat score over bars bar - 1 .. bar + 1 (beat i is in bar i // BPB); None when that window leaves the grid or holds NaN."""
    a, b = BPB * (bar - 1), BPB * (bar + 2)
    if bar < 1 or b > len(score):
        return None
    w = score[a:b]
    return None if np.isnan(w).any() else float(w.max())


def eligible(score):
    """Bars whose +-1 bar window is inside the grid and fully finite."""
    return [j for j in range(len(score) // BPB) if event_score(score, j) is not None]


def auc(pos, neg):
    """P(pos > neg) + 0.5 P(tie)."""
    pos, neg = np.asarray(pos, float), np.asarray(neg, float)
    if not len(pos) or not len(neg):
        return float("nan")
    gt = (pos[:, None] > neg[None]).sum()
    eq = (pos[:, None] == neg[None]).sum()
    return float((gt + 0.5 * eq) / (len(pos) * len(neg)))


def colocation(per_file, n_perm, rng):
    """per_file: [(score (nb,), [fault beat idx])]. -> (observed mean event score, one-sided permutation p, n faults used, n excluded)."""
    obs, pools, counts, excl = [], [], [], 0
    for score, idxs in per_file:
        el = eligible(score)
        vals = [event_score(score, i) for i in idxs]
        excl += sum(v is None for v in vals)
        vals = [v for v in vals if v is not None]
        if not vals:
            continue
        obs += vals
        pools.append(np.array([event_score(score, i) for i in el]))
        counts.append(len(vals))
    if not obs:
        return float("nan"), float("nan"), 0, excl
    o = float(np.mean(obs))
    tot = sum(counts)
    null = np.empty(n_perm)
    for k in range(n_perm):
        null[k] = sum(rng.choice(p, c, replace=False).sum() for p, c in zip(pools, counts)) / tot
    return o, float((1 + (null >= o).sum()) / (1 + n_perm)), len(obs), excl


# ---- loading ---------------------------------------------------------------------------------------------------------------------------

def lane_matrix(d):
    """Adapter JSON -> beat edges (nb + 1,: the beats + the file end), Z (nb, 10) robust-z beat means (valid beats only), raw surprisal L1/L2 beat max."""
    beats = np.append(np.asarray(d["beats"], float), d["duration_s"])
    L = d["lanes"]
    cols = []
    for name, j in LANES:
        v = np.array(L[name]["v"], dtype=float)
        cols.append(beat_means(L[name]["t"], v if j is None else v[:, j], beats))
    X = np.stack(cols, 1)
    valid = np.isfinite(X).all(1)
    X[~valid] = np.nan
    Z = np.stack([robust_z(X[:, k]) for k in range(X.shape[1])], 1)
    s = np.array(L["surprisal"]["v"], dtype=float)
    sm = beat_max(L["surprisal"]["t"], s[:, :2].mean(1), beats)
    sm[~valid] = np.nan
    return beats, Z, sm


def scores_of(d):
    beats, Z, sm = lane_matrix(d)
    return beats, {"deriv": score_deriv(Z), "cp": score_cp(Z), "surp": robust_z(sm)}


def bar_of(bars, t):
    """Index of the bar holding t (-1 before the first downbeat)."""
    return int(np.searchsorted(np.asarray(bars, float), t, side="right") - 1)


def load_faults(m):
    """Slice 2 manifest -> [(adapter JSON path, bars_s, [(t_s, kind)])]; kind is the fault type at its onset (start_s; for freeze the
    first loop seam, first_repeat_s: start_s there is a seamless copy), '<type>@end' at end_s of freeze and dropout."""
    out = []
    for v in m["versions"]:
        ev = []
        for f in v["faults"]:
            onset = f.get("first_repeat_s", f["params"].get("first_repeat_s")) if f["type"] == "freeze" else f["start_s"]
            ev.append((float(onset), f["type"]))
            if f["type"] in ("freeze", "dropout"):
                ev.append((float(f["end_s"]), f["type"] + "@end"))
        out.append((K1 / "faulted" / f"{v['id']}.json", v["bars_s"], ev))
    return out


def load_boundaries(m):
    """-> [(adapter JSON path, bars_s, [t_s])]: section starts of the clean originals (t = 0 dropped)."""
    neg = {Path(n["path"]).stem: n for n in m["negatives"]}
    out = []
    for p in sorted(BOUNDS.glob("*.manifest.json")):
        secs = json.loads(p.read_text())
        n = neg[Path(secs[0]["source"]).stem]
        out.append((K1 / "clean" / f"{n['track_id']}.json", n["bars_s"], [float(s["start"]) for s in secs if float(s["start"]) > 0]))
    return out


# ---- analysis --------------------------------------------------------------------------------------------------------------------------

def analyse(seed, n_perm):
    rng = np.random.default_rng(seed)
    cache = {}

    def get(p):
        if p not in cache:
            cache[p] = scores_of(json.loads(p.read_text()))
        return cache[p]

    m = json.loads(MANIFEST.read_text())
    faults = load_faults(m)
    bounds = load_boundaries(m)
    kinds = sorted({k for _, _, ev in faults for _, k in ev})
    res = {"seed": seed, "n_perm": n_perm, "primary": PRIMARY, "thresholds": {"p": P_MAX, "auc": AUC_MIN},
           "faulted_files": len(faults), "clean_files": len(bounds), "scores": {}}
    for sc in SCORES:
        bvals, bexcl = [], 0
        for p, bars, ts in bounds:
            _, S = get(p)
            for t in ts:
                v = event_score(S[sc], bar_of(bars, t))
                bexcl += v is None
                if v is not None:
                    bvals.append(v)
        r = {"boundaries": len(bvals), "boundaries_excluded": bexcl, "boundary_mean_score": float(np.mean(bvals)), "by_type": {}}
        for kind in [None] + kinds:          # None: every fault at its start_s
            per_file, fvals = [], []
            for p, bars, ev in faults:
                _, S = get(p)
                idx = [bar_of(bars, t) for t, k in ev if (k == kind if kind else "@" not in k)]
                if idx:
                    per_file.append((S[sc], idx))
                    fvals += [v for v in (event_score(S[sc], j) for j in idx) if v is not None]
            o, pv, n, ex = colocation(per_file, n_perm, rng)
            a = auc(fvals, bvals)
            row = {"faults": n, "faults_excluded": ex, "mean_fault_score": o, "colocation_p": pv, "auc_vs_boundaries": a,
                   "pass": bool(pv < P_MAX and a >= AUC_MIN)}
            if kind is None:
                r.update(row)
            else:
                r["by_type"][kind] = row
        res["scores"][sc] = r
    res["verdict"] = "PASS" if res["scores"][PRIMARY]["pass"] else "FAIL"
    return res, faults, bounds, get


def plots(faults, bounds, get, outdir):
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    outdir.mkdir(parents=True, exist_ok=True)
    picks, seen = [], set()
    for p, bars, ev in faults:                 # two faulted files that between them show as many fault types as possible
        ty = {k for _, k in ev if "@" not in k}
        if len(ty - seen) >= 2 and p.exists():
            seen |= ty
            picks.append((p, ev, "fault"))
        if len(picks) == 2:
            break
    picks.append((bounds[0][0], [(t, "boundary") for t in bounds[0][2]], "clean"))
    for i, (p, evs, kind) in enumerate(picks):
        d = json.loads(p.read_text())
        beats, S = get(p)
        L = d["lanes"]
        fig, ax = plt.subplots(4, 1, figsize=(12, 8), sharex=True)
        t30 = np.array(L["surprisal"]["t"])
        s = np.array(L["surprisal"]["v"], float)
        for j in range(4):
            ax[0].plot(t30, s[:, j], lw=0.6, label=f"L{j + 1}")
        ax[0].set_ylabel("surprisal (nats)")
        ax[0].legend(fontsize=7, ncol=4, loc="lower right")
        ax[1].plot(t30, np.array(L["arousal"]["v"], float), lw=0.8, label="arousal")
        ax[1].plot(t30, np.array(L["selfsimilarity"]["v"], float), lw=0.8, label="selfsimilarity")
        ax[1].legend(fontsize=7, loc="lower right")
        c = np.array(L["coherence"]["v"], float)
        for j in range(4):
            ax[2].plot(L["coherence"]["t"], c[:, j], lw=0.6, label=f"L{j + 1}")
        ax[2].set_ylabel("coherence")
        for sc in SCORES:
            ax[3].plot(beats[:-1], S[sc], lw=0.7, label=sc)
        ax[3].set_ylabel("score / beat")
        ax[3].legend(fontsize=7, loc="upper right")
        for t, lab in evs:
            col = "green" if kind == "clean" else ("orange" if "@" in lab else "red")
            for a in ax:
                a.axvline(t, color=col, lw=1.6, ls="--", alpha=0.9)
            ax[0].text(t, ax[0].get_ylim()[1], lab, fontsize=7, rotation=90, va="top")
        ax[-1].set_xlabel("time (s)")
        what = "red: fault start, orange: freeze/dropout end" if kind == "fault" else "green: real section boundaries"
        fig.suptitle(f"{p.stem} ({what})", fontsize=9)
        fig.tight_layout()
        fig.savefig(outdir / f"k1_{i}_{kind}.png", dpi=80)
        plt.close(fig)


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--seed", type=int, default=0)
    ap.add_argument("--n-perm", type=int, default=10000)
    ap.add_argument("--no-plots", action="store_true")
    a = ap.parse_args(argv)
    print(f"seed={a.seed}", flush=True)
    res, faults, bounds, get = analyse(a.seed, a.n_perm)
    (K1 / "summary.json").write_text(json.dumps(res, indent=1))
    print(json.dumps(res, indent=1))
    if not a.no_plots:
        plots(faults, bounds, get, HERE / "plots")


if __name__ == "__main__":
    main()
