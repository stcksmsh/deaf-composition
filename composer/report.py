"""The critic report the composer revises from: gate result, critic events and measured features.

Events and features are on the score's bar grid; features are tables per section, per 4 bars
and per voice, never raw curves (docs/critic-report.md describes every number). The report
informs, it never forbids. The critic itself runs in its own venv; `run_critic` calls it
through a subprocess.
"""
import json
import re
import subprocess
from pathlib import Path

FREEZE_SENTENCE = "freeze = N bars without change; intended or not is your call."
TYPES = ("freeze", "dropout", "jump")
BANDS = ("sub", "low", "lowmid", "mid", "high", "air")
CRITIC_PY = Path("/secondary/deaf-composition-data/critic-venv/bin/python")
SCORE_TRACK = Path(__file__).resolve().parent.parent / "critic" / "score_track.py"
# a number token, not the digits inside a name such as "pad2"
_NUMBER = re.compile(r"(?<![A-Za-z_0-9.])-?\d+(?:\.\d+)?")
_PATH = re.compile(r"\S*/\S*(?:\s+\S*/\S*)*")  # file paths (a path may hold spaces): never shown


def run_critic(mix, score, out, stems=None):
    """Score a mix with critic/score_track.py in the critic venv; returns the events dict.
    stems: a directory of per-voice WAVs for the per-voice features, or None."""
    cmd = [str(CRITIC_PY), str(SCORE_TRACK), str(mix), "--score", str(score), "--out", str(out)]
    if stems is not None:
        cmd += ["--stems", str(stems)]
    subprocess.run(cmd, check=True, capture_output=True, text=True)
    return json.loads(Path(out).read_text())


def count_numbers(obj):
    """Numbers in a report: numeric JSON values plus number tokens inside strings (keys excluded)."""
    if isinstance(obj, bool) or obj is None:
        return 0
    if isinstance(obj, (int, float)):
        return 1
    if isinstance(obj, str):
        return len(_NUMBER.findall(obj))
    if isinstance(obj, dict):
        return sum(count_numbers(v) for v in obj.values())
    return sum(count_numbers(v) for v in obj)


def build(failures, events):
    """(json dict, plain text). failures: composer.gate.check() output; events: score_track's
    events.json dict, with its measured features under "features" when the critic made them.
    Everything is shown: every gate failure, note and event (events by bar), and the
    features. File paths are never shown."""
    summ = events.get("summary", {})
    rep = {
        "gate": {"pass": not failures,
                 "failures": [{"check": f["check"], "detail": _PATH.sub("<file>", f["detail"])} for f in failures]},
        "bars": summ.get("bars"),
        "counts": {t: sum(e["type"] == t for e in events["events"]) for t in TYPES},
        "freeze_bars": sum(e["duration_bars"] for e in events["events"] if e["type"] == "freeze"),
        "notes": [_PATH.sub("<file>", n) for n in events.get("notes", [])],
        "events": sorted(({k: e[k] for k in ("type", "bar", "duration_bars", "strength")} for e in events["events"]),
                         key=lambda e: (e["bar"], e["type"], -e["strength"])),
        "freeze_note": FREEZE_SENTENCE,
        "features": events.get("features"),
    }
    if rep["features"] is not None:
        rep["features"] = dict(rep["features"], notes=[_PATH.sub("<file>", n) for n in rep["features"]["notes"]])
    return rep, text(rep)


def text(rep):
    lines = [f"Gate: {'PASS' if rep['gate']['pass'] else 'FAIL'}"]
    lines += [f"- {f['check']}" + (f": {f['detail']}" if f["detail"] else "") for f in rep["gate"]["failures"]]
    c = rep["counts"]
    lines.append(f"Critic over {rep['bars']} bars: {c['freeze']} freeze ({rep['freeze_bars']} bars), "
                 f"{c['dropout']} dropout, {c['jump']} jump")
    for e in rep["events"]:
        span = f" for {e['duration_bars']} bars" if e["type"] != "jump" else ""
        lines.append(f"- {e['type']} at bar {e['bar']}{span}, strength {e['strength']:g}")
    lines += [f"Note: {n}" for n in rep["notes"]]
    lines.append(rep["freeze_note"])
    f = rep["features"]
    if f is None:
        lines.append("Features: absent.")
    else:
        lines += feature_text(f)
        lines += [f"Note: {n}" for n in f["notes"]]
    return "\n".join(lines) + "\n"


def _v(x):
    return "-" if x is None else f"{x:g}"


def _table(head, rows):
    """Columns right-aligned to their widest cell, the first left-aligned."""
    cells = [head] + [[c if isinstance(c, str) else _v(c) for c in r] for r in rows]
    w = [max(len(r[i]) for r in cells) for i in range(len(head))]
    return [" ".join(c.ljust(w[i]) if i == 0 else c.rjust(w[i]) for i, c in enumerate(r)).rstrip() for r in cells]


