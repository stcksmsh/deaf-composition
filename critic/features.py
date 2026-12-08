"""Measured features of a rendered track on the score's bar grid, for the composer to read.

    features.py mix.wav --score score.json [--stems DIR] --out features.json

Mix: per section and per 4-bar block, loudness (BS.1770 K-weighted, LUFS), sample and true
peak, crest, band levels, spectral centroid, stereo width and onset density; the spectral
change between consecutive 8-bar blocks; track totals. With a stems directory (one WAV per
voice, `<voice>.wav` or `stem-<voice>.wav`): per voice and section loudness, centroid and
share of each band, entries and exits with their rise and fall times, and how the other
voices' low end behaves around the kick's onsets. Every number is described in
docs/critic-report.md. Nothing here judges: the composer decides what the numbers mean.

The grid is the score's: tempo_bpm, 4/4, bar 0 at sample 0. A value that cannot be measured
(silence, too little audio) is None and a note says why.
"""
import argparse
import itertools
import json
import sys
from pathlib import Path

import numpy as np
import soundfile as sf
from scipy.signal import butter, lfilter, resample_poly, sosfilt

BANDS = (("sub", 20, 60), ("low", 60, 250), ("lowmid", 250, 500), ("mid", 500, 2000),
         ("high", 2000, 6000), ("air", 6000, 20000))
BLOCK_BARS = 4           # the fine grid of the report
CHANGE_BARS = 8          # blocks compared by the change measure
CHANGE_EDGES = np.geomspace(30.0, 16000.0, 25)  # 24 log-spaced bands for the change measure
FLOOR_DB = -90.0         # band levels are clipped here so silence compares as a finite level
N_FFT, HOP = 4096, 2048  # band spectrum (Hann, 50 % overlap: frames sum to the signal's energy)
ON_FFT, ON_HOP = 1024, 256
ON_WAIT = 6              # onset frames: at least ~32 ms apart at 48 kHz
ON_LEAD = 0.008          # the flux peaks this many seconds before a click (measured): added back
ON_FLOOR = 0.02          # mean log-flux per bin below which a peak is not an onset
ST_SECONDS = 3.0         # short-term loudness window, also the shortest section measured fully
PRESENT_DBFS = -60.0     # a voice sounds in a bar whose RMS is above this (the gate's silence level)
RISE_FROM_DB = 40.0      # a rise starts this far under the voice's level (-40 dBFS for a
#                          voice at 0 dBFS), but never under PRESENT_DBFS
RISE_TOL_DB = 3.0        # and ends within this of that level
LEVEL_BARS = 8           # a voice's level on entry (exit): its loudest bar in its first (last) 8 bars
KICK_WIN = 0.050         # ducking: seconds after each kick onset, and around each midpoint
LOW_HZ = 250.0           # ducking: "low band" is below this


# ---------------------------------------------------------------- signal helpers

def load(path):
    x, sr = sf.read(str(path), dtype="float64", always_2d=True)
    return x, sr


def db(p, floor=None):
    """10 log10 of a power; None for zero power unless floor is given."""
    if p > 0:
        v = 10 * np.log10(p)
        return v if floor is None else max(v, floor)
    return floor


def k_weight(x, sr):
    """BS.1770-4 K-weighting for any sample rate (libebur128's filter design)."""
    k = np.tan(np.pi * 1681.974450955533 / sr)
    q = 0.7071752369554196
    vh = 10 ** (3.999843853973347 / 20)
    vb = vh ** 0.4996667741545416
    a0 = 1 + k / q + k * k
    b1 = [(vh + vb * k / q + k * k) / a0, 2 * (k * k - vh) / a0, (vh - vb * k / q + k * k) / a0]
    a1 = [1, 2 * (k * k - 1) / a0, (1 - k / q + k * k) / a0]
    k = np.tan(np.pi * 38.13547087602444 / sr)
    q = 0.5003270373238773
    a2 = [1, 2 * (k * k - 1) / (1 + k / q + k * k), (1 - k / q + k * k) / (1 + k / q + k * k)]
    return lfilter([1, -2, 1], a2, lfilter(b1, a1, x, axis=0), axis=0)


