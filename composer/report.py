"""The compact critic report the composer revises from: gate result plus critic events.

At most MAX_NUMBERS numbers in all, for any input, events with bar indices, never raw
curves. The critic itself runs in its own venv; `run_critic` calls it through a subprocess.
"""
import json
import re
import subprocess
from pathlib import Path

MAX_NUMBERS = 40
MAX_FAILURES = 5
MAX_NOTES = 3
FREEZE_SENTENCE = "freeze = N bars without change; intended or not is your call."
TYPES = ("freeze", "dropout", "jump")
CRITIC_PY = Path("/secondary/deaf-composition-data/critic-venv/bin/python")
SCORE_TRACK = Path(__file__).resolve().parent.parent / "critic" / "score_track.py"
# a number token, not the digits inside a name such as "pad2"
_NUMBER = re.compile(r"(?<![A-Za-z_0-9.])-?\d+(?:\.\d+)?")
_PATH = re.compile(r"\S*/\S*(?:\s+\S*/\S*)*")  # file paths (a path may hold spaces): never shown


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


def _fits(rep):
    return max(count_numbers(rep), count_numbers(text(rep))) <= MAX_NUMBERS


def _key_number(detail):
    """The detail cut just after its first number, or None if it has none."""
    m = _NUMBER.search(detail)
    return detail[:m.end()] if m else None


def build(failures, events):
    """(json dict, plain text) with at most MAX_NUMBERS numbers for any input. failures:
    composer.gate.check() output; events: score_track's events.json dict. Within the budget,
    gate failures come first (in order, at most MAX_FAILURES, each detail cut to its first
    number if the whole does not fit), then critic notes (at most MAX_NOTES), then events
    strongest first. What does not fit is counted, not shown. File paths are never shown."""
    summ = events.get("summary", {})
    rep = {
        "gate": {"pass": not failures, "failures": [], "failures_not_shown": len(failures)},
        "bars": summ.get("bars"),
        "counts": {t: sum(e["type"] == t for e in events["events"]) for t in TYPES},
        "freeze_bars": sum(e["duration_bars"] for e in events["events"] if e["type"] == "freeze"),
        "notes": [],
        "notes_not_shown": len(events.get("notes", [])),
        "events": [],
        "events_not_shown": len(events["events"]),
        "freeze_note": FREEZE_SENTENCE,
    }
    gate = rep["gate"]
    for f in failures[:MAX_FAILURES]:
        detail = _PATH.sub("<file>", f["detail"])
        for d in (detail, _key_number(detail), ""):
            if d is None:
                continue
            gate["failures"].append({"check": f["check"], "detail": d})
            gate["failures_not_shown"] -= 1
            if _fits(rep):
                break
            gate["failures"].pop()
            gate["failures_not_shown"] += 1
    for n in events.get("notes", [])[:MAX_NOTES]:
        rep["notes"].append(_PATH.sub("<file>", n))
        rep["notes_not_shown"] -= 1
        if not _fits(rep):
            rep["notes"].pop()
            rep["notes_not_shown"] += 1
            break
    ranked = sorted(events["events"], key=lambda e: (-e["strength"], e["bar"], e["type"]))
    for e in ranked:
        rep["events"].append({k: e[k] for k in ("type", "bar", "duration_bars", "strength")})
        rep["events_not_shown"] -= 1
        if not _fits(rep):
            rep["events"].pop()
            rep["events_not_shown"] += 1
            break
    rep["events"].sort(key=lambda e: (e["bar"], e["type"]))
    txt = text(rep)
    assert count_numbers(rep) <= MAX_NUMBERS and count_numbers(txt) <= MAX_NUMBERS  # holds by construction
    return rep, txt


def text(rep):
    lines = [f"Gate: {'PASS' if rep['gate']['pass'] else 'FAIL'}"]
    lines += [f"- {f['check']}" + (f": {f['detail']}" if f["detail"] else "") for f in rep["gate"]["failures"]]
    if rep["gate"]["failures_not_shown"]:
        lines.append(f"- +{rep['gate']['failures_not_shown']} more failures")
    c = rep["counts"]
    lines.append(f"Critic over {rep['bars']} bars: {c['freeze']} freeze ({rep['freeze_bars']} bars), "
                 f"{c['dropout']} dropout, {c['jump']} jump")
    for e in rep["events"]:
        span = f" for {e['duration_bars']} bars" if e["type"] != "jump" else ""
        lines.append(f"- {e['type']} at bar {e['bar']}{span}, strength {e['strength']:g}")
    if rep["events_not_shown"]:
        lines.append(f"- {rep['events_not_shown']} weaker events not shown")
    lines += [f"Note: {n}" for n in rep["notes"]]
    if rep["notes_not_shown"]:
        lines.append(f"Note: +{rep['notes_not_shown']} more notes")
    lines.append(rep["freeze_note"])
    return "\n".join(lines) + "\n"