MIX_HEAD = ["LUFS", "peak", "crest", *BANDS, "centroid", "width", "onsets"]


def _mix_cols(f):
    return [f["lufs"], f["peak_dbfs"], f["crest_db"], *(f["bands_db"][b] for b in BANDS),
            f["centroid_hz"], f["width"], f["onsets_per_bar"]]


def feature_text(f):
    """The measured features as text lines: a track line, tables per section and per block,
    the change measure, then per-voice lines when stems were measured."""
    t = f["mix"]["track"]
    hz = ", ".join(f"{b} {f['bands_hz'][b][0]}-{f['bands_hz'][b][1]}" for b in BANDS)
    lines = [(f"Mix over {t['bars']} bars: {_v(t['lufs'])} LUFS integrated, short-term max {_v(t['st_max_lufs'])} "
              f"LUFS, loudness range {_v(t['lra_lu'])} LU, true peak {_v(t['true_peak_dbtp'])} dBTP, "
              f"sample peak {_v(t['peak_dbfs'])} dBFS."),
             ("Columns: LUFS = loudness; peak = sample peak dBFS; crest = peak over RMS, dB; "
              f"band levels dB ({hz} Hz; floor -90); centroid = spectral centroid Hz; "
              "width = side share of the energy (0 mono, 0.5 unrelated channels); onsets per bar; "
              "- = not measurable."),
             "Sections (stmax = loudest 3 s, LUFS; TP = true peak dBTP; short = under 3 s):"]
    rows = [[f"{s['name']} {s['start_bar']}-{s['start_bar'] + s['bars']}" + (" short" if s["short"] else ""),
             *([s["st_max_lufs"], s["true_peak_dbtp"], *_mix_cols(s)] if "lufs" in s else [None] * 14)]
            for s in f["mix"]["sections"]]
    lines += _table(["section", "stmax", "TP", *MIX_HEAD], rows)
    lines.append(f"Every {f['block_bars']} bars (bar = the block's first bar):")
    lines += _table(["bar", *MIX_HEAD], [[str(b["bar"]), *_mix_cols(b)] for b in f["mix"]["blocks"]])
    if f["mix"]["change"]:
        lines.append(f"Spectral change between consecutive {f['change_bars']}-bar blocks, mean dB difference over "
                     "24 bands 30 Hz-16 kHz (bar N: the block from N against the one before): "
                     + ", ".join(f"{c['bar']}: {_v(c['change_db'])}" for c in f["mix"]["change"]))
    st = f["stems"]
    if st is None:
        lines.append("Per-voice data: absent (no stems measured).")
        return lines
    lines.append("Voices per section: LUFS, centroid Hz, then each band's share of all stems' energy in "
                 "that band, % (" + " ".join(BANDS) + "); - = under the -70 LUFS gate.")
    for s in st["sections"]:
        parts = []
        for v in st["voices"]:
            d = s["voices"][v]
            parts.append(f"{v} -" if d["lufs"] is None else
                         f"{v} {_v(d['lufs'])} {_v(d['centroid_hz'])}Hz "
                         + " ".join(_v(d["band_share_pct"][b]) for b in BANDS))
        lines.append(f"- {s['name']} {s['start_bar']}: " + "; ".join(parts))
    if st["kick"] is None:
        lines.append("Kick ducking: absent (no stem named kick).")
    else:
        lines.append(f"Kick ducking ({st['kick']}): duck = a voice's low band (under 250 Hz) in the 50 ms after "
                     "each kick onset against 50 ms midway to the next, dB (negative = it dips for the kick); "
                     "vs kick = that voice's low band against the kick's in those 50 ms, dB.")
        for s in st["sections"]:
            parts = [f"{v} duck {_v(d['duck_db'])} vs kick {_v(d['low_vs_kick_db'])}"
                     for v, d in sorted(s["kick_ducking"].items())]
            lines.append(f"- {s['name']} {s['start_bar']} (kick {_v(s['kick_onsets_per_bar'])} onsets/bar): "
                         + ("; ".join(parts) or "no other voice sounding"))
    lines.append("Entries and exits: bars on-off (a bar is on when its RMS is above -60 dBFS), rise and fall in "
                 "bars (from 40 dB under the voice's level, at least -60 dBFS, to within 3 dB of it), and that "
                 "level in and out, dBFS: the loudest bar of the run's first 8 bars, and of its last 8.")
    for v in st["voices"]:
        runs = [f"{x['on_bar']}-{x['off_bar']} rise {_v(x['rise_bars'])} fall {_v(x['fall_bars'])} "
                f"level {_v(x['level_in_dbfs'])} {_v(x['level_out_dbfs'])}" for x in st["entries"][v]]
        lines.append(f"- {v}: " + ("; ".join(runs) or "never above -60 dBFS in a bar"))
    return lines