class Loudness:
    """K-weighted power summed over channels, with cumulative sums for any time range."""

    def __init__(self, x, sr):
        self.sr = sr
        self.c = np.concatenate([[0.0], np.cumsum(np.sum(k_weight(x, sr) ** 2, axis=1))])

    def _mean(self, a, b):
        return (self.c[b] - self.c[a]) / (b - a)

    def windows(self, a, b, seconds, hop=0.1):
        """Mean powers of windows `seconds` long every `hop` s wholly inside samples [a, b)."""
        n, h = round(seconds * self.sr), round(hop * self.sr)
        st = np.arange(a, b - n + 1, h)
        return (self.c[st + n] - self.c[st]) / n

    def integrated(self, a, b):
        """BS.1770 gated loudness of samples [a, b) in LUFS, None if no 400 ms block passes."""
        p = self.windows(a, b, 0.4)
        p = p[p > 10 ** ((-70 + 0.691) / 10)]
        if not len(p):
            return None
        p = p[p > np.mean(p) * 10 ** (-10 / 10)]
        return -0.691 + 10 * np.log10(np.mean(p))

    def short_term(self, a, b):
        p = self.windows(a, b, ST_SECONDS)
        return [-0.691 + 10 * np.log10(v) for v in p if v > 0]

    def lra(self, a, b):
        """EBU Tech 3342 loudness range in LU, None without enough gated short-term windows."""
        p = self.windows(a, b, ST_SECONDS)
        p = p[p > 10 ** ((-70 + 0.691) / 10)]
        if len(p) < 2:
            return None
        p = p[p > np.mean(p) * 10 ** (-20 / 10)]
        lv = -0.691 + 10 * np.log10(p)
        return float(np.percentile(lv, 95) - np.percentile(lv, 10))


