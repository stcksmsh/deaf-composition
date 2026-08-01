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
BRIEF = (
    "A deaf-composed machine-music track. The system making this cannot "
    "hear what it makes -- every decision it makes about its own output "
    "arrives only as a number: a loudness reading, a spectral centroid, a "
    "cosine distance to a reference it also can't hear. It never gets to "
    "check whether the number was actually right. Build a piece that takes "
    "that condition as its real subject, not just its production method -- "
    "what does music sound like when every choice is made on trust in a "
    "proxy for the real thing, never on the real thing itself? Tempo, "
    "structure, harmony, arrangement, and everything else below are "
    "genuinely your own creative call -- make a piece that could only have "
    "been made this way, not one that merely tolerates the constraint."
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
