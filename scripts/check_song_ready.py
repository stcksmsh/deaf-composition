#!/usr/bin/env python3
"""Thin CLI over src/planner/signoff.check_ready() -- the hard gate before
gain-staging/mastering. apply_gain_staging.py calls this same check itself
(refusing to run without --force); this standalone script exists so the
gate can also be checked on demand, independent of actually starting a
gain-staging run.

Usage:
    .venv/bin/python scripts/check_song_ready.py
Exit 0 and "READY" if every section is signed off and every escalation is
resolved; exit 1 and the punch list otherwise.
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))

from planner import signoff  # noqa: E402

PLAN_PATH = ROOT / "state/song_plan/song_plan.json"
ESCALATIONS_PATH = ROOT / "state/song_build/escalations.json"


def main() -> int:
    plan = json.loads(PLAN_PATH.read_text())
    escalations = json.loads(ESCALATIONS_PATH.read_text()) if ESCALATIONS_PATH.is_file() else []
    ready, problems = signoff.check_ready(plan, escalations)
    if ready:
        print("READY -- every section signed off, every escalation resolved.")
        return 0
    print("NOT READY:")
    for p in problems:
        print(f"  - {p}")
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
