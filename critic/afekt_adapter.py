"""Run the afekt brain (B7 epoch 6, via afekt's scripts/brain/braindump.py) on an arbitrary WAV and write its readout lanes as JSON.

Must run under the brain env: /secondary/hyst-env/brain/bin/python critic/afekt_adapter.py --wav X --out Y --seed 0

The afekt repo is used read-only: its modules are imported (bytecode writing off), its checkpoint and corpus feature stats are read.
The input pipeline is braindump's: fast_features -> standardise with the corpus feature_stats -> + beat-grid phase -> run_song -> export_arrays.
Beats come from --beats (JSON {"beats": [...]} or a bare list, seconds; run() also takes a list) or, if not given, from synteza's analyze_mix, the tracker the
training corpus grids were made with.

Output JSON: every lane as {"hz", "t": [s], "v": [[per layer] or value]}; NaN (warm-up) is null. Timebases (braindump docstring):
  30 Hz grid   sample k is song frame (10 k) // 3; t = k / 30 s       surprisal, arousal, gain, exponent, selfsimilarity, input_rms
  10 Hz        coherence window m covers frames [10 m, 10 m + 100); t = (m + 10) / 10 s (window end)
  100 Hz       layer_mean_re frame t; t = frame / 100 s
input_rms is the raw RMS input feature (column 41) on the 30 Hz grid, exported only so time alignment can be checked against the audio.
"""
import argparse
import hashlib
import json
import math
import sys
import time
from pathlib import Path

sys.dont_write_bytecode = True
AFEKT = Path("/secondary/Programming/Github/afekt/scripts")
sys.path.insert(0, str(AFEKT / "brain"))
sys.path.insert(0, str(AFEKT))

import numpy as np  # noqa: E402
import torch  # noqa: E402

import b2  # noqa: E402
import braindump  # noqa: E402
import core  # noqa: E402
import train_b7  # noqa: E402
from fast_features import SR, fast_features, load_mono  # noqa: E402

RMS_COL = 41
LANES_30 = ("surprisal", "arousal", "gain", "exponent", "selfsimilarity")


def track_beats(y):
    """Beats (s) from synteza analyze_mix, as afekt's prep_corpus made the training grids."""
    import synteza_path
    synteza_path.add_scripts()
    from analyze.structure import analyze_mix
    from analyze.wav import DecodedWav
    d = analyze_mix(DecodedWav(SR, [y], len(y) / SR))
    return [float(b) for b in d["beats"]], float(d["tempo"])


def read_beats(path):
    d = json.loads(Path(path).read_text())
    b = d["beats"] if isinstance(d, dict) else d
    return [float(x) for x in b], (float(d["tempo"]) if isinstance(d, dict) and d.get("tempo") is not None else None)


def _list(a):
    """float array -> nested lists, NaN -> None, 5 significant digits."""
    a = np.asarray(a, np.float64)
    out = np.where(np.isfinite(a), a, np.nan).tolist()

    def fix(x):
        if isinstance(x, list):
            return [fix(v) for v in x]
        return None if math.isnan(x) else float(f"{x:.5g}")
    return fix(out)


def lanes(arr, feats):
    """braindump export arrays + raw features (T, 44) -> lane dict with explicit timestamps."""
    T = len(feats)
    frames = braindump.sample_frames(T)
    n = len(frames)
    t30 = np.arange(n) / braindump.HZ
    out = {k: {"hz": braindump.HZ, "t": _list(t30), "v": _list(arr[k])} for k in LANES_30}
    out["input_rms"] = {"hz": braindump.HZ, "t": _list(t30), "v": _list(feats[frames, RMS_COL])}
    nw = len(arr["coherence"])
    out["coherence"] = {"hz": 10, "t": _list((np.arange(nw) + 10) / 10.0), "v": _list(arr["coherence"])}
    out["layer_mean_re"] = {"hz": 100, "t": _list(np.arange(T) / 100.0), "v": _list(arr["layer_mean_re"])}
    return out


def run(wav, beats=None, seed=0, threads=6):
    torch.manual_seed(seed)
    np.random.seed(seed)
    torch.set_num_threads(threads)
    t0 = time.time()
    y = load_mono(wav)
    if beats is None:
        beats, tempo = track_beats(y)
        src = "synteza analyze_mix"
    elif isinstance(beats, (list, tuple)):
        beats, tempo, src = [float(b) for b in beats], None, "list"
    else:
        beats, tempo = read_beats(beats)
        src = "file"
    feats = fast_features(y)
    mean, std = braindump.stats()
    x = b2.build_inputs(feats, beats, mean, std)
    model, meta_model = train_b7.load_model7(braindump.CKPT)
    res = braindump.run_song(model, x)
    arr, meta = braindump.export_arrays(res, x[:, :core.FEAT])
    return {"wav": str(wav), "seed": seed, "duration_s": len(y) / SR, "frames": meta["frames"],
            "checkpoint": str(braindump.CKPT), "checkpoint_epoch": meta_model.get("epoch"),
            "checkpoint_sha256": hashlib.sha256(braindump.CKPT.read_bytes()).hexdigest(),
            "beats_source": src, "tempo": tempo, "beats": beats, "horizons_frames": list(core.HORIZONS),
            "seconds": round(time.time() - t0, 2), "lanes": lanes(arr, feats)}


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--wav", required=True)
    ap.add_argument("--out", required=True, help="output JSON path")
    ap.add_argument("--beats", help="beats JSON; default: track them with analyze_mix")
    ap.add_argument("--seed", type=int, default=0)
    ap.add_argument("--threads", type=int, default=6)
    a = ap.parse_args(argv)
    if not Path(a.wav).is_file():
        ap.error(f"no such WAV: {a.wav}")
    print(f"seed={a.seed} wav={a.wav}", flush=True)
    d = run(a.wav, a.beats, a.seed, a.threads)
    out = Path(a.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(d, separators=(",", ":")))
    print(f"wrote {out} in {d['seconds']} s ({d['duration_s']:.1f} s audio, {len(d['beats'])} beats)", flush=True)


if __name__ == "__main__":
    main()