def frames_power(m, n_fft, hop):
    """One-sided power spectra of a mono signal, frames centred on k*hop, scaled so the bins of
    a frame sum to its (window-weighted) mean square."""
    w = np.hanning(n_fft + 1)[:n_fft]
    y = np.pad(m, (n_fft // 2, n_fft // 2))
    n = 1 + max(len(m) - 1, 0) // hop
    idx = np.arange(n)[:, None] * hop + np.arange(n_fft)[None, :]
    p = np.abs(np.fft.rfft(y[idx] * w, axis=1)) ** 2 / (n_fft * np.sum(w ** 2))
    p[:, 1:-1] *= 2
    return p


def band_sums(p, sr, n_fft, edges):
    f = np.fft.rfftfreq(n_fft, 1 / sr)
    return np.stack([p[:, (f >= lo) & (f < hi)].sum(axis=1) for lo, hi in edges], axis=1)


def onsets(m, sr):
    """Onset times in seconds: peaks of the log-magnitude spectral flux over an adaptive mean."""
    w = np.hanning(ON_FFT + 1)[:ON_FFT]
    y = np.pad(m, (ON_FFT // 2, ON_FFT // 2))
    n = 1 + max(len(m) - 1, 0) // ON_HOP
    idx = np.arange(n)[:, None] * ON_HOP + np.arange(ON_FFT)[None, :]
    mag = np.log1p(1000 * np.abs(np.fft.rfft(y[idx] * w, axis=1)) / np.sum(w))
    flux = np.maximum(np.diff(mag, axis=0, prepend=0), 0).mean(axis=1)  # frame 0 against silence
    if len(flux) < 3:
        return np.zeros(0)
    pad = np.pad(flux, (16, 16), mode="edge")
    loc_max = np.lib.stride_tricks.sliding_window_view(pad[16 - ON_WAIT:len(pad) - 16 + ON_WAIT],
                                                       2 * ON_WAIT + 1).max(axis=1)
    loc_mean = np.lib.stride_tricks.sliding_window_view(pad, 33).mean(axis=1)
    pk = np.flatnonzero((flux >= loc_max) & (flux > 1.5 * loc_mean) & (flux > ON_FLOOR))
    keep, last = [], -ON_WAIT - 1
    for i in pk:  # equal neighbours on a plateau: keep the first
        if i - last > ON_WAIT:
            keep.append(i)
            last = i
    return np.asarray(keep) * ON_HOP / sr + ON_LEAD


def inside(fbar, half, b0, b1):
    """Frames (centres at fbar, half a window in bars) wholly inside bars [b0, b1)."""
    return (fbar - half >= b0) & (fbar + half <= b1)


def r(v, nd=1):
    """Rounded for the report; None stays None."""
    return None if v is None or not np.isfinite(v) else round(float(v), nd)


# ---------------------------------------------------------------- grid

def grid(score):
    if list(score.get("meter", [4, 4])) != [4, 4]:
        raise SystemExit(f"meter {score['meter']}: the critic handles 4/4 only")
    bar_s = 4 * 60.0 / float(score["tempo_bpm"])
    secs = score.get("sections") or [{"name": "track", "start_bar": 0, "bars": int(score["total_bars"])}]
    return bar_s, int(score["total_bars"]), [(s["name"], int(s["start_bar"]), int(s["bars"])) for s in secs]


# ---------------------------------------------------------------- mix

def mix_features(x, sr, bar_s, total_bars, sections, notes):
    n = len(x)
    bars = min(total_bars, int(np.ceil(n / (bar_s * sr) - 1e-9)))
    if bars < total_bars:
        notes.append(f"mix holds {bars} of the score's {total_bars} bars: later bars not measured")

    def smp(bar):
        return min(round(bar * bar_s * sr), n)

    m = x.mean(axis=1)
    loud = Loudness(x, sr)
    up = resample_poly(x, 4, 1, axis=0) if n else x  # 4x oversampled for the true peak
    p = frames_power(m, N_FFT, HOP)
    bands = band_sums(p, sr, N_FFT, [(lo, hi) for _, lo, hi in BANDS])
    fine = band_sums(p, sr, N_FFT, list(itertools.pairwise(CHANGE_EDGES)))
    freqs = np.fft.rfftfreq(N_FFT, 1 / sr)
    cen_num, tot = p @ freqs, p.sum(axis=1)
    fbar = np.arange(len(p)) * HOP / sr / bar_s  # bar position of each frame centre
    half = N_FFT / 2 / sr / bar_s
    on_bars = onsets(m, sr) / bar_s
    mid, side = (x[:, 0] + x[:, -1]) / 2, (x[:, 0] - x[:, -1]) / 2

    def region(b0, b1):
        a, b = smp(b0), smp(b1)
        if b <= a:
            return None
        seg = x[a:b]
        pk = float(np.max(np.abs(seg)))
        ms = float(np.mean(seg ** 2))
        sel = inside(fbar, half, b0, b1)
        bp = bands[sel].mean(axis=0) if sel.any() else np.zeros(len(BANDS))
        cn = cen_num[sel].sum() / tot[sel].sum() if sel.any() and tot[sel].sum() > 0 else None
        em, es = float(np.sum(mid[a:b] ** 2)), float(np.sum(side[a:b] ** 2))
        return {"lufs": r(loud.integrated(a, b)),
                "peak_dbfs": r(db(pk ** 2)),
                "crest_db": r(db(pk ** 2) - db(ms)) if ms > 0 else None,
                "bands_db": {name: r(db(v, FLOOR_DB)) for (name, _, _), v in zip(BANDS, bp)},
                "centroid_hz": None if cn is None else round(cn),
                "width": r(es / (em + es), 2) if em + es > 0 else None,
                "onsets_per_bar": r(np.sum((on_bars >= b0) & (on_bars < b1)) / (b1 - b0))}

    out_secs = []
    for name, s0, nb in sections:
        s1 = min(s0 + nb, bars)
        f = region(s0, s1) if s1 > s0 else None
        row = {"name": name, "start_bar": s0, "bars": nb, "short": nb * bar_s < ST_SECONDS}
        if f is None:
            notes.append(f"section {name}: no audio in its bars, not measured")
        else:
            a, b = smp(s0), smp(s1)
            st = loud.short_term(a, b)
            f["st_max_lufs"] = r(max(st)) if st else None
            f["true_peak_dbtp"] = r(db(float(np.max(np.abs(up[4 * a:4 * b]))) ** 2))
            row.update(f)
            if row["short"]:
                notes.append(f"section {name}: shorter than the {ST_SECONDS:g} s short-term window, "
                             "short-term loudness absent")
        out_secs.append(row)

    blocks = []
    for b0 in range(0, bars, BLOCK_BARS):
        f = region(b0, min(b0 + BLOCK_BARS, bars))
        if f is not None:
            blocks.append({"bar": b0, **f})

    change = change_measure(fine, lambda b0: inside(fbar, half, b0, b0 + CHANGE_BARS), bars)
    if not change:
        notes.append(f"under {2 * CHANGE_BARS} bars: no change measure between {CHANGE_BARS}-bar blocks")

    a, b = 0, smp(bars)
    st = loud.short_term(a, b)
    track = {"lufs": r(loud.integrated(a, b)), "st_max_lufs": r(max(st)) if st else None,
             "lra_lu": r(loud.lra(a, b)),
             "true_peak_dbtp": r(db(float(np.max(np.abs(up))) ** 2)) if n else None,
             "peak_dbfs": r(db(float(np.max(np.abs(x))) ** 2)) if n else None,
             "bars": bars}
    if track["lufs"] is None:
        notes.append("mix below the -70 LUFS gate: loudness absent")
    if track["lra_lu"] is None:
        notes.append("too little gated audio for the loudness range")
    return {"track": track, "sections": out_secs, "blocks": blocks, "change": change}


def change_measure(fine, frames, bars):
    """Mean absolute difference, dB, of the fine band levels of each CHANGE_BARS block against
    the block before. frames(b0): the frames of the block starting at bar b0."""
    lv = [np.array([db(v, FLOOR_DB) for v in fine[frames(b0)].mean(axis=0)])
          for b0 in range(0, bars - CHANGE_BARS + 1, CHANGE_BARS)]
    return [{"bar": i * CHANGE_BARS, "change_db": r(np.mean(np.abs(lv[i] - lv[i - 1])))} for i in range(1, len(lv))]


# ---------------------------------------------------------------- stems

def find_stems(stems_dir):
    out = {}
    for p in sorted(Path(stems_dir).glob("*.wav")):
        out[p.stem.removeprefix("stem-")] = p
    return out


def runs(active):
    """[start, end) index pairs of True runs."""
    out, start = [], None
    for i, a in enumerate(list(active) + [False]):
        if a and start is None:
            start = i
        elif not a and start is not None:
            out.append((start, i))
            start = None
    return out


def entries(x, sr, bar_s, bars):
    """Entries and exits of one stem: the bars where it starts and stops sounding (bar RMS
    above PRESENT_DBFS) and the bars it takes to rise from RISE_FROM_DB under its level to
    within RISE_TOL_DB of it, and to fall back. Its level on entry (exit) is its loudest bar in
    the first (last) LEVEL_BARS bars of the run: about its section level, without counting a
    release tail that spills into the next section as the level it leaves from."""
    beat_n = bar_s * sr / 4
    nb = bars * 4

    def lvl(a, b):
        a, b = round(a * beat_n), min(round(b * beat_n), len(x))
        return db(float(np.mean(x[a:b] ** 2)), -200.0) if b > a else -200.0

    beat = np.array([lvl(i, i + 1) for i in range(nb)])
    bar = np.array([lvl(4 * i, 4 * i + 4) for i in range(bars)])
    out = []
    for b0, b1 in runs(bar > PRESENT_DBFS):
        ref_in = bar[b0:min(b1, b0 + LEVEL_BARS)].max()
        ref_out = bar[max(b0, b1 - LEVEL_BARS):b1].max()
        lo_in, lo_out = max(ref_in - RISE_FROM_DB, PRESENT_DBFS), max(ref_out - RISE_FROM_DB, PRESENT_DBFS)
        on = next(i for i in range(4 * max(b0 - 1, 0), nb) if beat[i] > lo_in)
        full = next(i for i in range(on, nb) if beat[i] >= ref_in - RISE_TOL_DB)
        off = next(i for i in range(min(4 * b1 + 3, nb - 1), -1, -1) if beat[i] > lo_out)
        last = next(i for i in range(off, -1, -1) if beat[i] >= ref_out - RISE_TOL_DB)
        out.append({"on_bar": b0, "off_bar": b1, "rise_bars": (full - on) / 4, "fall_bars": (off - last) / 4,
                    "level_in_dbfs": r(ref_in), "level_out_dbfs": r(ref_out)})
    return out


def lowpass_power(m, sr):
    return sosfilt(butter(4, LOW_HZ, fs=sr, output="sos"), m) ** 2


def ducking(kick_on, low, kick_low, sr, s0_t, s1_t):
    """(duck_db, low_vs_kick_db) for one voice in one section, or (None, None) without kicks.
    duck_db: low-band power in KICK_WIN after each kick onset over the same length centred
    between that onset and the next; low_vs_kick_db: the voice's low-band power over the
    kick's in the windows after the onsets."""
    w = round(KICK_WIN * sr)
    t = kick_on[(kick_on >= s0_t) & (kick_on < s1_t)]
    after = between = kick_after = 0.0
    n = 0
    for k in range(len(t) - 1):
        if t[k + 1] - t[k] < 2 * KICK_WIN:
            continue
        a = round(t[k] * sr)
        c = round((t[k] + t[k + 1]) / 2 * sr) - w // 2
        after += low[a:a + w].sum()
        between += low[c:c + w].sum()
        kick_after += kick_low[a:a + w].sum()
        n += 1
    if not n:
        return None, None
    duck = r(db(after) - db(between)) if after > 0 and between > 0 else None
    vs = r(db(after) - db(kick_after)) if after > 0 and kick_after > 0 else None
    return duck, vs


def stem_features(stems, sr_mix, bar_s, bars, sections, notes):
    if not stems:
        notes.append("no stems given: per-voice data absent")
        return None
    data = {}
    for v, p in stems.items():
        x, sr = load(p)
        if sr != sr_mix:
            notes.append(f"stem {v}: {sr} Hz, the mix is {sr_mix} Hz; stem skipped")
            continue
        data[v] = x
    sr = sr_mix
    secs = [(name, s0, min(s0 + nb, bars)) for name, s0, nb in sections if s0 < bars]
    edges = [(lo, hi) for _, lo, hi in BANDS]
    freqs = np.fft.rfftfreq(N_FFT, 1 / sr)
    per = {}
    for v, x in data.items():
        m = x.mean(axis=1)
        p = frames_power(m, N_FFT, HOP)
        per[v] = {"x": x, "m": m, "loud": Loudness(x, sr), "bands": band_sums(p, sr, N_FFT, edges),
                  "cen": p @ freqs, "tot": p.sum(axis=1), "fbar": np.arange(len(p)) * HOP / sr / bar_s}
    half = N_FFT / 2 / sr / bar_s
    kick = next((v for v in sorted(per) if "kick" in v.lower()), None)
    if kick is None:
        notes.append("no stem named kick: kick ducking absent")
    else:
        kick_on = onsets(per[kick]["m"], sr)
        kick_low = lowpass_power(per[kick]["m"], sr)
    rows = []
    for name, s0, s1 in secs:
        band_p = {}
        for v, d in per.items():
            sel = inside(d["fbar"], half, s0, s1)
            band_p[v] = d["bands"][sel].mean(axis=0) if sel.any() else np.zeros(len(BANDS))
        total = sum(band_p.values())
        voices = {}
        for v, d in per.items():
            a, b = round(s0 * bar_s * sr), min(round(s1 * bar_s * sr), len(d["x"]))
            lufs = d["loud"].integrated(a, b) if b > a else None
            if lufs is None:
                voices[v] = {"lufs": None}
                continue
            sel = inside(d["fbar"], half, s0, s1)
            tot = d["tot"][sel].sum()
            voices[v] = {"lufs": r(lufs), "centroid_hz": round(d["cen"][sel].sum() / tot) if tot > 0 else None,
                         "band_share_pct": {bn: round(100 * band_p[v][i] / total[i]) if total[i] > 0 else None
                                            for i, (bn, _, _) in enumerate(BANDS)}}
        row = {"name": name, "start_bar": s0, "voices": voices}
        if kick is not None:
            k_on = kick_on[(kick_on >= s0 * bar_s) & (kick_on < s1 * bar_s)]
            row["kick_onsets_per_bar"] = r(len(k_on) / (s1 - s0))
            duck = {}
            for v, d in per.items():
                if v == kick or voices[v]["lufs"] is None:
                    continue
                if "low" not in d:
                    d["low"] = lowpass_power(d["m"], sr)
                dd, vs = ducking(kick_on, d["low"], kick_low, sr, s0 * bar_s, s1 * bar_s)
                if dd is not None or vs is not None:
                    duck[v] = {"duck_db": dd, "low_vs_kick_db": vs}
            row["kick_ducking"] = duck
        rows.append(row)
    shape = {v: entries(d["x"], sr, bar_s, bars) for v, d in per.items()}
    return {"voices": sorted(per), "kick": kick, "sections": rows, "entries": shape}


# ---------------------------------------------------------------- top level

def features(mix, score, stems_dir=None):
    """The features dict for a mix WAV and a kabl-score dict, plus stems when stems_dir is given."""
    bar_s, total_bars, sections = grid(score)
    notes = []
    if not score.get("sections"):
        notes.append("score has no sections: the whole track is one section")
    x, sr = load(mix)
    if x.size and float(np.max(np.abs(x))) == 0:
        notes.append("silent mix: levels absent")
    out = {"schema": "critic-features/1", "bar_seconds": round(bar_s, 6), "block_bars": BLOCK_BARS,
           "change_bars": CHANGE_BARS, "bands_hz": {n: [lo, hi] for n, lo, hi in BANDS}}
    out["mix"] = mix_features(x, sr, bar_s, total_bars, sections, notes)
    bars = out["mix"]["track"]["bars"]
    out["stems"] = stem_features(find_stems(stems_dir) if stems_dir else {}, sr, bar_s, bars, sections, notes)
    out["notes"] = notes
    return out


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("wav", type=Path)
    ap.add_argument("--score", type=Path, required=True)
    ap.add_argument("--stems", type=Path, help="directory of per-voice WAVs")
    ap.add_argument("--out", type=Path, required=True)
    args = ap.parse_args(argv)
    res = features(args.wav, json.loads(args.score.read_text()), args.stems)
    args.out.write_text(json.dumps(res, indent=1, sort_keys=True) + "\n")


if __name__ == "__main__":
    sys.exit(main())
