#!/usr/bin/env python3
"""The escalation-gate fix's human-facing tool (2026-08-01): turns "a human
listened to an escalated leaf and made a call" into a real, durable action
on state/song_build/escalations.json and (for `regen`) a real re-emission
against the live REAPER project -- reusing execute_section_direct.py's own
SectionExecutor and src/planner/pipeline.run_leaf_cycle rather than a
separate one-off re-emit path. src/planner/signoff.py's check_ready() (the
gate scripts/apply_gain_staging.py enforces) treats any escalation entry
with no `resolved` field as an unresolved gap -- this script is the only
thing that sets that field.

Usage:
    .venv/bin/python scripts/resolve_escalation.py list [section_idx]
    .venv/bin/python scripts/resolve_escalation.py accept <node_id>
    set -a; source .env; set +a
    .venv/bin/python scripts/resolve_escalation.py regen <node_id> "<feedback>"
"""
from __future__ import annotations

import json
import os
import re
import sys
from pathlib import Path

import anthropic

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))
sys.path.insert(0, str(ROOT / "src"))

import execute_section_direct as esd  # noqa: E402
from surge_bridge_client import call  # noqa: E402

from planner import escalation, pipeline  # noqa: E402
from planner.node import Node  # noqa: E402
from return_channel import reference  # noqa: E402

ESCALATIONS_PATH = esd.ESCALATIONS_PATH
PLAN_PATH = esd.PLAN_PATH


def _load_escalations() -> list[dict]:
    return json.loads(ESCALATIONS_PATH.read_text()) if ESCALATIONS_PATH.is_file() else []


def _save_escalations(entries: list[dict]) -> None:
    ESCALATIONS_PATH.write_text(json.dumps(entries, indent=2, sort_keys=True) + "\n")


def _section_index_from_node_id(node_id: str) -> int:
    m = re.search(r"section_(\d+)", node_id)
    if not m:
        raise ValueError(f"can't find a section index in node_id {node_id!r}")
    return int(m.group(1))


def cmd_list(section_idx: int | None) -> int:
    entries = _load_escalations()
    if section_idx is not None:
        entries = [e for e in entries if e.get("section_index") == section_idx]
    unresolved = [e for e in entries if not e.get("resolved")]
    if not unresolved:
        print("no unresolved escalations" + (f" in section {section_idx}" if section_idx is not None else ""))
        return 0
    for e in unresolved:
        print(f"[section {e.get('section_index')}] {e['node_id']}")
        print(f"    purpose: {e.get('own_purpose', '')[:80]}")
        for r in e.get("reasons", []):
            print(f"    !! {r}")
        print(f"    wav: {e.get('wav_path')}")
    return 0


def cmd_accept(node_id: str) -> int:
    entries = _load_escalations()
    matched = [e for e in entries if e["node_id"] == node_id and not e.get("resolved")]
    if not matched:
        print(f"no unresolved escalation found for {node_id!r}")
        return 1
    for e in matched:
        e["resolved"] = "accepted"
    _save_escalations(entries)
    print(f"{node_id}: marked accepted ({len(matched)} entr{'y' if len(matched) == 1 else 'ies'})")
    return 0


def cmd_regen(node_id: str, feedback: str) -> int:
    plan = json.loads(PLAN_PATH.read_text())
    esd.TEMPO = plan.get("tempo_bpm", 120.0)
    section_idx = _section_index_from_node_id(node_id)
    root, leaves = esd.leaves_for_section(plan, section_idx)
    leaves = sorted(leaves, key=lambda l: l["body"]["implementation"]["track_index"])
    try:
        leaf_ordinal = next(i for i, l in enumerate(leaves) if l["node_id"] == node_id)
    except StopIteration:
        raise KeyError(f"{node_id!r} not found in section {section_idx}")
    leaf = leaves[leaf_ordinal]

    start_s = root["timeline_start_s"] or 0.0
    end_s = start_s + root["duration_s"]

    library = reference.load_library(esd.LIBRARY_PATH)
    client = anthropic.Anthropic(api_key=os.environ["ANTHROPIC_API_KEY"])
    executor = esd.SectionExecutor(start_s, end_s, esd.TEMPO)
    executor.mark_track_built(leaf["body"]["implementation"]["track_index"])

    node = Node.from_dict(leaf)
    print(f"regenerating {node_id} with feedback: {feedback!r}")
    result = pipeline.run_leaf_cycle(
        node, client, executor, library,
        max_attempts=escalation.DEFAULT_MAX_ATTEMPTS,
        human_feedback=feedback,
        duration_s=root["duration_s"], tempo_bpm=esd.TEMPO,
        time_signature_numerator=plan.get("time_signature_numerator", 4),
    )

    # Write the new implementation back into the plan (same node dict
    # execute_section_direct.py mutates in place).
    for n in plan["nodes"]:
        if n["node_id"] == node_id:
            n["body"]["implementation"] = node.body.implementation
            break
    PLAN_PATH.write_text(json.dumps(plan, indent=2, sort_keys=True) + "\n")

    esd.BUILD_DIR.mkdir(parents=True, exist_ok=True)
    track_index = leaf["body"]["implementation"]["track_index"]
    call("SetMediaTrackInfo_Value", [track_index, "I_SOLO", 1])
    solo_wav = esd.BUILD_DIR / f"section_{section_idx}_leaf{leaf_ordinal}_solo.wav"
    call("RenderProject", [str(solo_wav), start_s, end_s, 2, True])
    call("SetMediaTrackInfo_Value", [track_index, "I_SOLO", 0])
    combined_wav = esd.BUILD_DIR / f"section_{section_idx}_combined.wav"
    call("RenderProject", [str(combined_wav), start_s, end_s, 2, True])
    call("Main_SaveProject", [0, False])

    entries = _load_escalations()
    for e in entries:
        if e["node_id"] == node_id and not e.get("resolved"):
            e["resolved"] = "regenerated"
    if result.escalated:
        payload = dict(result.escalation_payload or {})
        payload["wav_path"] = str(solo_wav)
        payload["section_index"] = section_idx
        payload["regenerated_from_feedback"] = feedback
        entries.append(payload)
        _save_escalations(entries)
        print(f"{node_id}: STILL escalated after regen -- {'; '.join(result.review.reasons if result.review else [])}")
        print(f"    solo render: {solo_wav}")
        return 1

    _save_escalations(entries)
    print(f"{node_id}: regen PASSED after {result.attempts} attempt(s)")
    print(f"    solo render: {solo_wav}")
    return 0


def main() -> int:
    if len(sys.argv) < 2:
        print(__doc__)
        return 1
    action = sys.argv[1]
    if action == "list":
        section_idx = int(sys.argv[2]) if len(sys.argv) > 2 else None
        return cmd_list(section_idx)
    if action == "accept":
        return cmd_accept(sys.argv[2])
    if action == "regen":
        return cmd_regen(sys.argv[2], sys.argv[3])
    print(f"unknown action {action!r}")
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
