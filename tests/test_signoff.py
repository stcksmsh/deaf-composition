"""Tests for src/planner/signoff.py -- the escalation-gate fix (2026-08-01).
Pure logic, no REAPER/live dependency, matching every other src/planner
decision module's own testing convention."""

import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from planner import signoff  # noqa: E402


class TestCheckReady(unittest.TestCase):
    def test_ready_when_all_signed_off_and_no_escalations(self):
        plan = {"section_root_ids": ["a", "b"], "human_signoff": {"0": True, "1": True}}
        ready, problems = signoff.check_ready(plan, [])
        self.assertTrue(ready)
        self.assertEqual(problems, [])

    def test_not_ready_when_a_section_is_unsigned(self):
        plan = {"section_root_ids": ["a", "b"], "human_signoff": {"0": True}}
        ready, problems = signoff.check_ready(plan, [])
        self.assertFalse(ready)
        self.assertEqual(len(problems), 1)
        self.assertIn("section 1", problems[0])

    def test_missing_human_signoff_key_entirely_fails_every_section(self):
        plan = {"section_root_ids": ["a", "b"]}
        ready, problems = signoff.check_ready(plan, [])
        self.assertFalse(ready)
        self.assertEqual(len(problems), 2)

    def test_not_ready_with_unresolved_escalation(self):
        plan = {"section_root_ids": ["a"], "human_signoff": {"0": True}}
        escalations = [{"node_id": "song/section_0/child_0", "reasons": ["too loud"]}]
        ready, problems = signoff.check_ready(plan, escalations)
        self.assertFalse(ready)
        self.assertIn("song/section_0/child_0", problems[0])
        self.assertIn("too loud", problems[0])

    def test_resolved_escalation_does_not_block(self):
        plan = {"section_root_ids": ["a"], "human_signoff": {"0": True}}
        escalations = [{"node_id": "x", "reasons": ["too loud"], "resolved": "accepted"}]
        ready, problems = signoff.check_ready(plan, escalations)
        self.assertTrue(ready)
        self.assertEqual(problems, [])

    def test_reports_every_problem_not_just_the_first(self):
        plan = {"section_root_ids": ["a", "b", "c"], "human_signoff": {}}
        escalations = [
            {"node_id": "x", "reasons": ["a"]},
            {"node_id": "y", "reasons": ["b"]},
        ]
        ready, problems = signoff.check_ready(plan, escalations)
        self.assertFalse(ready)
        self.assertEqual(len(problems), 5)  # 3 sections + 2 escalations


if __name__ == "__main__":
    unittest.main()
