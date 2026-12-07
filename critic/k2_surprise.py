"""K2: a beat-level surprise sensor (phase 0 slice 4).

A small GRU reads the last CONTEXT beats of beat-synchronous features and predicts
the next beat as a diagonal Gaussian. Information content (IC) of a beat = the
Gaussian negative log-likelihood of its features, in nats. Trained only on clean
originals of the train tracks; evaluated on every version of held-out tracks,
5-fold by source track.

    python critic/k2_surprise.py train --seed 0
    python critic/k2_surprise.py eval --seed 0              # --grid tracked (default) or bars

Eval beat-syncs on madmom beats tracked on each file itself (k0/beats/), so the
features cannot know where a fault is; --grid bars uses the manifest bar grid
(the true output grid) as a leak check. bars_s only places the scoring windows.

Features, models and IC curves are cached under --out
(default /secondary/deaf-composition-data/critic/k2/).
"""
import argparse
import json
import logging
import os
import sys
import time
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

import numpy as np
import soundfile as sf

DATA_ROOT = Path("/secondary/deaf-composition-data/critic")
BEATS_PER_BAR = 4          # every track in the corpus is 4/4 (checked in load_items)
N_MELS = 40
WIN_S = 0.04              # STFT window (s)
HOP_S = 0.005             # STFT hop (s): fine, so beat/frame alignment jitter stays small
FMIN, FMAX = 30.0, 16000.0
CONTEXT = 32               # beats of context the GRU sees; also the warm-up length
MIN_CTX_LOSS = 8           # training loss only on positions with >= 8 beats of context
HIDDEN = 64
EPOCHS = 40                # fixed training budget per fold
BATCH = 256
LR = 2e-3
N_FOLDS = 5
N_PERM = 10000
LOGVAR_MIN = -4.6          # sigma >= 0.1 in standardised units: no overconfident spikes from feature jitter
THREADS = 4                # fixed so CPU float reductions are reproducible

log = logging.getLogger("k2")


# ---------------------------------------------------------------- features

def mel_filterbank(sr, n_fft, n_mels=N_MELS, fmin=FMIN, fmax=FMAX):
    """Triangular HTK-mel filters, shape (n_mels, n_fft // 2 + 1)."""
    hz2mel = lambda f: 2595.0 * np.log10(1.0 + f / 700.0)  # noqa: E731
    mel2hz = lambda m: 700.0 * (10.0 ** (m / 2595.0) - 1.0)  # noqa: E731
    fmax = min(fmax, sr / 2)
    pts = mel2hz(np.linspace(hz2mel(fmin), hz2mel(fmax), n_mels + 2))
    freqs = np.fft.rfftfreq(n_fft, 1.0 / sr)
    fb = np.zeros((n_mels, len(freqs)))
    for i in range(n_mels):
        lo, c, hi = pts[i], pts[i + 1], pts[i + 2]
        fb[i] = np.clip(np.minimum((freqs - lo) / (c - lo), (hi - freqs) / (hi - c)), 0, None)
    return fb


def beat_grid(bars_s, duration_s, bpb=BEATS_PER_BAR):
    """Beat times: each bar of bars_s (last bar ends at duration_s) split into bpb equal beats."""
    edges = np.append(np.asarray(bars_s, float), duration_s)
    edges = edges[edges <= duration_s]
    beats = [a + (b - a) * k / bpb for a, b in zip(edges[:-1], edges[1:]) for k in range(bpb)]
    return np.asarray(beats)


