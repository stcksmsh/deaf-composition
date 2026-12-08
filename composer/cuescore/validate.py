"""Structural checks and the transition rules R1-R4 (docs/cue-score.md).

check(text) parses and validates, and returns every diagnostic sorted by line.
"""
from decimal import Decimal
from itertools import pairwise

from .parse import HEADER, LANES, Diagnostic, parse

MIN_RAMP_DELTA = Decimal("0.2")
MIN_RAMP_BARS = 2
MIN_MORPH_BEATS = 8
MAX_MORPH_BEATS = 16  # kabl_core::composite::MAX_MORPH_BEATS
STAGED_WINDOW = 8
MAX_HARD_CUTS = 2
WINDOW_BARS = 16
# Events that ramp a value over bars: macros and the per-voice fade and tone lanes.
RAMPS = ("macro",) + LANES


def activity(score):
    """Active voices per bar (a set per bar). Bars before the first cue are silent.

    Cue events on the same bar launch in file order, so the last one sets the bar's state.
    """
    launches = sorted(
        (e for e in score.events if e.kind == "cue" and e.cue in score.cues and 0 <= e.bar < score.bars),
        key=lambda e: (e.bar, e.line),
    )
    per_bar, current, i = [], set(), 0
    for t in range(score.bars):
        while i < len(launches) and launches[i].bar == t:
            current = set(score.cues[launches[i].cue].voices)
            i += 1
        per_bar.append(current)
    return per_bar


def changes(per_bar):
    """For every bar, the voices that enter or exit on it. Bar 0 has no changes."""
    return [set()] + [per_bar[t] ^ per_bar[t - 1] for t in range(1, len(per_bar))]


def has_lead_in(score, b, changed):
    """True if a lead-in (R1 a, b or c) ends on bar b."""
    for e in score.events:
        if (e.kind in RAMPS and e.bar + e.length == b and e.length >= MIN_RAMP_BARS
                and abs(e.end - e.start) >= MIN_RAMP_DELTA):
            return True
        if e.kind == "morph" and e.bar * 4 + e.beats == b * 4 and e.beats >= MIN_MORPH_BEATS:
            return True
    staged = [t for t in range(max(1, b - STAGED_WINDOW), b + 1) if t < len(changed) and changed[t]]
    return len(staged) >= 2 and staged[0] <= b - 2


