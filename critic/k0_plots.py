"""Plots for critic/K0_REPORT.md from a finished `k0_detect.py` run.

Reads <data-root>/k0/summary.json and flags.json, re-analyses three files
(cached features, so it is quick) and writes critic/plots/k0_*.png:
a faulted version with novelty and ramp curves and fault markers, a version
with a freeze and a dropout, and a clean track with its real section
boundaries marked.
"""
import argparse
import json
import logging
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402
import numpy as np  # noqa: E402

import k0_detect as k0  # noqa: E402

log = logging.getLogger("k0_plots")
HERE = Path(__file__).resolve().parent
COLORS = {"splice": "tab:red", "jump": "tab:purple", "freeze": "tab:blue", "dropout": "tab:green"}
FLAG_COLORS = {"cut": "black", "glitch": "tab:orange", "freeze": "tab:blue", "dropout": "tab:green"}


def analyse(path, beats_dir, data_root):
    return k0.analyse_file((path, beats_dir, data_root / "k0" / "frames"))


def mark_faults(axes, faults):
    for f in faults:
        on, off = k0.scoring_points(f)
        for ax in axes:
            ax.axvline(on, color=COLORS[f["type"]], lw=1.5)
            if off is not None:
                ax.axvline(off, color=COLORS[f["type"]], lw=1.5, ls=":")
    for t, c in COLORS.items():
        axes[0].plot([], [], color=c, label=f"{t} (onset solid, offset dotted)")


def mark_flags(ax, flags, y):
    for f in flags:
        ax.plot(f["t"], y, marker="v" if f["onset"] else "^", color=FLAG_COLORS[f["type"]], ms=7, ls="")
    for t, c in FLAG_COLORS.items():
        ax.plot([], [], marker="v", color=c, ls="", label=f"flag: {t}")


