#!/usr/bin/env python3
"""Direct-bridge section executor for the live song build.

Built mid-session after the per-tool-call MCP approach proved too slow and
token-expensive (every add_midi_notes_batch call echoed a per-note "ok":true,
every apply_surge_preset cost a ~2min round-trip tied to a full conversation
turn). This script drives the SAME underlying REAPER bridge the MCP tools use
-- via scripts/surge_bridge_client.py's call() (already proven, built earlier
this session for bridge functions without an MCP wrapper) -- directly from one
Python process. The twelvetake-reaper-mcp tool functions are themselves thin
wrappers over this exact bridge protocol (confirmed by reading
reaper_mcp_server.py directly), so this reuses their exact func/arg mappings,
not a reinvention.

2026-07-31 rewrite: every leaf used to be built once, unconditionally, from
whatever scheduler.py's plan-time emit_leaf_implementation() first guessed --
no leaf was ever actually checked against the real reference library
(src/planner/review.py's review_leaf, src/planner/pipeline.py's run_leaf_cycle)
before this. That's the real cause of a whole prior song coming back
"screechy"/"too high"/"unmastered" in several sections: the reference-grounded
quality gate existed in the codebase (thresholds already set at leaf creation,
scheduler.py:221-224) but nothing in the actual execution path ever rendered
a leaf and scored it. This script is now an Executor (src/planner/pipeline.py)
and routes every leaf through pipeline.run_leaf_cycle(): apply the plan's
first-draft ops, render+score against reference_library.json, and on FAIL
re-emit with feedback and rebuild the SAME track in place (reusing
reapply_reemitted_leaves.py's delete-item-and-reapply pattern, already proven
live) for up to escalation.DEFAULT_MAX_ATTEMPTS rounds before giving up and
flagging the leaf for a human listen instead of shipping it silently.

One script run = one whole section: insert tracks, run each leaf through the
review/retry cycle, save, render (combined + one solo pass per leaf), and a
lightweight review_composition pass (measured audio only, no CLAP) -- then
prints ONE compact summary instead of narrating every step.

Usage:
    set -a; source .env; set +a
    .venv/bin/python scripts/execute_section_direct.py <section_index> [track_start_index]
"""
from __future__ import annotations

import json
import os
import sys
import time
from pathlib import Path

import anthropic

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))
sys.path.insert(0, str(ROOT / "src"))

from apply_surge_preset import STATE_DEPENDENT_ENUM_CTRLTYPES  # noqa: E402
from apply_surge_preset_live import apply_preset, apply_overrides, probe_enum_size  # noqa: E402
from surge_bridge_client import call  # noqa: E402
from surge_normalize import load_map, normalize  # noqa: E402

from planner import escalation, pipeline, review  # noqa: E402
from planner.node import Node  # noqa: E402
from planner.preset_attack import AttackMeasurement, measure_attack_time  # noqa: E402
from return_channel import analyze, reference, state as state_mod  # noqa: E402

PLAN_PATH = ROOT / "state/song_plan/song_plan.json"
PROJECT_PATH = ROOT / "state/scratch/session.rpp"
BUILD_DIR = ROOT / "state/song_build"
LIBRARY_PATH = ROOT / "reference_library.json"
# Song-level (not per-section) durable record of every leaf that escalated --
# plan §7.4: "escalation surfaces the rendered stem + the measurements + the
# specific conflict... the human rules or kicks it back." Before this, an
# escalated leaf just got printed to a scrollback that's gone the moment the
# terminal closes, and the section build moved on with that leaf's LAST
# (failing) attempt still sitting in the mix -- nothing forced a human ear on
# it before mastering. Appended to across however many execute_section_direct.py
# runs one song build takes, so the whole song's escalations surface together
# at the end (matching plan §7.4's "surface at song boundaries" default).
ESCALATIONS_PATH = ROOT / "state/song_build/escalations.json"
# Was a hardcoded 120.0 -- now read from the plan itself at runtime (set in
# main(), see the `global TEMPO` there) now that tempo is a real per-song
# creative decision (2026-07-29) instead of a fixed pipeline assumption.
# Kept as a module-level default so beats_to_seconds() still works if
# anything imports this module without going through main().
TEMPO = 120.0

