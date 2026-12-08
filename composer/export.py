"""Owner checkpoint export for a blind listen: the 5 best attempts by critic score plus 5
random others, shuffled, loudness-matched, as 01.wav..10.wav with key.json.

    python -m composer.export [--seed 0] [--out DIR]
    python -m composer.export --single techno/1 --name early-techno.wav [--out DIR]

Selection. Pool: attempts whose final render passed the hard gate. Badness of an attempt =
the sum of the strengths of its critic dropout and jump events (strength is 0.5 at a
detector's threshold and 1 at twice that, so a clear fault weighs up to two marginal ones;
freeze is information, not a fault, and does not count). The 5 lowest are "best" (ties by
brief, then seed); 5 of the rest are drawn with random.Random(seed); the 10 are shuffled with
the same generator.

Loudness. Integrated loudness per ITU-R BS.1770-4 (K-weighting at 48 kHz, -70 LUFS absolute
gate, -10 LU relative gate). Every exported file gets one gain to a common target: -14 LUFS,
or lower when a file would otherwise peak above -1 dBTP, so the files match and none clips.
The hard gate judged the unnormalised render; this only changes the listening copies.
"""
import argparse
import json
import random
import sys
import wave
from pathlib import Path

import numpy as np

from composer.gate import read_wav, true_peak_dbtp
from composer.run import RUNS, records

LISTEN = Path("/secondary/deaf-composition-data/listen/phase1-first")
TARGET_LUFS = -14.0
PEAK_CEILING_DBTP = -1.0
N_BEST = N_RANDOM = 5
SR = 48000
# BS.1770-4 K-weighting at 48 kHz: the pre-filter shelf, then the RLB high-pass (b, a).
K_FILTERS = (
    ((1.53512485958697, -2.69169618940638, 1.19839281085285), (1.0, -1.69065929318241, 0.73248077421585)),
    ((1.0, -2.0, 1.0), (1.0, -1.99004745483398, 0.99007225036621)),
)


def badness(rec):
    return sum(e["strength"] for e in rec["events"] or [] if e["type"] in ("dropout", "jump"))


def select(recs, seed, n_best=N_BEST, n_random=N_RANDOM):
    """[(pick, record)] with pick "best" or "random", shuffled by random.Random(seed)."""
    pool = sorted((r for r in recs if r["outcome"] != "failed"), key=lambda r: (badness(r), r["brief"], r["seed"]))
    best, rest = pool[:n_best], sorted(pool[n_best:], key=lambda r: (r["brief"], r["seed"]))
    rng = random.Random(seed)
    picks = [("best", r) for r in best] + [("random", r) for r in rng.sample(rest, min(n_random, len(rest)))]
    rng.shuffle(picks)
    return picks


def k_weight(x):
    """x (frames, channels) through the K-weighting filters, applied in the frequency domain.
    One second of zero padding holds the filters' decay, so the circular wrap is negligible."""
    n = len(x) + SR
    z1 = np.exp(-2j * np.pi * np.fft.rfftfreq(n))  # z^-1 on the unit circle
    h = np.ones_like(z1)
    for b, a in K_FILTERS:
        h *= np.polyval(b[::-1], z1) / np.polyval(a[::-1], z1)
    return np.fft.irfft(np.fft.rfft(x, n, axis=0) * h[:, None], n, axis=0)[:len(x)]


def integrated_lufs(x, sr):
    """BS.1770-4 integrated loudness of x (frames, channels; L and R weighted 1)."""
    if sr != SR:
        raise ValueError(f"loudness is measured at {SR} Hz only, not {sr}")
    power = (k_weight(x) ** 2).sum(axis=1)
    block, hop = int(0.4 * sr), int(0.1 * sr)
    if len(power) < block:
        return -np.inf
    cs = np.concatenate([[0.0], np.cumsum(power)])
    starts = np.arange(0, len(power) - block + 1, hop)
    z = (cs[starts + block] - cs[starts]) / block
    with np.errstate(divide="ignore"):
        loud = -0.691 + 10 * np.log10(z)
    z = z[loud > -70]
    if not z.size:
        return -np.inf
    rel = -0.691 + 10 * np.log10(z.mean()) - 10
    with np.errstate(divide="ignore"):
        z = z[-0.691 + 10 * np.log10(z) > rel]
    return float(-0.691 + 10 * np.log10(z.mean()))


