"""Tests for src/planner/review.py's review_leaf -- specifically the
2026-07-31 fix that stops an off-menu section_type (arc.py's skeleton
prompt can legitimately invent one beyond the reference library's fixed
five) from failing a leaf it has no way to grade."""

import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from planner import review  # noqa: E402
from planner.node import AcceptanceCriteria, Leaf, ModelTier, Node, ScopeLink  # noqa: E402


def make_leaf_node(target_section_type="intro", max_embedding_distance=0.85) -> Node:
    return Node(
        node_id="song/section_0/child_0",
        own_purpose="a test leaf",
        spec="a test spec",
        acceptance_criteria=AcceptanceCriteria(
            target_section_type=target_section_type,
            max_measured_distance=4.0,
            max_embedding_distance=max_embedding_distance,
        ),
        scope_chain=(ScopeLink(level="album", summary="test"),),
        body=Leaf(implementation={}),
        assigned_model=ModelTier.HAIKU,
    )


class TestReviewLeaf(unittest.TestCase):
    def test_unavailable_envelope_passes_without_failing(self):
        node = make_leaf_node(target_section_type="glitch-interlude")  # not a real library type
        state = {"measured": {"lufs": -14.0}}
        library = {"intro": {"measured_stats": {}, "embedding_vectors": [], "embedding_centroid": None}}
        review_state, score = review.review_leaf(node, state, library)
        self.assertEqual(review_state.status.value, "passed")
        self.assertTrue(review_state.own_criteria_met)
        self.assertFalse(score["envelope_available"])
        self.assertTrue(any("no reference envelope" in r for r in review_state.reasons))

    def test_available_envelope_still_fails_on_real_distance(self):
        node = make_leaf_node(target_section_type="intro")
        library = {"intro": {
            "measured_stats": {"lufs": {"mean": -14.0, "std": 0.1}},
            "embedding_vectors": [], "embedding_centroid": None,
        }}
        state = {"measured": {"lufs": -40.0}}  # way off the -14 +/- 0.1 envelope
        review_state, score = review.review_leaf(node, state, library)
        self.assertTrue(score["envelope_available"])
        self.assertEqual(review_state.status.value, "failed")

    def test_available_envelope_passes_within_distance(self):
        # embedding scoring isn't under test here -- no vectors in the fake
        # library would always score embedding_dist=None (structurally
        # unscoreable, unrelated to this test), so disable that half of the
        # criterion and isolate the measured-distance behavior being tested.
        node = make_leaf_node(target_section_type="intro", max_embedding_distance=None)
        library = {"intro": {
            "measured_stats": {"lufs": {"mean": -14.0, "std": 2.0}},
            "embedding_vectors": [], "embedding_centroid": None,
        }}
        state = {"measured": {"lufs": -14.5}}
        review_state, score = review.review_leaf(node, state, library)
        self.assertTrue(score["envelope_available"])
        self.assertEqual(review_state.status.value, "passed")


if __name__ == "__main__":
    unittest.main()