_ENUM_SIZES = json.loads((ROOT / "scripts/surge_enum_sizes.json").read_text())
_PARAM_MAP_BY_NAME: dict | None = None

TEST_NOTE_BEATS = 8.0  # see scripts/check_preset_attack.py -- deliberately
                        # long regardless of the candidate note length being
                        # validated, so the measured plateau is the preset's
                        # real one, not a truncated-window artifact.


def _param_map_by_name() -> dict:
    """Lazy, cached -- same lookup apply_overrides() already does per-call;
    loaded once here since a section can automate many leaves' params."""
    global _PARAM_MAP_BY_NAME
    if _PARAM_MAP_BY_NAME is None:
        _PARAM_MAP_BY_NAME = {e["name"]: e for e in load_map()}
    return _PARAM_MAP_BY_NAME


def _surge_param_normalized(track_index: int, fx_index: int, param_name: str, raw_value: float) -> tuple[int, float]:
    """Resolves a Surge param name to (REAPER param index, normalized [0,1]
    value) -- the exact same resolve+normalize logic apply_overrides() uses
    for a static override, reused here for an automation point instead of a
    one-shot SetParam."""
    entry = _param_map_by_name()[param_name]
    if entry.get("max") is None:
        ctrltype = entry["ctrltype"]
        if ctrltype in STATE_DEPENDENT_ENUM_CTRLTYPES:
            n = probe_enum_size(track_index, fx_index, entry["index"])
        else:
            n = _ENUM_SIZES[ctrltype]["n"]
        return entry["index"], normalize(entry, raw_value, enum_max=n - 1)
    return entry["index"], normalize(entry, raw_value)


def beats_to_seconds(beats: float) -> float:
    return beats / TEMPO * 60.0


def leaves_for_section(plan: dict, section_idx: int):
    nodes = {n["node_id"]: n for n in plan["nodes"]}
    root = nodes[plan["section_root_ids"][section_idx]]
    out = []

    def walk(node_id):
        n = nodes[node_id]
        if n["body"]["kind"] == "leaf":
            out.append(n)
        else:
            for c in n["body"]["children"]:
                walk(c)

    walk(plan["section_root_ids"][section_idx])
    return root, out


def _delete_existing_items(track_index: int) -> None:
    """Clears whatever's on a track before rebuilding it in place -- same
    pattern as reapply_reemitted_leaves.py's proven-live retry path."""
    while True:
        r = call("GetTrackMediaItem", [track_index, 0])
        if not r.get("ok") or not r.get("ret"):
            break
        d = call("DeleteTrackMediaItem", [track_index, 0])
        if not d.get("ok"):
            raise RuntimeError(f"DeleteTrackMediaItem failed for track {track_index}: {d}")