def common_target(measures):
    """One target for files measured as [(lufs, true peak dBTP)]: TARGET_LUFS, or lower so
    no file peaks above PEAK_CEILING_DBTP after its gain."""
    return min([TARGET_LUFS] + [lufs + PEAK_CEILING_DBTP - tp for lufs, tp in measures])


def write_wav24(path, x, sr):
    v = np.round(np.clip(x, -1.0, 1.0 - 2 ** -23) * 2 ** 23).astype("<i4")
    with wave.open(str(path), "wb") as w:
        w.setnchannels(x.shape[1])
        w.setsampwidth(3)
        w.setframerate(sr)
        w.writeframes(v.view(np.uint8).reshape(-1, 4)[:, :3].tobytes())


def export(picks, out, names):
    """Write each pick's mix to out/<name> at one common loudness; returns
    (target LUFS, [measured LUFS of each written file])."""
    out.mkdir(parents=True, exist_ok=True)
    measures = []
    for _, rec in picks:
        x, sr = read_wav(rec["mix"])
        measures.append((integrated_lufs(x, sr), true_peak_dbtp(x)))
    target = common_target(measures)
    measured = []
    for (_, rec), (lufs, _), name in zip(picks, measures, names, strict=True):
        x, sr = read_wav(rec["mix"])
        write_wav24(out / name, x * 10 ** ((target - lufs) / 20), sr)
        measured.append(integrated_lufs(*read_wav(out / name)))
    return target, measured


def main(argv=None):
    ap = argparse.ArgumentParser(prog="python -m composer.export")
    ap.add_argument("--seed", type=int, default=0)
    ap.add_argument("--out", type=Path, default=LISTEN)
    ap.add_argument("--single", help="<brief>/<seed>: export just that attempt")
    ap.add_argument("--name", help="file name for --single")
    a = ap.parse_args(argv)

    if a.single:
        if not a.name:
            ap.error("--single needs --name")
        rec = json.loads((RUNS / a.single / "record.json").read_text(encoding="utf-8"))
        if rec["outcome"] == "failed":
            sys.exit(f"error: {a.single} did not pass the hard gate")
        target, measured = export([("single", rec)], a.out, [a.name])
        print(json.dumps({"file": str(a.out / a.name), "attempt": a.single, "target_lufs": round(target, 2),
                          "measured_lufs": round(measured[0], 2)}))
        return 0
    picks = select(records(), a.seed)
    if len(picks) < N_BEST + N_RANDOM:
        sys.exit(f"error: only {len(picks)} gate-passing attempts, need {N_BEST + N_RANDOM}")
    names = [f"{i:02d}.wav" for i in range(1, len(picks) + 1)]
    target, measured = export(picks, a.out, names)
    key = {"seed": a.seed, "target_lufs": round(target, 2),
           "spread_lu": round(max(measured) - min(measured), 3),
           "badness": "sum of critic dropout and jump strengths; lower is better",
           "files": {n: {"brief": r["brief"], "seed": r["seed"], "run_id": r["run_id"], "pick": p,
                         "badness": round(badness(r), 3), "measured_lufs": round(m, 2)}
                     for n, (p, r), m in zip(names, picks, measured, strict=True)}}
    (a.out / "key.json").write_text(json.dumps(key, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({k: key[k] for k in ("target_lufs", "spread_lu")}))
    return 0


if __name__ == "__main__":
    sys.exit(main())
