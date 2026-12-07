"""The compact critic report the composer revises from: gate result plus critic events.

At most MAX_NUMBERS numbers in all (counted, asserted), events with bar indices, never raw
curves. The critic itself runs in its own venv; `run_critic` calls it through a subprocess.
"""
import json
import re
import subprocess
from pathlib import Path

MAX_NUMBERS = 40
FREEZE_SENTENCE = "freeze = N bars without change; intended or not is your call."
TYPES = ("freeze", "dropout", "jump")
CRITIC_PY = Path("/secondary/deaf-composition-data/critic-venv/bin/python")
SCORE_TRACK = Path(__file__).resolve().parent.parent / "critic" / "score_track.py"
# a number token, not the digits inside a name such as "pad2"
_NUMBER = re.compile(r"(?<![A-Za-z_0-9.])-?\d+(?:\.\d+)?")


def run_critic(mix, score, out):
    """Score a mix with critic/score_track.py in the critic venv; returns the events dict."""
    subprocess.run([str(CRITIC_PY), str(SCORE_TRACK), str(mix), "--score", str(score), "--out", str(out)],
                   check=True, capture_output=True, text=True)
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
    events.json dict. Events beyond the number budget are dropped weakest first and counted."""
    summ = events.get("summary", {})
    rep = {
        "gate": {"pass": not failures, "failures": [{"check": f["check"], "detail": f["detail"]} for f in failures]},
        "bars": summ.get("bars"),
        "counts": {t: sum(e["type"] == t for e in events["events"]) for t in TYPES},
        "freeze_bars": sum(e["duration_bars"] for e in events["events"] if e["type"] == "freeze"),
        "notes": list(events.get("notes", [])),
        "events": [],
        "events_not_shown": 0,
        "freeze_note": FREEZE_SENTENCE,
    }
    ranked = sorted(events["events"], key=lambda e: (-e["strength"], e["bar"], e["type"]))
    shown = []
    for i, e in enumerate(ranked):
        trial = dict(rep, events=shown + [e], events_not_shown=len(ranked) - i - 1)
        if max(count_numbers(trial), count_numbers(text(trial))) > MAX_NUMBERS:
            break
        shown.append(e)
    rep["events"] = sorted(({k: e[k] for k in ("type", "bar", "duration_bars", "strength")} for e in shown),
                           key=lambda e: (e["bar"], e["type"]))
    rep["events_not_shown"] = len(ranked) - len(shown)
    txt = text(rep)
    assert count_numbers(rep) <= MAX_NUMBERS and count_numbers(txt) <= MAX_NUMBERS
    return rep, txt


def text(rep):
    lines = [f"Gate: {'PASS' if rep['gate']['pass'] else 'FAIL'}"]
    lines += [f"- {f['check']}: {f['detail']}" for f in rep["gate"]["failures"]]
    c = rep["counts"]
    lines.append(f"Critic over {rep['bars']} bars: {c['freeze']} freeze ({rep['freeze_bars']} bars), "
                 f"{c['dropout']} dropout, {c['jump']} jump")
    for e in rep["events"]:
        span = f" for {e['duration_bars']} bars" if e["type"] != "jump" else ""
        lines.append(f"- {e['type']} at bar {e['bar']}{span}, strength {e['strength']:g}")
    if rep["events_not_shown"]:
        lines.append(f"- {rep['events_not_shown']} weaker events not shown")
    lines += [f"Note: {n}" for n in rep["notes"]]
    lines.append(rep["freeze_note"])
    return "\n".join(lines) + "\n"