def novelty_panels(an, params, title):
    fig, (a1, a2) = plt.subplots(2, 1, figsize=(13, 6), sharex=True)
    tb = an["tb"]
    for k in k0.KERNELS:
        a1.plot(tb, an["nov"][k], lw=0.6, alpha=0.6, label=f"Foote novelty, {k} beats")
    a1.plot(tb, np.mean([an["nov"][k] for k in k0.KERNELS], axis=0), color="k", lw=1.2, label="combined")
    a1.axhline(params["nov"], color="grey", ls="--", lw=0.8, label="novelty threshold")
    a1.set_ylabel("novelty")
    bar_t = tb[np.searchsorted(an["bar_of"], np.arange(len(an["ramp"])))]
    a2.step(bar_t, an["ramp"], where="post", color="tab:brown", label="ramp before bar line")
    if params["ramp"] is not None:
        a2.axhline(params["ramp"], color="grey", ls="--", lw=0.8, label="ramp threshold (below = unprepared)")
    a2.set_ylabel("ramp (spread units)")
    a2.set_xlabel("time (s)")
    a1.set_title(title)
    return fig, (a1, a2)


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--seed", type=int, default=0, help="logged only; the split comes from summary.json")
    ap.add_argument("--data-root", type=Path, default=k0.DATA_ROOT)
    ap.add_argument("--out", type=Path, default=HERE / "plots")
    args = ap.parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(message)s")
    log.info("seed=%d data_root=%s", args.seed, args.data_root)
    root = args.data_root
    summary = json.loads((root / "k0" / "summary.json").read_text())
    flags = json.loads((root / "k0" / "flags.json").read_text())
    manifest = json.loads((root / "manifest.json").read_text())
    params = summary["params"]
    test = set(summary["split"]["test"])
    args.out.mkdir(parents=True, exist_ok=True)

    def first(pred):
        return next(v for v in manifest["versions"]
                    if v["track_id"] in test and pred({f["type"] for f in v["faults"]}))

    # 1. cuts: a held-out version with a splice or a jump
    v = first(lambda ts: {"splice", "jump"} <= ts) if any(
        {"splice", "jump"} <= {f["type"] for f in x["faults"]} for x in manifest["versions"]
        if x["track_id"] in test) else first(lambda ts: ts & {"splice", "jump"})
    an = analyse(v["path"], root / "k0" / "beats", root)
    fig, axes = novelty_panels(an, params, f"{v['id']} (held out): novelty and ramp, faults and flags")
    mark_faults(axes, v["faults"])
    mark_flags(axes[0], flags[v["id"]], axes[0].get_ylim()[1] * 0.95)
    axes[0].legend(fontsize=7, ncol=3, loc="upper left")
    axes[1].legend(fontsize=7, loc="upper left")
    fig.tight_layout()
    fig.savefig(args.out / "k0_cuts.png", dpi=110)

    # 2. freeze and dropout
    v = first(lambda ts: {"freeze", "dropout"} <= ts)
    an = analyse(v["path"], root / "k0" / "beats", root)
    tb, M, n = an["tb"], an["B"]["logmel"], len(an["tb"])
    dmin = np.full(n, np.inf)
    for L in k0.FREEZE_LAGS:
        d = np.full(n, np.inf)
        d[:n - L] = np.abs(M[L:] - M[:-L]).mean(axis=1)
        dmin = np.minimum(dmin, d)
    fig, (a1, a2) = plt.subplots(2, 1, figsize=(13, 6), sharex=True)
    a1.semilogy(tb, dmin, color="tab:blue", lw=0.8,
                label="loop distance: min over lags of mean |log-mel diff| (dB)")
    a1.axhline(params["fz_dist"], color="grey", ls="--", lw=0.8, label="freeze threshold")
    a1.set_ylabel("dB")
    for key, c in (("rms_db", "k"), ("low_db", "tab:green")):
        a2.plot(tb, k0._step_db(an["B"][key], an["bpb"]), color=c, lw=0.8, label=f"1-bar level step, {key}")
    a2.axhline(-params["drop_db"], color="grey", ls="--", lw=0.8, label="broadband drop threshold")
    a2.axhline(-params["drop_low_db"], color="tab:green", ls="--", lw=0.8, label="low-band drop threshold")
    a2.set_ylabel("dB")
    a2.set_xlabel("time (s)")
    mark_faults([a1, a2], v["faults"])
    mark_flags(a1, flags[v["id"]], np.nanmax(dmin[np.isfinite(dmin)]))
    a1.set_title(f"{v['id']} (held out): freeze and dropout features")
    a1.legend(fontsize=7, ncol=3, loc="lower left")
    a2.legend(fontsize=7, ncol=2, loc="lower left")
    fig.tight_layout()
    fig.savefig(args.out / "k0_freeze_dropout.png", dpi=110)

    # 3. a clean held-out track with its real section boundaries
    def boundaries(neg):  # references/_boundaries/ next to the source's references/_raw/
        p = Path(neg["path"]).parents[1] / "_boundaries" / f"{Path(neg['path']).stem}.manifest.json"
        return json.loads(p.read_text())

    neg = max((x for x in manifest["negatives"] if x["track_id"] in test), key=lambda x: len(boundaries(x)))
    an = analyse(neg["path"], root / "beats", root)
    fig, axes = novelty_panels(an, params, f"{neg['track_id']} (clean, held out): real section boundaries "
                                           "(dashed) and false alarms")
    for b in boundaries(neg):
        for ax in axes:
            ax.axvline(b["start"], color="tab:gray", ls="--", lw=1)
        axes[0].text(b["start"], axes[0].get_ylim()[1] * 0.85, b["section_type"], fontsize=7, rotation=90)
    mark_flags(axes[0], flags[neg["track_id"]], axes[0].get_ylim()[1] * 0.95)
    axes[0].legend(fontsize=7, ncol=3, loc="upper right")
    axes[1].legend(fontsize=7, loc="upper right")
    fig.tight_layout()
    fig.savefig(args.out / "k0_clean_boundaries.png", dpi=110)
    log.info("wrote %s", ", ".join(str(p) for p in sorted(args.out.glob("k0_*.png"))))


if __name__ == "__main__":
    main()
