"""Compile a valid cue score to score.json ("kabl-score/1") and its score.meta.json sidecar."""
import json

from .parse import LANES, Diagnostic
from .validate import activity, check

SCHEMA = "kabl-score/1"
META_SCHEMA = "kabl-score-meta/1"


def load_binding(obj):
    """Check the shape of a parsed binding.json; raise TypeError naming the bad part."""
    if not isinstance(obj, dict):
        raise TypeError("binding must be a JSON object")
    morph = obj.get("morph", {})
    if not isinstance(morph, dict):
        raise TypeError("binding 'morph' must be an object")
    for voice, entry in morph.items():
        if (not isinstance(entry, dict) or not isinstance(entry.get("composite"), str)
                or not isinstance(entry.get("snapshots"), dict)
                or not all(isinstance(v, str) for v in entry["snapshots"].values())):
            raise TypeError(f"binding 'morph.{voice}' must be {{\"composite\": str, \"snapshots\": {{name: str}}}}")
    lanes = obj.get("automation", {})
    if not isinstance(lanes, dict):
        raise TypeError("binding 'automation' must be an object")
    for voice, entry in lanes.items():
        if (not isinstance(entry, dict) or not isinstance(entry.get("module"), str)
                or not set(entry) - {"module"} <= set(LANES)
                or not all(type(entry[k]) is int and 1 <= entry[k] <= 8 for k in set(entry) & set(LANES))):
            raise TypeError(f"binding 'automation.{voice}' must be {{\"module\": str, \"fade\"/\"tone\": macro 1-8}}")
    if lanes and not (obj.get("macro") is None or isinstance(obj["macro"], str)):
        raise TypeError("binding 'macro' must be a module id string or null")
    return morph


def automation(score):
    """One entry per (voice, lane) the score ramps, in roster then lane order. `rest` is the
    first ramp's `from`: the lane holds it until that ramp starts, so a voice that fades in
    from silence does not sound before its fade."""
    first = {}
    for e in sorted(score.events, key=lambda e: (e.bar, e.line)):
        if e.kind in LANES:
            first.setdefault((e.voice, e.kind), e)
    return [{"voice": v, "lane": k, "rest": float(first[v, k].start), "line": first[v, k].line}
            for v in score.roster for k in LANES if (v, k) in first]


def score_meta(score):
    """The score.meta.json dict of a valid parsed score. Needs no binding. `automation` is
    there only when the score has fade or tone ramps."""
    sections = sorted(score.sections, key=lambda x: x.start)
    meta = {
        "schema": META_SCHEMA,
        "roster": list(score.roster),
        "cues": [{"index": c.index, "name": c.name, "voices": list(c.voices)} for c in score.cues.values()],
        "activity": [[v for v in score.roster if v in bar] for bar in activity(score)],
        "sections": [{"name": s.name, "start_bar": s.start, "bars": s.bars, "line": s.line} for s in sections],
        "hard_cuts": [{"bar": e.bar, "reason": e.reason, "line": e.line}
                      for e in score.events if e.kind == "hard_cut"],
        "tempo_bpm": float(score.tempo),
        "first_cue": first_cue(score),
    }
    lanes = automation(score)
    if lanes:
        meta["automation"] = lanes
    return meta


def first_cue(score):
    """Index of the cue launched at bar 0; of several on bar 0 the last in the file, as in activity()."""
    at0 = [e for e in score.events if e.kind == "cue" and e.bar == 0 and e.cue in score.cues]
    return score.cues[max(at0, key=lambda e: e.line).cue].index


def meta_only(text):
    """Return (meta dict, []) or (None, diagnostics): the sidecar compile writes, without a binding."""
    score, diags = check(text)
    if diags:
        return None, diags
    return score_meta(score), []


def compile_score(text, binding):
    """Return (score dict, meta dict, []) or (None, None, diagnostics)."""
    morph = load_binding(binding)
    lanes = binding.get("automation", {})
    score, diags = check(text)
    for e in score.events:
        if e.kind in LANES and e.kind not in lanes.get(e.voice, {}):
            diags.append(Diagnostic("B03", e.line, f"the binding has no {e.kind} lane for voice '{e.voice}'; "
                                                   "compile the patch against this score's meta", "voice"))
        if e.kind == "macro" and lanes and binding.get("macro") is None:
            diags.append(Diagnostic("B03", e.line, f"the patch has no macro module for m{e.macro}", "macro"))
        if e.kind != "morph":
            continue
        if e.voice not in morph:
            diags.append(Diagnostic("B01", e.line, f"voice '{e.voice}' has no morph binding", "voice"))
        elif e.snapshot not in morph[e.voice]["snapshots"]:
            diags.append(Diagnostic("B02", e.line, f"voice '{e.voice}' has no snapshot '{e.snapshot}'", "snapshot"))
    if diags:
        return None, None, sorted(diags, key=lambda d: (d.line, d.code))

    sections = sorted(score.sections, key=lambda x: x.start)
    events = []
    for e in sorted(score.events, key=lambda e: (e.bar, e.line)):
        if e.kind == "cue":
            events.append({"bar": e.bar, "type": "cue", "cue": score.cues[e.cue].index})
        elif e.kind == "macro":
            events.append({"bar": e.bar, "type": "macro", "macro": e.macro, "from": float(e.start),
                           "to": float(e.end), "bars": e.length, "curve": e.curve})
            if lanes:  # the patch then has more than one macro module: name the knobs'
                events[-1]["module"] = binding["macro"]
        elif e.kind in LANES:
            lane = lanes[e.voice]
            events.append({"bar": e.bar, "type": "macro", "macro": lane[e.kind], "module": lane["module"],
                           "from": float(e.start), "to": float(e.end), "bars": e.length, "curve": e.curve})
        elif e.kind == "morph":
            b = morph[e.voice]
            events.append({"bar": e.bar, "type": "morph", "composite": b["composite"],
                           "snapshot": b["snapshots"][e.snapshot], "beats": e.beats})
    out = {
        "schema": SCHEMA,
        "tempo_bpm": float(score.tempo),
        "meter": list(score.meter),
        "total_bars": score.bars,
        "seed": score.seed,
        "sections": [{"name": s.name, "start_bar": s.start, "bars": s.bars} for s in sections],
        "events": events,
    }
    return out, score_meta(score), []


def dumps(obj):
    """Deterministic JSON text: sorted keys, two-space indent, trailing newline."""
    return json.dumps(obj, sort_keys=True, indent=2, ensure_ascii=False) + "\n"