def _apply_ops(ops: list[dict], track_index: int, timeline_start_s: float, *,
               fresh_track: bool, track_name: str | None = None) -> None:
    """Realizes one leaf's ops against a REAPER track -- inserts+names the
    track and adds Surge XT the first time (fresh_track=True); on a retry
    the track/FX already exist, so this only clears the old item and
    reapplies the preset/notes/automation in place (apply_preset reloads
    the FULL patch state, so re-applying is safe even after a prior
    attempt's overrides)."""
    preset_op = next(op for op in ops if op["tool"] == "apply_surge_preset")
    item_op = next(op for op in ops if op["tool"] == "create_midi_item")
    notes_op = next(op for op in ops if op["tool"] == "add_midi_notes_batch")
    fx_index = preset_op["args"].get("fx_index", 0)

    if fresh_track:
        r = call("InsertTrackAtIndex", [track_index, True])
        if not r.get("ok"):
            raise RuntimeError(f"InsertTrackAtIndex failed for track {track_index}: {r}")
        if track_name:
            call("GetSetMediaTrackInfo_String", [track_index, "P_NAME", track_name, True])
        r = call("TrackFX_AddByName", [track_index, "Surge XT", False, -1])
        if not r.get("ok"):
            raise RuntimeError(f"TrackFX_AddByName failed for track {track_index}: {r}")
    else:
        _delete_existing_items(track_index)

    preset_path = preset_op["args"]["preset_path"]
    full_fxp = f"/usr/share/surge-xt/patches_factory/{preset_path}"
    apply_preset(full_fxp, track_index, fx_index)
    overrides = preset_op["args"].get("overrides") or {}
    if overrides:
        apply_overrides(track_index, fx_index, overrides)

    position = timeline_start_s + item_op["args"]["position"]
    length = item_op["args"]["length"]
    r = call("CreateMIDIItem", [track_index, position, position + length])
    if not r.get("ok"):
        raise RuntimeError(f"CreateMIDIItem failed for track {track_index}: {r}")
    item_index = 0

    for note in notes_op["args"]["notes"]:
        start_s = beats_to_seconds(note.get("start_beat", 0))
        length_s = beats_to_seconds(note.get("length_beats", 1.0))
        call("InsertMIDINote", [track_index, item_index, note.get("pitch", 60),
                                 start_s, start_s + length_s, note.get("velocity", 100),
                                 note.get("channel", 0)])

    for op in ops[3:]:
        if op["tool"] == "automate_track_envelope":
            args = op["args"]
            env_track, env_name = args["track_index"], args["envelope_name"]
            r = call("GetTrackEnvelopeByName", [env_track, env_name])
            if not r.get("ok") or not r.get("ret"):
                # Real, always-present Volume/Pan/Width envelope returns nil
                # for GetTrackEnvelopeByName until made visible once, same as
                # a human right-clicking the track. Volume/Pan have classic
                # selection-scoped "toggle visible" actions; Width does NOT
                # (confirmed against REAPER's own action list -- 40408 is
                # actually "Toggle track pre-FX volume envelope visible", not
                # Width at all -- the old "action IDs are sequential"
                # assumption here was simply wrong, dead code until a real
                # leaf finally used Width automation live and crashed the
                # section). Width's only default action ("Select width
                # envelope", 41870) targets the *last-touched* track, not
                # the selected one -- SetTrackSelected alone doesn't update
                # that pointer, so it silently showed the envelope on the
                # wrong track. SetOnlyTrackSelected does update it (verified
                # live) and is a safe superset for Volume/Pan too.
                call("SetOnlyTrackSelected", [env_track])
                if env_name == "Width":
                    call("Main_OnCommand", [41870, 0])
                else:
                    show_action = {"Volume": 40406, "Pan": 40407}.get(env_name)
                    if show_action is None:
                        raise RuntimeError(
                            f"no known 'show envelope' action for {env_name!r} "
                            f"(track {track_index}) -- add one above"
                        )
                    call("Main_OnCommand", [show_action, 0])
                r = call("GetTrackEnvelopeByName", [env_track, env_name])
                if not r.get("ok") or not r.get("ret"):
                    raise RuntimeError(
                        f"GetTrackEnvelopeByName still failed for track "
                        f"{track_index} after showing {env_name}: {r}"
                    )
            for pt in args["points"]:
                pt_time = timeline_start_s + pt["time"]
                call("InsertEnvelopePoint", [
                    env_track, env_name, pt_time, pt["value"],
                    pt.get("shape", 0), 0, False, False,
                ])
        elif op["tool"] == "automate_surge_param":
            args = op["args"]
            au_track, au_fx = args["track_index"], args["fx_index"]
            r = call("GetFXEnvelope", [au_track, au_fx,
                                        _param_map_by_name()[args["param_name"]]["index"]])
            if not r.get("ok"):
                raise RuntimeError(f"GetFXEnvelope failed for track {track_index}: {r}")
            for pt in args["points"]:
                pt_time = timeline_start_s + pt["time"]
                param_index, norm = _surge_param_normalized(
                    au_track, au_fx, args["param_name"], pt["value"]
                )
                call("AddFXEnvelopePoint", [
                    au_track, au_fx, param_index, pt_time, norm, pt.get("shape", 0),
                ])


