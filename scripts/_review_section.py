#!/usr/bin/env python3
"""Ad-hoc helper for the live song-regeneration session: build state for
each leaf in one section from its own SOLO render (state/song_build/
section_<i>_leaf<j>_solo.wav, one per leaf in tree order) plus the
section's combined render (section_<i>_combined.wav), then run
review_leaf per leaf and review_composition across siblings -- same
methodology as every real review in this project (fold_proof.py etc.):
review_leaf/review_composition need each leaf's OWN isolated audio, never
a shared combined-mix render reused across leaves.

Usage:
    RETURN_CHANNEL_CLAP_CHECKPOINT=experiments/exp1/music_audioset_epoch_15_esc_90.14.pt \\
    .venv/bin/python scripts/_review_section.py <section_index> '{"node_id": "track name", ...}'
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))

from planner import review  # noqa: E402
from planner.node import AcceptanceCriteria  # noqa: E402
from return_channel import state  # noqa: E402

PROJECT = ROOT / "state/scratch/session.rpp"
PLAN_PATH = ROOT / "state/song_plan/song_plan.json"
LIBRARY_PATH = ROOT / "reference_library.json"


def leaves_for_section(plan: dict, section_idx: int):
    nodes = {n["node_id"]: n for n in plan["nodes"]}
    root_id = plan["section_root_ids"][section_idx]
    root = nodes[root_id]
    out = []

    def walk(node_id):
        n = nodes[node_id]
        if n["body"]["kind"] == "leaf":
            out.append(n)
        else:
            for c in n["body"]["children"]:
                walk(c)

    walk(root_id)
    return root, out


def main() -> int:
    section_idx = int(sys.argv[1])
    track_names = json.loads(sys.argv[2]) if len(sys.argv) > 2 else {}
    plan = json.loads(PLAN_PATH.read_text())
    library = json.loads(LIBRARY_PATH.read_text())
    root, leaves = leaves_for_section(plan, section_idx)

    print(f"=== section {section_idx}: {root['own_purpose'][:60]} "
          f"({len(leaves)} leaves) ===")

    start = root["timeline_start_s"] or 0.0
    end = start + root["duration_s"]

    sibling_states = {}
    for j, leaf in enumerate(leaves):
        solo_wav = ROOT / f"state/song_build/section_{section_idx}_leaf{j}_solo.wav"
        tname = track_names.get(leaf["node_id"])
        st = state.build(PROJECT, solo_wav,
                          region={"name": leaf["node_id"], "start": start, "end": end},
                          track=tname, embedding=True)
        ac = AcceptanceCriteria.from_dict(leaf["acceptance_criteria"])
        node_stub = type("N", (), {"acceptance_criteria": ac})()
        rs, score = review.review_leaf(node_stub, st, library)
        sibling_states[leaf["node_id"]] = st
        print(f"  leaf {j} {leaf['node_id']} ({tname}): {rs.status.value} "
              f"measured_dist={score['measured'].get('distance')} "
              f"embed_dist={score['embedding'].get('distance')} "
              f"reasons={rs.reasons}")

    combined_wav = ROOT / f"state/song_build/section_{section_idx}_combined.wav"
    combined_state = None
    if combined_wav.exists():
        combined_state = state.build(PROJECT, combined_wav,
                                      region={"name": f"section_{section_idx}", "start": start, "end": end},
                                      embedding=False)

    comp = review.review_composition(sibling_states, combined_state=combined_state)
    print(f"composition: {comp.status.value} reasons={comp.reasons} metrics={comp.metrics}")


if __name__ == "__main__":
    raise SystemExit(main())
