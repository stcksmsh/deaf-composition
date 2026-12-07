"""The escalation-gate fix (2026-08-01): the real, confirmed failure this
project has had is not a missing mechanism -- review.review_leaf and
escalation.decide() already flag a leaf that doesn't meet its own criteria
-- it's that nothing downstream was ever forced to act on the flag. A
whole song went to mastering with 26/34 leaves still sitting on their last
FAILED attempt, because escalations.json is just a log file and nothing
refuses to proceed past it.

This module is the actual gate: pure decision logic (given the song plan
and the escalation log, is it safe to proceed to gain-staging/mastering),
with no REAPER/live dependency, so it's honestly unit-testable -- same
division of labor as escalation.py itself. The two things scripts/
apply_gain_staging.py and scripts/check_song_ready.py both need are
`check_ready()`'s verdict and its human-readable reasons; neither script
duplicates this logic.

Two conditions, both real per-song artifacts, not assumptions:
1. Every section must be explicitly signed off by a human
   (plan["human_signoff"][str(section_idx)] == True) -- set by
   scripts/section_signoff.py's `approve` action, never defaulted true.
2. Every entry ever written to escalations.json must carry a `resolved`
   field -- set by scripts/resolve_escalation.py's `accept` or `regen`
   actions. An entry with no `resolved` field is a leaf a human has never
   actually ruled on, exactly the gap that shipped last time.
"""
from __future__ import annotations


def check_ready(plan: dict, escalations: list[dict]) -> tuple[bool, list[str]]:
    """Returns (ready, problems). `problems` is always a complete list of
    every real gap found, not just the first -- a human fixing this wants
    the whole punch list in one pass, not one problem discovered per run."""
    problems: list[str] = []

    signoff = plan.get("human_signoff", {})
    n_sections = len(plan.get("section_root_ids", []))
    for i in range(n_sections):
        if not signoff.get(str(i), False):
            problems.append(f"section {i}: not signed off (scripts/section_signoff.py approve {i})")

    for e in escalations:
        if not e.get("resolved"):
            node_id = e.get("node_id", "?")
            reasons = "; ".join(e.get("reasons", [])) or "(no reasons recorded)"
            problems.append(
                f"leaf {node_id}: unresolved escalation -- {reasons} "
                f"(scripts/resolve_escalation.py accept|regen {node_id})"
            )

    return (not problems, problems)