class SectionExecutor:
    """src/planner/pipeline.py's Executor protocol, implemented against the
    real REAPER bridge for one section's worth of leaves. Tracks which
    node_ids have already had a track inserted so a retry reapplies in
    place instead of re-inserting (which would desync every later leaf's
    track_index -- see execute_section_direct.py's own prior InsertTrack
    ordering note)."""

    def __init__(self, timeline_start_s: float, timeline_end_s: float, tempo_bpm: float):
        self.timeline_start_s = timeline_start_s
        self.timeline_end_s = timeline_end_s
        self.tempo_bpm = tempo_bpm
        self._track_built: set[int] = set()

    def mark_track_built(self, track_index: int) -> None:
        """For a callers reconstructing a SectionExecutor against a track
        that already exists live (e.g. scripts/resolve_escalation.py's
        `regen`, run against one already-built leaf outside the section's
        own original build loop) -- without this, execute_leaf would treat
        it as fresh_track=True and try to InsertTrackAtIndex a track that's
        already there."""
        self._track_built.add(track_index)

    def test_attack(self, track_index: int, fx_index: int, preset_path: str) -> AttackMeasurement:
        # Real bug found live (2026-07-31): run_leaf_cycle calls test_attack
        # BEFORE execute_leaf has ever created this leaf's track/FX (attack-
        # checking happens pre-execution, on the model's first-draft ops) --
        # apply_preset crashed with "Track not found" on every leaf's first
        # attempt. Must insert the track/FX here too, same as execute_leaf's
        # fresh_track path, not assume it already exists.
        if track_index not in self._track_built:
            r = call("InsertTrackAtIndex", [track_index, True])
            if not r.get("ok"):
                raise RuntimeError(f"InsertTrackAtIndex failed for track {track_index}: {r}")
            r = call("TrackFX_AddByName", [track_index, "Surge XT", False, -1])
            if not r.get("ok"):
                raise RuntimeError(f"TrackFX_AddByName failed for track {track_index}: {r}")
            self._track_built.add(track_index)

        full_fxp = f"/usr/share/surge-xt/patches_factory/{preset_path}"
        apply_preset(full_fxp, track_index, fx_index)
        _delete_existing_items(track_index)
        r = call("CreateMIDIItem", [track_index, self.timeline_start_s,
                                     self.timeline_start_s + beats_to_seconds(TEST_NOTE_BEATS)])
        if not r.get("ok"):
            raise RuntimeError(f"CreateMIDIItem (attack test) failed for track {track_index}: {r}")
        call("InsertMIDINote", [track_index, 0, 60, self.timeline_start_s,
                                 self.timeline_start_s + beats_to_seconds(TEST_NOTE_BEATS), 100, 0])
        call("SetMediaTrackInfo_Value", [track_index, "I_SOLO", 1])
        wav = BUILD_DIR / f"attack_test_track{track_index}.wav"
        call("RenderProject", [str(wav), self.timeline_start_s,
                                self.timeline_start_s + beats_to_seconds(TEST_NOTE_BEATS), 2, True])
        call("SetMediaTrackInfo_Value", [track_index, "I_SOLO", 0])
        return measure_attack_time(wav, note_start_s=self.timeline_start_s,
                                    note_dur_s=beats_to_seconds(TEST_NOTE_BEATS))

    def execute_leaf(self, node_id: str, ops: list[dict],
                      roster_role_id: str | None = None) -> dict:
        track_index = ops[0]["args"]["track_index"]
        fresh = track_index not in self._track_built
        # 2026-08-01: name a freshly-created track by its persistent roster
        # role ("kick", "lead_arp") when it has one -- a track that gets
        # reused across several later sections' worth of leaves is
        # confusing if it's stuck with whichever leaf's node_id happened to
        # create it first. Falls back to node_id for any leaf with no
        # roster binding (shouldn't happen post-roster, but stay
        # backward-compatible with older plans).
        _apply_ops(ops, track_index, self.timeline_start_s, fresh_track=fresh,
                   track_name=roster_role_id or node_id)
        self._track_built.add(track_index)

        call("Main_SaveProject", [0, False])
        call("SetMediaTrackInfo_Value", [track_index, "I_SOLO", 1])
        wav = BUILD_DIR / f"{node_id.replace('/', '_')}_solo.wav"
        call("RenderProject", [str(wav), self.timeline_start_s, self.timeline_end_s, 2, True])
        call("SetMediaTrackInfo_Value", [track_index, "I_SOLO", 0])
        return state_mod.build(project=PROJECT_PATH, wav=wav, embedding=True)

    def apply_fix(self, fix: dict) -> None:
        raise NotImplementedError("composition-level fixes: not this script's job yet")

    def set_gain(self, node_id: str, gain_change_db: float) -> None:
        raise NotImplementedError("composition-level fixes: not this script's job yet")

    def remeasure(self, node_id: str) -> dict:
        raise NotImplementedError("composition-level fixes: not this script's job yet")

    def remeasure_combined(self) -> dict:
        raise NotImplementedError("composition-level fixes: not this script's job yet")