def beat_features(x, sr, beats, duration_s=None):
    """Per beat: 40 log-mel band means, log RMS, mean positive log-mel flux -> (n_beats, 42).

    Beat k spans beats[k]..beats[k+1] (the last beat ends at duration_s)."""
    if x.ndim == 2:
        x = x.mean(axis=1)
    x = x.astype(np.float64)
    if duration_s is None:
        duration_s = len(x) / sr
    n_fft, hop = int(round(WIN_S * sr)), int(round(HOP_S * sr))
    nfr = 1 + max(0, (len(x) - n_fft) // hop)
    frames = np.lib.stride_tricks.sliding_window_view(x, n_fft)[::hop][:nfr]
    spec = np.abs(np.fft.rfft(frames * np.hanning(n_fft), axis=1)) ** 2
    logmel = np.log(spec @ mel_filterbank(sr, n_fft).T + 1e-10)
    energy = np.mean(frames ** 2, axis=1)
    flux = np.concatenate([[0.0], np.maximum(np.diff(logmel, axis=0), 0).mean(axis=1)])
    centers = (np.arange(nfr) * hop + n_fft / 2) / sr
    ends = np.append(beats[1:], duration_s)
    out = np.empty((len(beats), N_MELS + 2))
    for k, (a, b) in enumerate(zip(beats, ends)):
        i0, i1 = np.searchsorted(centers, [a, b])
        if i1 <= i0:  # beat shorter than a hop: take the nearest frame
            i0 = min(int(np.searchsorted(centers, (a + b) / 2)), nfr - 1)
            i1 = i0 + 1
        out[k, :N_MELS] = np.log(np.exp(logmel[i0:i1]).mean(axis=0))
        out[k, N_MELS] = 0.5 * np.log(energy[i0:i1].mean() + 1e-10)
        out[k, N_MELS + 1] = flux[i0:i1].mean()
    return out.astype(np.float32)


def tracked_beats(path):
    bt = json.loads(path.read_text())
    if not bt.get("ok"):
        raise SystemExit(f"{path}: beat tracking failed")
    return [b[0] for b in bt["beats"]]


def load_items(data_root, grid="bars"):
    """One item per audio file: clean originals and faulted versions, with their bar grids.

    grid="tracked" also attaches each file's own madmom beats: beats/<track>.json for a
    clean original, k0/beats/<track>-v<k>.json (tracked on the faulted file itself) for
    a version. bars_s is still used for scoring windows."""
    m = json.loads((data_root / "manifest.json").read_text())
    items = []
    for n in m["negatives"]:
        bpath = data_root / "beats" / f"{n['track_id']}.json"
        bt = json.loads(bpath.read_text())
        bpb = max(b[1] for b in bt["beats"])
        if bpb != BEATS_PER_BAR:
            raise SystemExit(f"{n['track_id']}: {bpb} beats per bar, K2 assumes {BEATS_PER_BAR}")
        items.append({"id": n["track_id"] + "__clean", "track_id": n["track_id"], "clean": True,
                      "path": n["path"], "bars_s": n["bars_s"], "faults": []})
        if grid == "tracked":
            items[-1]["tracked"] = tracked_beats(bpath)
    for v in m["versions"]:
        items.append({"id": v["id"], "track_id": v["track_id"], "clean": False, "path": v["path"],
                      "bars_s": v["bars_s"], "faults": v["faults"]})
        if grid == "tracked":
            items[-1]["tracked"] = tracked_beats(
                data_root / "k0" / "beats" / f"{v['track_id']}-v{v['version']}.json")
    return items


def _feature_job(args):
    item, cache, grid = args
    if cache.exists():
        return
    x, sr = sf.read(item["path"], dtype="float32", always_2d=True)
    dur = len(x) / sr
    if grid == "tracked":
        beats = np.asarray([b for b in item["tracked"] if b < dur])
    else:
        beats = beat_grid(item["bars_s"], dur)
    feats = beat_features(x, sr, beats, dur)
    tmp = cache.with_suffix(".tmp.npz")
    np.savez(tmp, feats=feats, beats=beats, duration_s=dur)
    os.replace(tmp, cache)


def compute_features(items, out, jobs, grid="bars"):
    fdir = out / ("features" if grid == "bars" else "features_tracked")
    fdir.mkdir(parents=True, exist_ok=True)
    todo = [(it, fdir / f"{it['id']}.npz", grid) for it in items]
    with ProcessPoolExecutor(jobs) as ex:
        list(ex.map(_feature_job, todo))
    for it, path, _ in todo:
        z = np.load(path)
        it["feats"], it["beats"], it["duration_s"] = z["feats"], z["beats"], float(z["duration_s"])


# ---------------------------------------------------------------- model

def torch_setup(seed):
    import torch
    torch.manual_seed(seed)
    torch.set_num_threads(THREADS)
    torch.use_deterministic_algorithms(True)
    return torch


def make_model(torch, dim):
    class Net(torch.nn.Module):
        def __init__(self):
            super().__init__()
            self.gru = torch.nn.GRU(dim, HIDDEN, batch_first=True)
            self.head = torch.nn.Linear(HIDDEN, 2 * dim)

        def forward(self, x):  # x: (B, T, D) -> mean, logvar of x[:, t+1] for each t
            h, _ = self.gru(x)
            mu, logvar = self.head(h).chunk(2, dim=-1)
            return mu, logvar.clamp(LOGVAR_MIN, 8.0)
    return Net()


def nll(torch, mu, logvar, target):
    """Diagonal-Gaussian negative log-likelihood summed over feature dims (nats)."""
    return 0.5 * (logvar + (target - mu) ** 2 / logvar.exp() + np.log(2 * np.pi)).sum(-1)


def train_model(seqs, seed, epochs=EPOCHS, context=CONTEXT):
    """Train on (n_beats, D) float32 arrays, already normalised. Returns the model."""
    torch = torch_setup(seed)
    win = np.stack([s[i:i + context + 1] for s in seqs for i in range(len(s) - context)])
    win = torch.from_numpy(win)
    model = make_model(torch, win.shape[-1])
    opt = torch.optim.Adam(model.parameters(), lr=LR)
    gen = torch.Generator().manual_seed(seed)
    for ep in range(epochs):
        perm = torch.randperm(len(win), generator=gen)
        tot = 0.0
        for b in range(0, len(win), BATCH):
            x = win[perm[b:b + BATCH]]
            mu, lv = model(x[:, :-1])
            loss = nll(torch, mu, lv, x[:, 1:])[:, MIN_CTX_LOSS - 1:].mean()
            opt.zero_grad()
            loss.backward()
            opt.step()
            tot += loss.item() * len(x)
        log.info("  epoch %d/%d loss %.4f", ep + 1, epochs, tot / len(win))
    return model


def information_content(model, feats, context=CONTEXT):
    """IC per beat (nats); NaN for the first `context` beats (warm-up)."""
    import torch
    ic = np.full(len(feats), np.nan)
    if len(feats) <= context:
        return ic
    win = np.lib.stride_tricks.sliding_window_view(feats, (context + 1, feats.shape[1]))[:, 0]
    x = torch.from_numpy(np.ascontiguousarray(win))
    with torch.no_grad():
        mu, lv = model(x[:, :-1])
        ic[context:] = nll(torch, mu[:, -1], lv[:, -1], x[:, -1]).numpy()
    return ic


# ---------------------------------------------------------------- splits

def folds(track_ids, seed, k=N_FOLDS):
    rng = np.random.default_rng(seed)
    order = sorted(set(track_ids))
    order = [order[i] for i in rng.permutation(len(order))]
    return [sorted(order[f::k]) for f in range(k)]


# ---------------------------------------------------------------- metrics

def auc_lower(pos, neg):
    """P(pos < neg) + 0.5 P(tie): AUC for 'positives score lower'."""
    pos, neg = np.asarray(pos)[:, None], np.asarray(neg)[None, :]
    return float(((pos < neg).sum() + 0.5 * (pos == neg).sum()) / (pos.size * neg.size))


HALF_WIN = BEATS_PER_BAR  # spike window: the beat containing t0 +- 1 bar of beats (9 beats)


def beat_index(beats, t):
    """Index of the beat containing time t."""
    return int(np.searchsorted(beats, t, side="right")) - 1


def valid_centres(n_beats):
    """Beat indices whose spike window lies past the warm-up and inside the file."""
    return np.arange(CONTEXT + HALF_WIN, n_beats - HALF_WIN)


def spike_score(z, i):
    """Max normalised IC over beats i - HALF_WIN .. i + HALF_WIN (same width everywhere)."""
    return float(np.max(z[i - HALF_WIN:i + HALF_WIN + 1]))


def spike_test(entries, seed, n_perm=N_PERM):
    """entries: (z, i0) per fault, i0 = the beat containing the scoring point.
    Statistic = mean spike score.

    Null: each fault's i0 replaced by a beat drawn uniformly from the valid centres
    of the same file; p one-sided, add-one. Observed and null windows have the same
    beat count."""
    if not entries:
        return {"n": 0}
    rng = np.random.default_rng(seed)
    obs, null = [], np.zeros(n_perm)
    for z, i0 in entries:
        obs.append(spike_score(z, i0))
        cand = np.array([spike_score(z, i) for i in valid_centres(len(z))])
        null += cand[rng.integers(0, len(cand), n_perm)]
    k = len(entries)
    t_obs = float(np.mean(obs))
    null /= k
    p = float((1 + np.sum(null >= t_obs)) / (n_perm + 1))
    return {"n": k, "stat": round(t_obs, 6), "null_mean": round(float(null.mean()), 6),
            "null_p95": round(float(np.quantile(null, 0.95)), 6), "p": round(p, 6),
            "median_spike": round(float(np.median(obs)), 6)}


def window_beats(beats, a, b):
    return np.flatnonzero((beats >= a) & (beats < b))


def flatness_auc(fault_windows, clean_by_track):
    """fault_windows: (track_id, z_window). Clean windows of the same beat count are tiled
    without overlap over the clean original of the same track (past warm-up)."""
    pos, neg = [], []
    for tid, zw in fault_windows:
        L = len(zw)
        zc = clean_by_track[tid][CONTEXT:]
        clean = [np.var(zc[i:i + L]) for i in range(0, len(zc) - L + 1, L)]
        if not clean:
            continue
        pos.append(np.var(zw))
        neg.extend(clean)
    if not pos:
        return {"n_fault": 0}
    return {"n_fault": len(pos), "n_clean": len(neg), "auc": round(auc_lower(pos, neg), 6),
            "median_var_fault": round(float(np.median(pos)), 6),
            "median_var_clean": round(float(np.median(neg)), 6)}


def evaluate(items, ics, seed):
    """Metrics over the given items (with IC curves in ics[id])."""
    norm = {}
    for it in items:
        if it["clean"]:
            ic = ics[it["id"]]
            med = np.nanmedian(ic)
            mad = 1.4826 * np.nanmedian(np.abs(ic - med))
            norm[it["track_id"]] = (med, mad)
    z = {it["id"]: (ics[it["id"]] - norm[it["track_id"]][0]) / norm[it["track_id"]][1] for it in items}
    clean_by_track = {it["track_id"]: z[it["id"]] for it in items if it["clean"]}

    excluded, no_cand = {}, {}
    spikes ={"splice": [], "jump": [], "dropout_on": [], "dropout_off": []}
    flat = {"freeze": [], "dropout": []}
    for it in items:
        beats, zz = it["beats"], z[it["id"]]
        warm_end = beats[CONTEXT] if len(beats) > CONTEXT else np.inf
        for f in it["faults"]:
            ty = f["type"]
            if ty in ("splice", "jump"):
                pts = [(ty, f["start_s"])]
            elif ty == "dropout":
                pts = [("dropout_on", f["start_s"]), ("dropout_off", f["end_s"])]
            else:
                pts = []
            centres = valid_centres(len(beats))
            for key, t0 in pts:
                if len(centres) == 0:  # file too short for any window: no null to draw from
                    no_cand[key] = no_cand.get(key, 0) + 1
                    continue
                i0 = beat_index(beats, t0)
                if not centres[0] <= i0 <= centres[-1]:
                    excluded[key] = excluded.get(key, 0) + 1
                    continue
                spikes[key].append((zz, i0))
            if ty in ("freeze", "dropout"):
                a = f["params"]["first_repeat_s"] if ty == "freeze" else f["start_s"]
                idx = window_beats(beats, a, f["end_s"])
                if a < warm_end or len(idx) < 2:
                    excluded[ty] = excluded.get(ty, 0) + 1
                    continue
                flat[ty].append((it["track_id"], zz[idx]))
    out = {"excluded_warmup": excluded, "excluded_no_candidates": no_cand}
    for key, ent in spikes.items():
        out[f"spike_{key}"] = spike_test(ent, seed)
    for key, ent in flat.items():
        out[f"flat_{key}"] = flatness_auc(ent, clean_by_track)
    out["verdict"] = {
        "freeze_auc_ge_0.8": bool(out["flat_freeze"].get("auc", 0) >= 0.8),
        "splice_p_lt_0.05": bool(out["spike_splice"].get("p", 1) < 0.05),
        "jump_p_lt_0.05": bool(out["spike_jump"].get("p", 1) < 0.05),
    }
    return out


# ---------------------------------------------------------------- commands

def setup(args):
    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(message)s",
                        handlers=[logging.StreamHandler(sys.stderr),
                                  logging.FileHandler(out / f"{args.cmd}_seed{args.seed}.log")])
    grid = args.grid if args.cmd == "eval" else "bars"
    log.info("k2 %s seed=%d grid=%s context=%d epochs=%d hidden=%d threads=%d",
             args.cmd, args.seed, grid, CONTEXT, EPOCHS, HIDDEN, THREADS)
    items = load_items(Path(args.data_root), grid)
    compute_features(items, out, args.jobs, grid)
    return out, items


