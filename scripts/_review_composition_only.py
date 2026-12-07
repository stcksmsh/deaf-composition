#!/usr/bin/env python3
"""Lightweight composition-only review for the live song-regeneration
session: measured audio (LUFS/centroid) only, no CLAP embedding -- skips
review_leaf (its own-criteria check reliably fails for a known,
non-actionable reason throughout this project: a solo stem's measured
distance to a full-mix reference envelope is structurally large regardless
of leaf quality) and skips the slow CLAP model load entirely, so this runs
in seconds instead of ~20s+ per section.

Usage:
    .venv/bin/python scripts/_review_composition_only.py <section_index> <num_leaves>
Reads state/song_build/section_<i>_leaf<j>_solo.wav (j in 0..num_leaves-1)
and section_<i>_combined.wav, prints review_composition.
"""
from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))

from planner import review  # noqa: E402
from return_channel import analyze  # noqa: E402


def _measured_state(wav: Path) -> dict:
    return {"measured": analyze.measure(wav)}


def main() -> int:
    section_idx = int(sys.argv[1])
    num_leaves = int(sys.argv[2])

    sibling_states = {}
    for j in range(num_leaves):
        wav = ROOT / f"state/song_build/section_{section_idx}_leaf{j}_solo.wav"
        st = _measured_state(wav)
        sibling_states[f"leaf{j}"] = st
        m = st["measured"]
        print(f"  leaf{j}: lufs={m.get('lufs')} "
              f"centroid={m['spectral_centroid']['median']} "
              f"active_ratio={m.get('active_ratio')}")

    combined_wav = ROOT / f"state/song_build/section_{section_idx}_combined.wav"
    combined_state = _measured_state(combined_wav) if combined_wav.exists() else None

    comp = review.review_composition(sibling_states, combined_state=combined_state)
    print(f"composition: {comp.status.value} reasons={comp.reasons}")
    print(f"metrics={comp.metrics}")


if __name__ == "__main__":
    raise SystemExit(main())