def _append_escalations(entries: list[dict]) -> None:
    if not entries:
        return
    existing = json.loads(ESCALATIONS_PATH.read_text()) if ESCALATIONS_PATH.is_file() else []
    existing.extend(entries)
    ESCALATIONS_PATH.parent.mkdir(parents=True, exist_ok=True)
    ESCALATIONS_PATH.write_text(json.dumps(existing, indent=2, sort_keys=True) + "\n")


def main() -> int:
    global TEMPO
    section_idx = int(sys.argv[1])
    plan = json.loads(PLAN_PATH.read_text())
    TEMPO = plan.get("tempo_bpm", 120.0)
    root, leaves = leaves_for_section(plan, section_idx)
    leaves = sorted(leaves, key=lambda l: l["body"]["implementation"]["track_index"])
    start_s = root["timeline_start_s"] or 0.0
    end_s = start_s + root["duration_s"]

    print(f"=== executing section {section_idx}: {root['own_purpose'][:60]} "
          f"({len(leaves)} leaves, t={start_s:.0f}-{end_s:.0f}s) ===")

    library = reference.load_library(LIBRARY_PATH)
    client = anthropic.Anthropic(api_key=os.environ["ANTHROPIC_API_KEY"])
    executor = SectionExecutor(start_s, end_s, TEMPO)

    # 2026-08-01 roster fix: each section runs as its OWN fresh process, so
    # a fresh SectionExecutor's _track_built starts empty every time -- but
    # the instrument roster means a track created in an EARLIER section can
    # be REUSED here. Without this, a reused role's track looks "not yet
    # built" to this process and gets wrongly InsertTrackAtIndex'd again.
    # Sections are always executed in order, so every earlier section's
    # leaves are guaranteed already-live.
    for earlier_idx in range(section_idx):
        _, earlier_leaves = leaves_for_section(plan, earlier_idx)
        for leaf in earlier_leaves:
            executor.mark_track_built(leaf["body"]["implementation"]["track_index"])

    resume_from = int(sys.argv[2]) if len(sys.argv) > 2 else 0
    results = []
    escalated_payloads = []
    for i, leaf in enumerate(leaves):
        if i < resume_from:
            print(f"  leaf {i} ({leaf['node_id']}): skipped (already built)")
            continue
        t0 = time.monotonic()
        node = Node.from_dict(leaf)
        initial_ops = leaf["body"]["implementation"].get("ops")
        result = pipeline.run_leaf_cycle(
            node, client, executor, library,
            max_attempts=escalation.DEFAULT_MAX_ATTEMPTS,
            initial_ops=initial_ops,
            duration_s=root["duration_s"], tempo_bpm=TEMPO,
            time_signature_numerator=plan.get("time_signature_numerator", 4),
        )
        results.append(result)
        leaf["body"]["implementation"] = node.body.implementation
        # Write after EVERY leaf, not just at the end of the section --
        # real bug found live (2026-07-31): a leaf crash mid-section (e.g.
        # a transient network error reaching the Anthropic API) used to
        # lose every already-built leaf's real state, since this was
        # previously only written once the whole leaf loop finished. That
        # forced a resume run to guess at what REAPER's live state actually
        # was, which produced a genuinely confusing mismatch (a stale
        # on-disk record next to a real, different, already-built track).
        PLAN_PATH.write_text(json.dumps(plan, indent=2, sort_keys=True) + "\n")
        status = "ESCALATED" if result.escalated else "OK"
        print(f"  leaf {i} ({leaf['node_id']}): {status} after {result.attempts} "
              f"attempt(s), {time.monotonic()-t0:.0f}s")
        if result.escalated:
            for reason in (result.review.reasons if result.review else ()):
                print(f"      !! {reason}")
            payload = dict(result.escalation_payload or {})
            # run_leaf_cycle's own escalation.decide() call has no live wav
            # path to attach (see src/planner/pipeline.py) -- fill it in
            # here, since this script is the one that actually rendered it,
            # so plan §7.4's "surfaces the rendered stem" is a real path a
            # human can open, not just measurements and reasons.
            payload["wav_path"] = str(BUILD_DIR / f"{leaf['node_id'].replace('/', '_')}_solo.wav")
            payload["section_index"] = section_idx
            escalated_payloads.append(payload)

    _append_escalations(escalated_payloads)
    call("Main_SaveProject", [0, False])
    PLAN_PATH.write_text(json.dumps(plan, indent=2, sort_keys=True) + "\n")

    BUILD_DIR.mkdir(parents=True, exist_ok=True)
    combined_wav = BUILD_DIR / f"section_{section_idx}_combined.wav"
    call("RenderProject", [str(combined_wav), start_s, end_s, 2, True])

    sibling_states = {}
    for i, leaf in enumerate(leaves):
        track_index = leaf["body"]["implementation"]["track_index"]
        call("SetMediaTrackInfo_Value", [track_index, "I_SOLO", 1])
        solo_wav = BUILD_DIR / f"section_{section_idx}_leaf{i}_solo.wav"
        call("RenderProject", [str(solo_wav), start_s, end_s, 2, True])
        call("SetMediaTrackInfo_Value", [track_index, "I_SOLO", 0])
        m = analyze.measure(solo_wav)
        sibling_states[f"leaf{i}"] = {"measured": m}
        peak = m.get("sample_peak")
        flag = " <<< SILENT" if peak is None or peak < -60 else ""
        print(f"  leaf {i} measured: lufs={m.get('lufs')} peak={peak} "
              f"active_ratio={m.get('active_ratio')}{flag}")

    combined_state = {"measured": analyze.measure(combined_wav)}
    comp = review.review_composition(sibling_states, combined_state=combined_state)
    print(f"composition: {comp.status.value}")
    for reason in comp.reasons:
        print(f"  - {reason}")

    n_escalated = sum(1 for r in results if r.escalated)
    if n_escalated:
        print(f"\n{'!' * 60}")
        print(f"!! {n_escalated} leaf(ves) in this section need a human listen "
              f"before mastering.")
        print(f"!! Full details (spec, reasons, wav_path) in {ESCALATIONS_PATH}")
        print(f"{'!' * 60}\n")
    print(f"=== section {section_idx} done -- {n_escalated}/{len(results)} leaf(ves) "
          f"escalated for a human listen ===")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
