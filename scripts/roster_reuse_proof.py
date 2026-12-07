#!/usr/bin/env python3
"""Minimal live proof for the instrument-roster fix (2026-08-01, see
memory.md's session checkpoint and src/planner/scheduler.py's
roster_registry docstring): confirms a role reused ACROSS two separate
build_tree() calls (standing in for two sections in a real song_plan.py
run) lands on the identical REAPER track, minted only once, instead of a
fresh track every time.

Deliberately cheap, not a full song: max_depth=1 (forces every child to be
leaf-sized on the one and only decompose() call per section -- no nested
recursion) and only 2 tiny sections. Plans only, same as every other proof
script this session -- no REAPER calls happen here.

Run:
    set -a; source .env; set +a
    .venv/bin/python scripts/roster_reuse_proof.py
"""
from __future__ import annotations

import json
import os
import sys
from pathlib import Path

import anthropic

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))

from planner.node import AcceptanceCriteria, Node, ScopeLink, Split  # noqa: E402
from planner.scheduler import _Counter, build_tree  # noqa: E402

DURATION_S = 8.0
TRACK_START_INDEX = 0
MAX_DEPTH = 1


def build_root(node_id: str, own_purpose: str, spec: str) -> Node:
    return Node(
        node_id=node_id,
        own_purpose=own_purpose,
        spec=spec,
        acceptance_criteria=AcceptanceCriteria(structural_facts={}),
        scope_chain=(
            ScopeLink(level="album", summary="A deaf-composed machine-music record."),
        ),
        body=Split(children=()),
    )


def main() -> int:
    client = anthropic.Anthropic(api_key=os.environ["ANTHROPIC_API_KEY"])

    # Forced baseline role, seeded before section 0 -- same shape
    # song_plan.py builds from arc.json's roster, just hand-constructed
    # here instead of via a real (more expensive) plan_arc() call.
    roster_registry: dict[str, dict] = {
        "kick": {"description": "the song's persistent kick drum", "track_index": None,
                 "last_realization": None},
    }
    track_counter = _Counter(TRACK_START_INDEX)

    root1 = build_root(
        "proof/section_0", "Sparse opening section",
        f"A {DURATION_S:.0f}-second sparse opening (120bpm, 4/4) -- just a "
        "couple of minimal elements, including the song's kick drum.",
    )
    leaves1, _, _, _ = build_tree(
        root1, decompose_client=client, emit_client=client,
        target_section_type="intro", duration_s=DURATION_S,
        track_counter=track_counter, max_depth=MAX_DEPTH,
        roster_registry=roster_registry,
    )

    root2 = build_root(
        "proof/section_1", "A second, slightly denser section",
        f"A {DURATION_S:.0f}-second section (120bpm, 4/4) that continues "
        "from the opening -- the same kick drum keeps going, plus one more element.",
    )
    leaves2, _, _, _ = build_tree(
        root2, decompose_client=client, emit_client=client,
        target_section_type="build", duration_s=DURATION_S,
        track_counter=track_counter, max_depth=MAX_DEPTH,
        roster_registry=roster_registry,
    )

    def describe(leaves: list[Node]) -> None:
        for n in leaves:
            impl = n.body.implementation
            print(f"  {n.node_id}: role={impl.get('roster_role_id')!r} "
                  f"track_index={impl['track_index']} preset={impl['ops'][0]['args']['preset_path']}")

    print(f"=== section 0: {len(leaves1)} leaf(ves) ===")
    describe(leaves1)
    print(f"=== section 1: {len(leaves2)} leaf(ves) ===")
    describe(leaves2)

    print(f"\n=== roster_registry after both sections ===")
    for role_id, entry in roster_registry.items():
        print(f"  {role_id}: track_index={entry['track_index']}, "
              f"last_realization={entry['last_realization']}")

    kick1 = next(n for n in leaves1 if n.body.implementation.get("roster_role_id") == "kick")
    kick2 = next((n for n in leaves2 if n.body.implementation.get("roster_role_id") == "kick"), None)
    print(f"\n=== verdict ===")
    if kick2 is None:
        print("!! section 1 didn't reuse the kick role at all -- can't confirm reuse "
              "(the model chose not to reference it; re-run, or check the prompt).")
    elif kick1.body.implementation["track_index"] == kick2.body.implementation["track_index"]:
        print(f"PASS: kick role reused the SAME track ({kick1.body.implementation['track_index']}) "
              f"across both sections. track_counter.next_index={track_counter.next_index} "
              f"(only advanced once for kick, not twice).")
    else:
        print(f"FAIL: kick role got DIFFERENT tracks "
              f"({kick1.body.implementation['track_index']} vs "
              f"{kick2.body.implementation['track_index']}) -- reuse is broken.")

    out = {
        "roster_registry": roster_registry,
        "section_0_leaves": [n.to_dict() for n in leaves1],
        "section_1_leaves": [n.to_dict() for n in leaves2],
    }
    out_path = ROOT / "state/leaf_proof/roster_reuse_plan.json"
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(json.dumps(out, indent=2, sort_keys=True) + "\n")
    print(f"\nplan written: {out_path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
