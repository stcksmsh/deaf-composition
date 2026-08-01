#!/usr/bin/env python3
"""Offline (but live-REAPER) batch scan of every Surge XT factory preset's
real acoustic properties -- attack time, spectral brightness -- so
leaf_emit.py's preset choice can be informed by measured audio instead of
guessing timbre from a preset's file name/category alone.

Built 2026-07-31 following real user listening feedback (a full song came
back with several leaves "screechy"/"too high" despite passing every check
that existed at the time). src/planner/pipeline.py's review_leaf gate
(wired in the same session) catches a bad choice AFTER rendering; this
closes the earlier gap -- leaf_emit.py's own SELECTION was still a pure
guess from a preset's file name. See leaf_emit.py's PRESET_DESCRIPTORS_PATH
docstring for how the output here gets consumed.

One test note per preset (8 beats at pitch 60 -- same TEST_NOTE_BEATS/pitch
as scripts/check_preset_attack.py, for the same reason a short window's
local peak isn't the preset's true plateau). Measures: attack time
(src/planner/preset_attack.py, the same live-check logic
execute_section_direct.py's SectionExecutor.test_attack uses), spectral
centroid + LUFS/peak (return_channel.analyze.measure). Writes
state/surge_preset_descriptors.json, keyed by the exact
"Category/Name.fxp" strings leaf_emit._factory_preset_names() offers, so
the two line up without re-deriving the preset list.

Needs a live REAPER session with the bridge running
(scripts/start_reaper_mcp_bridge.sh start) -- same constraint as every
other live script in this project; NOT runnable from a plain Python
process. ~637 presets, one preset-apply + one render each -- budget real
wall-clock time. Writes incrementally and accepts a resume index so a
killed run doesn't lose progress.

Run:
    set -a; source .env; set +a
    .venv/bin/python scripts/build_preset_descriptors.py [resume_from_index]
"""
from __future__ import annotations

import json
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))
sys.path.insert(0, str(ROOT / "src"))

from apply_surge_preset_live import apply_preset  # noqa: E402
from leaf_emit import _factory_preset_names  # noqa: E402
from surge_bridge_client import call  # noqa: E402

from planner.preset_attack import measure_attack_time  # noqa: E402
from return_channel import analyze  # noqa: E402

OUT_PATH = ROOT / "state/surge_preset_descriptors.json"
BUILD_DIR = ROOT / "state/preset_scan"
TRACK_INDEX = 0
FX_INDEX = 0
TEST_NOTE_BEATS = 8.0
TEMPO = 120.0  # arbitrary for this scan -- only affects the test note's
                # absolute duration, not what's being measured, so it
                # doesn't need to match any real song's tempo.
WRITE_EVERY = 20  # incremental checkpoint, in case a long scan gets killed


def _beats_to_seconds(beats: float) -> float:
    return beats / TEMPO * 60.0


def _brightness_label(centroid_hz: float | None) -> str:
    if centroid_hz is None:
        return "unknown"
    if centroid_hz < 800:
        return "dark"
    if centroid_hz < 2500:
        return "mid"
    return "bright"


def _attack_label(attack_time_s: float | None) -> str:
    if attack_time_s is None:
        return "unknown"
    if attack_time_s < 0.05:
        return "instant"
    if attack_time_s < 0.3:
        return "fast"
    if attack_time_s < 1.0:
        return "medium"
    return "slow"


def scan_one(preset_path: str) -> dict:
    full_fxp = f"/usr/share/surge-xt/patches_factory/{preset_path}"
    apply_preset(full_fxp, TRACK_INDEX, FX_INDEX)

    while True:
        r = call("GetTrackMediaItem", [TRACK_INDEX, 0])
        if not r.get("ok") or not r.get("ret"):
            break
        call("DeleteTrackMediaItem", [TRACK_INDEX, 0])

    note_dur_s = _beats_to_seconds(TEST_NOTE_BEATS)
    r = call("CreateMIDIItem", [TRACK_INDEX, 0.0, note_dur_s])
    if not r.get("ok"):
        raise RuntimeError(f"CreateMIDIItem failed for {preset_path}: {r}")
    call("InsertMIDINote", [TRACK_INDEX, 0, 60, 0.0, note_dur_s, 100, 0])

    call("SetMediaTrackInfo_Value", [TRACK_INDEX, "I_SOLO", 1])
    wav = BUILD_DIR / f"{preset_path.replace('/', '_')}.wav"
    r = call("RenderProject", [str(wav), 0.0, note_dur_s, 2, True])
    call("SetMediaTrackInfo_Value", [TRACK_INDEX, "I_SOLO", 0])
    if not r.get("ok"):
        raise RuntimeError(f"RenderProject failed for {preset_path}: {r}")

    attack = measure_attack_time(wav, note_start_s=0.0, note_dur_s=note_dur_s)
    measured = analyze.measure(wav)
    centroid = (measured.get("spectral_centroid") or {}).get("median")

    return {
        "preset_path": preset_path,
        "attack_time_s": attack.attack_time_s,
        "attack_label": _attack_label(attack.attack_time_s),
        "peak_db": attack.peak_db,
        "spectral_centroid_hz": centroid,
        "brightness_label": _brightness_label(centroid),
        "lufs": measured.get("lufs"),
    }


def main() -> int:
    resume_from = int(sys.argv[1]) if len(sys.argv) > 1 else 0
    presets = _factory_preset_names()
    BUILD_DIR.mkdir(parents=True, exist_ok=True)
    OUT_PATH.parent.mkdir(parents=True, exist_ok=True)

    results: dict = {}
    if OUT_PATH.is_file():
        results = json.loads(OUT_PATH.read_text())

    r = call("InsertTrackAtIndex", [TRACK_INDEX, True])
    if not r.get("ok"):
        raise RuntimeError(f"InsertTrackAtIndex failed: {r}")
    r = call("TrackFX_AddByName", [TRACK_INDEX, "Surge XT", False, -1])
    if not r.get("ok"):
        raise RuntimeError(f"TrackFX_AddByName failed: {r}")

    for i, preset_path in enumerate(presets):
        if i < resume_from:
            continue
        t0 = time.monotonic()
        try:
            results[preset_path] = scan_one(preset_path)
            d = results[preset_path]
            print(f"[{i}/{len(presets)}] {preset_path}: {d['attack_label']} attack, "
                  f"{d['brightness_label']} ({time.monotonic() - t0:.1f}s)")
        except Exception as e:  # noqa: BLE001 -- one bad preset shouldn't kill the scan
            print(f"[{i}/{len(presets)}] {preset_path}: SCAN FAILED -- {e}", file=sys.stderr)
            results[preset_path] = {"preset_path": preset_path, "error": str(e)}

        if i % WRITE_EVERY == 0:
            OUT_PATH.write_text(json.dumps(results, indent=2, sort_keys=True) + "\n")

    OUT_PATH.write_text(json.dumps(results, indent=2, sort_keys=True) + "\n")
    print(f"wrote {len(results)} preset descriptors to {OUT_PATH}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
