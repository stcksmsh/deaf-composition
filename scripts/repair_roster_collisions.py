#!/usr/bin/env python3
"""One-time mechanical repair (2026-08-01) for a real bug found on the
first song planned with the instrument roster: src/planner/scheduler.py
let simultaneous leaves within one section share a roster_role_id/track
before the reusable_roles + claimed_this_section fix landed (see that
commit's message for the full diagnosis -- there were actually two
distinct collision shapes: same-section role reuse of a brand-new role,
and same-section reuse of a role already legitimately established in an
EARLIER section). This song's song_plan.json was already planned under
the buggy code -- re-running scripts/song_plan.py from scratch would just
pay for all 7 sections' decompose/emit calls again. Since the actual
creative content (which leaf plays what) is already correct and paid for,
and the ONLY thing wrong is which physical track a colliding leaf's ops
point at, this repairs it mechanically, in Python, no LLM calls: replays
the exact same reusable-roles + claimed_this_section logic scheduler.py
now enforces, over the ALREADY-DECIDED tree (walking children in the same
depth-first order build_tree() used), and reassigns a brand-new
track_index (never colliding with anything already in use anywhere in the
song) to every leaf that scheduler.py's old bug let collide.

Usage:
    .venv/bin/python scripts/repair_roster_collisions.py
"""
from __future__ import annotations

import json
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
PLAN_PATH = ROOT / "state/song_plan/song_plan.json"


def _leaves_in_order(nodes: dict, root_id: str) -> list[dict]:
    out = []

    def walk(node_id: str) -> None:
        n = nodes[node_id]
        if n["body"]["kind"] == "leaf":
            out.append(n)
        else:
            for c in n["body"]["children"]:
                walk(c)

    walk(root_id)
    return out


def _retarget_track(leaf: dict, new_track: int) -> None:
    leaf["body"]["implementation"]["track_index"] = new_track
    for op in leaf["body"]["implementation"].get("ops", []):
        if "track_index" in op["args"]:
            op["args"]["track_index"] = new_track


def main() -> int:
    plan = json.loads(PLAN_PATH.read_text())
    nodes = {n["node_id"]: n for n in plan["nodes"]}

    all_track_indices = [
        n["body"]["implementation"]["track_index"]
        for n in plan["nodes"] if n["body"]["kind"] == "leaf"
    ]
    next_new_track = max(all_track_indices) + 1

    registry: dict[str, int] = {}  # role_id -> canonical track_index
    repairs = []

    for section_idx, root_id in enumerate(plan["section_root_ids"]):
        reusable_before_section = set(registry.keys())
        claimed_this_section: set[str] = set()

        for leaf in _leaves_in_order(nodes, root_id):
            role_id = leaf["body"]["implementation"].get("roster_role_id")
            current_track = leaf["body"]["implementation"]["track_index"]

            # Unconditional collision check FIRST: a role already claimed
            # by ANY other leaf earlier in this same section -- whether
            # that earlier claim was a genuine cross-section reuse or a
            # brand-new mint -- can never be shared by a second, since
            # every leaf in one section is simultaneous by construction.
            if role_id in claimed_this_section:
                new_track = next_new_track
                next_new_track += 1
                _retarget_track(leaf, new_track)
                repairs.append({
                    "section": section_idx, "node_id": leaf["node_id"],
                    "role_id": role_id, "old_track": current_track, "new_track": new_track,
                })
                continue
            if role_id in reusable_before_section and role_id in registry:
                claimed_this_section.add(role_id)
                continue
            registry[role_id] = current_track
            claimed_this_section.add(role_id)

    if not repairs:
        print("No collisions found -- nothing to repair.")
        return 0

    print(f"=== {len(repairs)} leaf(ves) repaired ===")
    for r in repairs:
        print(f"  section {r['section']} {r['node_id']} ({r['role_id']!r}): "
              f"track {r['old_track']} -> {r['new_track']}")

    PLAN_PATH.write_text(json.dumps(plan, indent=2, sort_keys=True) + "\n")
    print(f"\nrepaired plan written: {PLAN_PATH}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