def normaliser(items, train_tracks):
    x = np.concatenate([it["feats"] for it in items if it["clean"] and it["track_id"] in train_tracks])
    return x.mean(0), x.std(0) + 1e-6


def cmd_train(args):
    import torch
    out, items = setup(args)
    fl = folds([it["track_id"] for it in items], args.seed)
    log.info("training budget: %d epochs per fold, %d folds (no wall-clock cap; time logged)",
             EPOCHS, len(fl))
    t_all = time.time()
    for f, test in enumerate(fl):
        train = {it["track_id"] for it in items} - set(test)
        mean, std = normaliser(items, train)
        seqs = [(it["feats"] - mean) / std for it in items if it["clean"] and it["track_id"] in train]
        t0 = time.time()
        log.info("fold %d: %d train tracks, test %s", f, len(train), test)
        model = train_model(seqs, args.seed + f)
        torch.save({"state": model.state_dict(), "mean": mean, "std": std, "test": test,
                    "seed": args.seed}, out / f"model_seed{args.seed}_fold{f}.pt")
        log.info("fold %d trained in %.1f s", f, time.time() - t0)
    log.info("all folds trained in %.1f s", time.time() - t_all)


def cmd_eval(args):
    out, items = setup(args)
    torch = torch_setup(args.seed)
    fl = folds([it["track_id"] for it in items], args.seed)
    ics, per_fold = {}, {}
    for f, test in enumerate(fl):
        ck = torch.load(out / f"model_seed{args.seed}_fold{f}.pt", weights_only=False)
        if ck["test"] != test:
            raise SystemExit(f"fold {f}: model was trained for a different split")
        model = make_model(torch, N_MELS + 2)
        model.load_state_dict(ck["state"])
        model.eval()
        fitems = [it for it in items if it["track_id"] in test]
        for it in fitems:
            ics[it["id"]] = information_content(model, (it["feats"] - ck["mean"]) / ck["std"])
        per_fold[f"fold{f}"] = {"test_tracks": test, **evaluate(fitems, ics, args.seed)}
    metrics = {"seed": args.seed, "grid": args.grid, "context_beats": CONTEXT, "epochs": EPOCHS, "n_perm": N_PERM,
               "pooled": evaluate(items, ics, args.seed), "folds": per_fold}
    np.savez(out / f"ic_seed{args.seed}_{args.grid}.npz", **ics)
    text = json.dumps(metrics, indent=1, sort_keys=True)
    (out / f"metrics_seed{args.seed}_{args.grid}.json").write_text(text + "\n")
    print(text)
    if args.plots:
        plots(items, ics, Path(args.plots))