def validate(score):
    out = []

    def err(code, line, message, fld=None):
        out.append(Diagnostic(code, line, message, fld))

    for h in HEADER:
        if h not in score.header_lines:
            err("S02", 1, f"missing header field '{h}'", h)

    roster = set(score.roster)
    for c in score.cues.values():
        for v in c.voices:
            if v not in roster:
                err("S11", c.line, f"voice '{v}' is not in the roster", "voices")

    for e in score.events:
        if e.kind == "cue" and e.cue not in score.cues:
            err("S11", e.line, f"no cue named '{e.cue}'", "cue")
        if e.kind in ("morph",) + LANES and e.voice not in roster:
            err("S11", e.line, f"voice '{e.voice}' is not in the roster", "voice")

    total = score.bars
    if total is None:
        return out

    # Sections tile 0..total.
    if not score.sections:
        err("S06", 1, f"no sections: sections must cover bars 0-{total}")
    pos = 0
    for sec in sorted(score.sections, key=lambda x: (x.start, x.line)):
        if sec.start > pos:
            err("S06", sec.line, f"gap: bars {pos}-{sec.start} are in no section", "start_bar")
        elif sec.start < pos:
            err("S06", sec.line, f"overlap: section starts at bar {sec.start}, the previous one ends at {pos}",
                "start_bar")
        pos = max(pos, sec.start + sec.bars)
    if score.sections and pos != total:
        last = max(score.sections, key=lambda x: (x.start + x.bars, x.line))
        what = f"sections end at bar {pos}, the track has {total} bars"
        err("S06", last.line, what, "bars")

    # Events inside the track.
    inside = []
    for e in score.events:
        if not 0 <= e.bar < total:
            err("S08", e.line, f"bar {e.bar} is outside the track (bars 0-{total - 1})", "bar")
        else:
            inside.append(e)
    for e in inside:
        if e.kind in RAMPS and e.bar + e.length > total:
            err("S09", e.line, f"ramp runs past the last bar ({total})", "over")
        if e.kind == "morph" and e.bar * 4 + e.beats > total * 4:
            err("S09", e.line, f"morph runs past the last bar ({total})", "over")
        if e.kind == "morph" and e.beats > MAX_MORPH_BEATS:
            err("S12", e.line, f"morph lasts {e.beats} beats; kabl morphs over at most {MAX_MORPH_BEATS}", "over")

    def lane(e):
        return f"m{e.macro}" if e.kind == "macro" else f"{e.kind} {e.voice}"

    ramps = sorted((e for e in inside if e.kind in RAMPS), key=lambda e: (lane(e), e.bar, e.line))
    for a, b in pairwise(ramps):
        if lane(a) == lane(b) and b.bar < a.bar + a.length:
            err("S10", b.line, f"{lane(b)} is still ramping (line {a.line}, bars {a.bar}-{a.bar + a.length})",
                "bar")

    if not any(e.kind == "cue" and e.bar == 0 for e in score.events):
        first = min((e.line for e in score.events), default=1)
        err("S07", first, "the track needs a cue event at bar 0", "bar")

    # Transition rules.
    changed = changes(activity(score))
    boundaries = {sec.start for sec in score.sections if 0 < sec.start < total}

    cut_bars = set()
    cuts = sorted((e for e in inside if e.kind == "hard_cut"), key=lambda e: e.line)
    for i, e in enumerate(cuts):
        if i >= MAX_HARD_CUTS:
            err("R2b", e.line, f"at most {MAX_HARD_CUTS} hard_cuts per track", "hard_cut")
        if e.bar not in boundaries:
            err("R2c", e.line, f"hard_cut at bar {e.bar} is not on a section boundary", "bar")
        else:
            cut_bars.add(e.bar)

    for sec in score.sections:
        b = sec.start
        if b in boundaries and b not in cut_bars and not has_lead_in(score, b, changed):
            err("R1", sec.line,
                f"section '{sec.name}' starts at bar {b} with no lead-in: needs a ramp (change >= 0.2, >= 2 bars) "
                f"or a morph (>= 8 beats) ending at bar {b}, voices entering/exiting on 2+ bars in "
                f"{max(0, b - STAGED_WINDOW)}-{b} starting by bar {b - 2}, or a hard_cut", "start_bar")

    for t in range(1, total):
        if len(changed[t]) >= 2 and t not in cut_bars and not has_lead_in(score, t, changed):
            line = max(e.line for e in inside if e.kind == "cue" and e.bar == t)
            voices = ", ".join(sorted(changed[t]))
            err("R3", line, f"{voices} change together at bar {t} with no lead-in ending there", "cue")

    window_events = [e.bar for e in inside if e.kind in ("cue",) + RAMPS]
    for sec in score.sections:
        if sec.bars % 4:
            err("R4a", sec.line, f"section length must be a multiple of 4 bars, got {sec.bars}", "bars")
        if sec.bars < 8:
            err("R4b", sec.line, f"section must be at least 8 bars, got {sec.bars}", "bars")
        elif sec.bars > 64:
            err("R4c", sec.line, f"section must be at most 64 bars, got {sec.bars}", "bars")
        elif sec.bars > 32:
            end = sec.start + sec.bars
            for w in range(sec.start, end, WINDOW_BARS):
                we = min(w + WINDOW_BARS, end)
                if not any(w <= x < we for x in window_events):
                    err("R4d", sec.line,
                        f"section over 32 bars needs a cue or macro ramp start in bars {w}-{we - 1}", "bars")

    return out


def check(text):
    """Parse and validate. Returns (Score, diagnostics sorted by line)."""
    score, out = parse(text)
    if not score.empty:
        out += validate(score)
    return score, sorted(out, key=lambda d: (d.line, d.code))
