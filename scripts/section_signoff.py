#!/usr/bin/env python3
"""The section-level half of the escalation-gate fix (2026-08-01):
resolve_escalation.py handles one leaf at a time; this is the per-section
checkpoint -- listen to a section's combined render, then either sign off
on it (recorded durably in song_plan.json, checked by
src/planner/signoff.py's check_ready()) or ask for the whole section to be
redone with a real note.

`regen-section` deliberately does NOT re-run decompose() to pick new
instrumentation/structure -- every leaf in the section keeps its existing
track_index and role, just gets re-emitted with the human's feedback
folded in via pipeline.run_leaf_cycle's human_feedback param (same
mechanism resolve_escalation.py's `regen` uses for one leaf). Real scope
limit, not laziness: track indices are allocated once, sequentially,
across the WHOLE song by song_plan.py's shared counter -- letting one
section's decompose produce a different number of leaves would desync
every later section's already-built tracks. Structural re-decomposition
of an already-built section is a bigger, separate change (renumbering
every subsequent section) that isn't part of this gate.

Usage:
    .venv/bin/python scripts/section_signoff.py status
    .venv/bin/python scripts/section_signoff.py approve <section_idx>
    set -a; source .env; set +a
    .venv/bin/python scripts/section_signoff.py regen-section <section_idx> "<feedback>"
"""
from __future__ import annotations

import json
import os
import sys
from pathlib import Path

import anthropic

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))
sys.path.insert(0, str(ROOT / "src"))

import execute_section_direct as esd  # noqa: E402
from surge_bridge_client import call  # noqa: E402

from planner import escalation, pipeline, signoff  # noqa: E402
from planner.node import Node  # noqa: E402
from return_channel import reference  # noqa: E402

PLAN_PATH = esd.PLAN_PATH
ESCALATIONS_PATH = esd.ESCALATIONS_PATH


def _load_escalations() -> list[dict]:
    return json.loads(ESCALATIONS_PATH.read_text()) if ESCALATIONS_PATH.is_file() else []


def _save_escalations(entries: list[dict]) -> None:
    ESCALATIONS_PATH.write_text(json.dumps(entries, indent=2, sort_keys=True) + "\n")


def _save_plan(plan: dict) -> None:
    PLAN_PATH.write_text(json.dumps(plan, indent=2, sort_keys=True) + "\n")


def cmd_status() -> int:
    plan = json.loads(PLAN_PATH.read_text())
    entries = _load_escalations()
    signoff_map = plan.get("human_signoff", {})
    n_sections = len(plan["section_root_ids"])
    for i in range(n_sections):
        unresolved = [e for e in entries if e.get("section_index") == i and not e.get("resolved")]
        signed = signoff_map.get(str(i), False)
        print(f"section {i}: {'SIGNED OFF' if signed else 'not signed off'}, "
              f"{len(unresolved)} unresolved escalation(s)")
    ready, problems = signoff.check_ready(plan, entries)
    print()
    print("READY for gain-staging/mastering" if ready else "NOT ready:")
    for p in problems:
        print(f"  - {p}")
    return 0 if ready else 1


def cmd_approve(section_idx: int) -> int:
    plan = json.loads(PLAN_PATH.read_text())
    entries = _load_escalations()
    unresolved = [e for e in entries if e.get("section_index") == section_idx and not e.get("resolved")]
    if unresolved:
        print(f"section {section_idx}: cannot approve, {len(unresolved)} unresolved escalation(s):")
        for e in unresolved:
            print(f"  - {e['node_id']}: {'; '.join(e.get('reasons', []))}")
        return 1
    plan.setdefault("human_signoff", {})[str(section_idx)] = True
    _save_plan(plan)
    print(f"section {section_idx}: signed off")
    return 0


def cmd_regen_section(section_idx: int, feedback: str) -> int:
    plan = json.loads(PLAN_PATH.read_text())
    esd.TEMPO = plan.get("tempo_bpm", 120.0)
    root, leaves = esd.leaves_for_section(plan, section_idx)
    leaves = sorted(leaves, key=lambda l: l["body"]["implementation"]["track_index"])
    start_s = root["timeline_start_s"] or 0.0
    end_s = start_s + root["duration_s"]

    library = reference.load_library(esd.LIBRARY_PATH)
    client = anthropic.Anthropic(api_key=os.environ["ANTHROPIC_API_KEY"])
    executor = esd.SectionExecutor(start_s, end_s, esd.TEMPO)
    for leaf in leaves:
        executor.mark_track_built(leaf["body"]["implementation"]["track_index"])

    still_escalated = []
    for i, leaf in enumerate(leaves):
        node = Node.from_dict(leaf)
        print(f"  regenerating {node.node_id} ({i + 1}/{len(leaves)})...")
        result = pipeline.run_leaf_cycle(
            node, client, executor, library,
            max_attempts=escalation.DEFAULT_MAX_ATTEMPTS,
            human_feedback=f"A human listened to the whole section and asked for this "
                            f"change: {feedback!r}. Apply it as it concretely applies to "
                            f"YOUR part specifically -- don't ignore it just because your "
                            f"own part wasn't named directly.",
        )
        for n in plan["nodes"]:
            if n["node_id"] == leaf["node_id"]:
                n["body"]["implementation"] = node.body.implementation
                break
        if result.escalated:
            still_escalated.append((leaf["node_id"], result))
        print(f"    {'ESCALATED' if result.escalated else 'OK'} after {result.attempts} attempt(s)")

    _save_plan(plan)

    esd.BUILD_DIR.mkdir(parents=True, exist_ok=True)
    for i, leaf in enumerate(leaves):
        track_index = leaf["body"]["implementation"]["track_index"]
        call("SetMediaTrackInfo_Value", [track_index, "I_SOLO", 1])
        solo_wav = esd.BUILD_DIR / f"section_{section_idx}_leaf{i}_solo.wav"
        call("RenderProject", [str(solo_wav), start_s, end_s, 2, True])
        call("SetMediaTrackInfo_Value", [track_index, "I_SOLO", 0])
    combined_wav = esd.BUILD_DIR / f"section_{section_idx}_combined.wav"
    call("RenderProject", [str(combined_wav), start_s, end_s, 2, True])
    call("Main_SaveProject", [0, False])

    # A section-wide regen supersedes every escalation this section had
    # before it, resolved or not -- the leaf that generated them may have
    # just been rebuilt from scratch.
    entries = _load_escalations()
    for e in entries:
        if e.get("section_index") == section_idx and not e.get("resolved"):
            e["resolved"] = "superseded_by_section_regen"
    for node_id, result in still_escalated:
        payload = dict(result.escalation_payload or {})
        payload["section_index"] = section_idx
        payload["regenerated_from_feedback"] = feedback
        entries.append(payload)
    _save_escalations(entries)

    plan.setdefault("human_signoff", {})[str(section_idx)] = False
    _save_plan(plan)

    print(f"\nsection {section_idx}: regen done, {len(still_escalated)}/{len(leaves)} "
          f"still escalated. Sign-off cleared -- listen again before approving.")
    return 1 if still_escalated else 0


def main() -> int:
    if len(sys.argv) < 2:
        print(__doc__)
        return 1
    action = sys.argv[1]
    if action == "status":
        return cmd_status()
    if action == "approve":
        return cmd_approve(int(sys.argv[2]))
    if action == "regen-section":
        return cmd_regen_section(int(sys.argv[2]), sys.argv[3])
    print(f"unknown action {action!r}")
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
