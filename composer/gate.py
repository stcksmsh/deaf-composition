"""Hard gate on a render: automatic reject before the critic report.

Checks: render failure (nonzero exit, missing or unreadable mix or roster stem), NaN or inf
samples, silent mix, silent roster stem, true peak above -0.5 dBTP, runtime more than 10 %
off the score.
`check()` returns a list of failures {check, detail}; an empty list passes.
"""
import struct
from pathlib import Path

import numpy as np

SILENT_DBFS = -60.0     # a file whose peak over its whole length is below this is silent
TRUE_PEAK_MAX_DBTP = -0.5
RUNTIME_TOL = 0.10

# ITU-R BS.1770-4 Annex 2: 48-tap, 4-phase FIR for 4x oversampling (phase k = output sample k/4).
BS1770_PHASES = np.array([
    [0.0017089843750, 0.0109863281250, -0.0196533203125, 0.0332031250000, -0.0594482421875,
     0.1373291015625, 0.9721679687500, -0.1022949218750, 0.0476074218750, -0.0266113281250,
     0.0148925781250, -0.0083007812500],
    [-0.0291748046875, 0.0292968750000, -0.0517578125000, 0.0891113281250, -0.1665039062500,
     0.4650878906250, 0.7797851562500, -0.2003173828125, 0.1015625000000, -0.0582275390625,
     0.0330810546875, -0.0189208984375],
    [-0.0189208984375, 0.0330810546875, -0.0582275390625, 0.1015625000000, -0.2003173828125,
     0.7797851562500, 0.4650878906250, -0.1665039062500, 0.0891113281250, -0.0517578125000,
     0.0292968750000, -0.0291748046875],
    [-0.0083007812500, 0.0148925781250, -0.0266113281250, 0.0476074218750, -0.1022949218750,
     0.9721679687500, 0.1373291015625, -0.0594482421875, 0.0332031250000, -0.0196533203125,
     0.0109863281250, 0.0017089843750],
])


def read_wav(path):
    """(samples float64 of shape (frames, channels), sample rate). PCM 16/24/32 or IEEE float
    32/64, plain or WAVE_FORMAT_EXTENSIBLE. Float samples are kept as they are (not clamped)."""
    data = Path(path).read_bytes()
    if data[:4] != b"RIFF" or data[8:12] != b"WAVE":
        raise ValueError("not a RIFF/WAVE file")
    fmt = body = None
    pos = 12
    while pos + 8 <= len(data):
        cid, size = data[pos:pos + 4], struct.unpack("<I", data[pos + 4:pos + 8])[0]
        chunk = data[pos + 8:pos + 8 + size]
        if cid == b"fmt ":
            fmt = chunk
        elif cid == b"data":
            body = chunk
        pos += 8 + size + (size & 1)
    if fmt is None or body is None:
        raise ValueError("missing fmt or data chunk")
    tag, ch, sr = struct.unpack("<HHI", fmt[:8])
    bits = struct.unpack("<H", fmt[14:16])[0]
    if tag == 0xFFFE:
        tag = struct.unpack("<H", fmt[24:26])[0]
    if ch < 1 or bits % 8:
        raise ValueError(f"bad format: {ch} channels, {bits} bits")
    width = bits // 8
    body = body[:len(body) - len(body) % (width * ch)]
    if tag == 3 and bits in (32, 64):
        x = np.frombuffer(body, f"<f{width}").astype(np.float64)
    elif tag == 1 and bits in (16, 32):
        x = np.frombuffer(body, f"<i{width}").astype(np.float64) / 2 ** (bits - 1)
    elif tag == 1 and bits == 24:
        b = np.frombuffer(body, np.uint8).reshape(-1, 3).astype(np.int32)
        v = b[:, 0] | (b[:, 1] << 8) | (b[:, 2] << 16)
        x = np.where(v >= 1 << 23, v - (1 << 24), v).astype(np.float64) / 2 ** 23
    else:
        raise ValueError(f"unsupported WAV format tag {tag}, {bits} bits")
    return x.reshape(-1, ch), sr


def db(v):
    return 20 * np.log10(v) if v > 0 else -np.inf


def sample_peak_db(x):
    return db(float(np.max(np.abs(x)))) if x.size else -np.inf


def true_peak_dbtp(x):
    """Max over channels of the 4x oversampled absolute peak (BS.1770-4 Annex 2), in dBTP.
    Never below the sample peak."""
    peak = float(np.max(np.abs(x))) if x.size else 0.0
    for c in range(x.shape[1]):
        for h in BS1770_PHASES:
            if len(x) >= len(h):
                peak = max(peak, float(np.max(np.abs(np.convolve(x[:, c], h, mode="valid")))))
    return db(peak)


def expected_seconds(score):
    num, den = score.get("meter", [4, 4])
    return score["total_bars"] * num * (4 / den) * 60 / score["tempo_bpm"]


def _load(path, what, failures):
    """(samples, sample rate, frames), or None if unreadable. Samples are empty if any is
    NaN or inf, so only the runtime check reads that file."""
    try:
        got = read_wav(path)
    except (OSError, ValueError, struct.error) as e:
        reason = e.strerror if isinstance(e, OSError) and e.strerror else str(e)
        failures.append({"check": "render_failure", "detail": f"{what} unreadable ({reason})"})
        return None
    if not np.isfinite(got[0]).all():
        failures.append({"check": "invalid_samples", "detail": f"{what} has NaN or inf samples"})
        return got[0][:0], got[1], len(got[0])
    return got[0], got[1], len(got[0])


def check(mix, stems, score, roster, exit_code=0):
    """Hard-gate a render. mix: path of the mix WAV; stems: {voice: WAV path}; score: the
    score.json dict (tempo_bpm, meter, total_bars); roster: voices that must each have a
    stem with sound; exit_code: the renderer's exit status."""
    failures = []
    if exit_code != 0:
        failures.append({"check": "render_failure", "detail": f"renderer exited with status {exit_code}"})
    got = _load(mix, "mix", failures)
    if got is not None:
        x, sr, frames = got
        peak = sample_peak_db(x) if x.size else None  # None: invalid samples, already reported
        if peak is None:
            pass
        elif peak < SILENT_DBFS:
            failures.append({"check": "silent_mix",
                             "detail": f"mix peak {peak:.1f} dBFS is below {SILENT_DBFS:g} dBFS"})
        else:
            tp = true_peak_dbtp(x)
            if tp > TRUE_PEAK_MAX_DBTP:
                failures.append({"check": "true_peak",
                                 "detail": f"mix true peak {tp:.2f} dBTP is above {TRUE_PEAK_MAX_DBTP:g} dBTP "
                                           f"(sample peak {peak:.2f} dBFS)"})
        want = expected_seconds(score)
        have = frames / sr
        if abs(have - want) > RUNTIME_TOL * want:
            failures.append({"check": "runtime",
                             "detail": f"mix runs {have:.1f} s, the score's {score['total_bars']} bars at "
                                       f"{score['tempo_bpm']:g} bpm are {want:.1f} s "
                                       f"({100 * (have - want) / want:+.0f} %)"})
    for voice in roster:
        if voice not in stems:
            failures.append({"check": "render_failure", "detail": f"no stem for roster voice '{voice}'"})
            continue
        got = _load(stems[voice], f"stem '{voice}'", failures)
        if got is not None and got[0].size:
            peak = sample_peak_db(got[0])
            if peak < SILENT_DBFS:
                failures.append({"check": "silent_stem",
                                 "detail": f"stem '{voice}' is silent (peak {peak:.1f} dBFS)"})
    return failures
