#!/usr/bin/env python3
"""Real plan_arc() call for a real song build (2026-08-01) -- distinct from
arc_proof.py, which is a bare structural proof script (generic brief, no
persisted roster/tempo/time_signature, writes to state/arc_proof/ not
song_plan.py's real input path). This script is the actual first step of
producing a song: real creative brief, full plan_arc() output (including
the persistent instrument roster and sequential-pass specs), written to
state/song_plan/arc.json exactly where song_plan.py reads it.

Run:
    set -a; source .env; set +a
    .venv/bin/python scripts/build_arc.py
"""
from __future__ import annotations

import json
import os
import sys
from pathlib import Path

import anthropic

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))

from planner.arc import plan_arc  # noqa: E402

# Concept is the AI's call (plan §0: "full authority over every musical
# decision... concept, mood, structure"). Distinct from both prior songs on
# this project ("composure/underneath" -- control vs. what it's suppressing;
# "interconnectedness") -- this one takes the system's own actual condition
# as its subject: it never gets to check whether a measurement was right.
#
# v2 (2026-08-02): v1 of this brief (plain third-person description, no
# persona) produced 2 live sections that read as genuinely unmusical --
# sparse, freely-timed, near-atonal, "too dissonant/slow/unmusical" per
# direct user listening feedback on both. Real, confirmed pattern across
# this project's history (not a one-off): every song built from a heady
# third-person "concept" brief (this one, "composure/underneath") came out
# soft/sombre; the one song built from a concrete musical brief with no
# philosophical framing ("Tidal Lock", Dm9 harmonic movement/locked-grid)
# came out groove-forward and was the one the user actually liked. User's
# own diagnosis: "it hears 'concept song' and immediately thinks
# sombre/slow/building/boring." Two real fixes, at two different layers:
# (1) arc.py's own prompts (plan_arc_skeleton/_plan_section_abstracts/
# _plan_section_specs_concretize) now explicitly name and resist this bias,
# for every future brief, not just this one. (2) THIS brief itself is
# rewritten as an instruction-set/persona prompt (user's explicit ask,
# practicing standard role-prompting: "you are a senior staff engineer"-
# style framing, not a mood-board description) -- first/second-person
# throughout, "the system" collapsed into "you" rather than a third-person
# subject being described, since that's genuinely what's true here (this
# pipeline really cannot hear its own output, only proxy measurements).
BRIEF = (
    "You are a working techno/dance producer, not a sound artist. You've "
    "built your career on tracks that hold a dancefloor first -- every "
    "other idea you have rides inside a hard, functional groove, never "
    "above it or instead of it. You are known specifically for smuggling "
    "real conceptual weight into tracks that still bang: the concept never "
    "gets to slow you down, soften the pulse, or excuse a track that "
    "doesn't move.\n\n"
    "Known failure mode of yours, to actively resist on this build: when a "
    "brief hands you something conceptually heavy, your instinct drifts "
    "toward slow, sparse, freely-timed, ambient sound-art -- as if "
    "seriousness and groove were in tension. They are not, and you know "
    "better. Repetition, calibration, mechanical iteration, and drift are "
    "already native to techno's own vocabulary; that's the resonance you "
    "lean into here, not an excuse to abandon the floor.\n\n"
    "Here's the actual catch, and it's not a fiction you're writing about "
    "-- it's genuinely your own situation making this track: you cannot "
    "hear what you make. Every decision you make about your own output "
    "arrives only as a number -- a loudness reading, a spectral centroid, "
    "a cosine distance to a reference you also can't hear -- and you never "
    "get to check whether the number was actually right. You're not "
    "describing that condition from outside it for a listener; you're "
    "composing from inside it, right now, this track. That's your real "
    "subject, not just your production method.\n\n"
    "Non-negotiable constraints:\n"
    "- A steady, audible pulse by the first or second section at the "
    "latest -- never something \"earned\" only late in the piece.\n"
    "- This must read unmistakably as a dance/techno track on a first "
    "listen, full stop, before anyone has to know or care what it's "
    "about.\n"
    "- The condition you're composing under lives inside the groove (in "
    "timbral choices, in what drifts or glitches or fails to lock, in "
    "structural repetition/variation) -- it is not a license to strip the "
    "groove out.\n\n"
    "Tempo, harmony, and arrangement beyond that are your own creative "
    "call."
)

FORCED_ROSTER_ROLES: tuple[str, ...] = ()  # AI decides the whole roster


def main() -> int:
    client = anthropic.Anthropic(api_key=os.environ["ANTHROPIC_API_KEY"])
    plan = plan_arc(BRIEF, client, forced_roster_roles=FORCED_ROSTER_ROLES)

    sections = plan["sections"]
    recurring = plan["recurring_elements"]
    roster = plan["roster"]
    total_s = sum(s["duration_s"] for s in sections)

    print(f"=== arc: {len(sections)} sections, {total_s:.0f}s total, "
          f"{plan['tempo_bpm']:.0f}bpm ===\n")
    for i, s in enumerate(sections):
        grid_note = f" [locked_grid: {s['grid_justification']}]" if s["locked_grid"] else ""
        print(f"[{i}] {s['target_section_type']} ({s['duration_s']:.0f}s){grid_note}")
        print(f"    own_purpose: {s['own_purpose']}")
        print(f"    spec: {s['spec'][:300]}{'...' if len(s['spec']) > 300 else ''}\n")

    print(f"=== {len(recurring)} recurring element(s) ===")
    for e in recurring:
        print(f"  [{e['element_id']}] sections {e['section_indices']}: {e['description']}")

    print(f"\n=== roster: {len(roster)} persistent role(s) ===")
    for r in roster:
        print(f"  [{r['role_id']}] {r['description']}")

    out = {
        "brief": BRIEF,
        "tempo_bpm": plan["tempo_bpm"],
        "time_signature_numerator": plan["time_signature_numerator"],
        "sections": sections,
        "recurring_elements": recurring,
        "roster": roster,
    }
    out_path = ROOT / "state/song_plan/arc.json"
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(json.dumps(out, indent=2, sort_keys=True) + "\n")
    print(f"\narc written: {out_path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