def plots(items, ics, pdir):
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    pdir.mkdir(parents=True, exist_ok=True)
    colors = {"splice": "red", "jump": "purple", "freeze": "tab:blue", "dropout": "tab:orange"}

    def draw(ax, it):
        ax.plot(it["beats"], ics[it["id"]], lw=0.7, color="k")
        for f in it["faults"]:
            c = colors[f["type"]]
            if f["type"] in ("splice", "jump"):
                ax.axvline(f["start_s"], color=c, lw=1.5, label=f["type"])
            else:
                a = f["params"]["first_repeat_s"] if f["type"] == "freeze" else f["start_s"]
                ax.axvspan(a, f["end_s"], color=c, alpha=0.25, label=f["type"])
        h, lab = ax.get_legend_handles_labels()
        ax.legend(dict(zip(lab, h)).values(), dict(zip(lab, h)).keys(), loc="upper right", fontsize=7)
        ax.set_title(it["id"], fontsize=8)
        ax.set_ylabel("IC (nats)")

    def pick(types, n):
        sel = [it for it in items if not it["clean"] and types <= {f["type"] for f in it["faults"]}]
        return sel[:n]

    for name, types in (("k2_ic_freeze_splice.png", {"freeze", "splice"}),
                        ("k2_ic_jump_dropout.png", {"jump", "dropout"})):
        sel = pick(types, 3)
        fig, axes = plt.subplots(len(sel), 1, figsize=(12, 2.6 * len(sel)), squeeze=False)
        for ax, it in zip(axes[:, 0], sel):
            draw(ax, it)
        axes[-1, 0].set_xlabel("time (s)")
        fig.tight_layout()
        fig.savefig(pdir / name, dpi=110)
        plt.close(fig)


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("cmd", choices=["train", "eval"])
    p.add_argument("--seed", type=int, required=True)
    p.add_argument("--data-root", default=str(DATA_ROOT))
    p.add_argument("--out", default=str(DATA_ROOT / "k2"))
    p.add_argument("--jobs", type=int, default=4)
    p.add_argument("--plots", default=None, help="directory for PNG plots (eval only)")
    p.add_argument("--grid", choices=["tracked", "bars"], default="tracked",
                   help="eval only: beat grid for features. tracked = madmom run on each file itself"
                   " (k0/beats/); bars = the manifest bar grid split into 4 (knows where faults are)."
                   " Training always uses bars_s of the clean originals.")
    args = p.parse_args(argv)
    {"train": cmd_train, "eval": cmd_eval}[args.cmd](args)


if __name__ == "__main__":
    main()
