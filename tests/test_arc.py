"""Tests for src/planner/arc.py (plan_arc) and the new
review.review_arc_contrast check -- fake-client/fake-state style, matching
tests/test_pipeline.py's established pattern (duplicated locally rather
than extracted to a shared module, matching that file's own precedent)."""

import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from planner import arc, review  # noqa: E402


class _FakeBlock:
    def __init__(self, type_, name=None, input=None):
        self.type = type_
        self.name = name
        self.input = input


class _FakeResponse:
    def __init__(self, content):
        self.content = content


class _FakeMessages:
    def __init__(self, responses):
        self._responses = list(responses)
        self.calls = []  # every create() kwargs, in order -- lets a test
                          # inspect what each sequential pass actually saw.

    def create(self, **kwargs):
        self.calls.append(kwargs)
        return self._responses.pop(0)


class _FakeClient:
    def __init__(self, responses):
        self.messages = _FakeMessages(responses)


def _section(own_purpose="intro layer", section_type="intro",
             duration_s=32.0, locked_grid=False, grid_justification=""):
    """Skeleton-shaped section (no `spec` -- that's a later, separate pass
    since the 2026-07-31 rewrite)."""
    return {
        "own_purpose": own_purpose,
        "target_section_type": section_type,
        "duration_s": duration_s,
        "locked_grid": locked_grid,
        "grid_justification": grid_justification,
    }


def _element(element_id="lead_motif", description="a recurring lead line",
             section_indices=(0, 2)):
    return {
        "element_id": element_id,
        "description": description,
        "section_indices": list(section_indices),
    }


def _role(role_id="kick", description="a persistent kick identity"):
    return {"role_id": role_id, "description": description}


# Default roster satisfies plan_arc_skeleton's own default min/max (4-7) --
# tests that don't care about roster contents (tempo, sections, recurring
# elements) shouldn't have to think about roster sizing too. Tests that DO
# care pass an explicit `roster=` (even `roster=()`) to override this.
_DEFAULT_TEST_ROSTER = [_role(f"role_{i}", f"role {i}") for i in range(4)]


def _role_list(n: int) -> list[dict]:
    return [_role(f"role_{i}", f"role {i}") for i in range(n)]


def _arc_response(sections, recurring_elements=(), tempo_bpm=120.0, roster=None):
    if roster is None:
        roster = _DEFAULT_TEST_ROSTER
    return _FakeResponse([_FakeBlock(
        "tool_use", "plan_arc",
        {
            "sections": sections,
            "recurring_elements": list(recurring_elements),
            "tempo_bpm": tempo_bpm,
            "roster": list(roster),
        },
    )])


def _abstract_response(text="an abstract sketch of this section"):
    return _FakeResponse([_FakeBlock("tool_use", "section_abstract", {"abstract": text})])


def _spec_response(text="a fully concrete spec for this section"):
    return _FakeResponse([_FakeBlock("tool_use", "section_spec", {"spec": text})])


def _state(lufs, centroid=440.0):
    return {
        "measured": {"lufs": lufs, "sample_peak": lufs + 10,
                     "spectral_centroid": {"median": centroid}, "active_ratio": 1.0},
    }


class TestPlanArcSkeleton(unittest.TestCase):
    """plan_arc_skeleton() -- pass 1 of 3 (see arc.py's module docstring):
    the one whole-arc structural call, no `spec`/time-signature involved
    since the 2026-07-31 rewrite (time signature is locked to 4/4, spec is
    now written by the later sequential passes tested below)."""

    def test_returns_validated_sections(self):
        sections = [_section(), _section(section_type="drop", duration_s=20.0)]
        client = _FakeClient([_arc_response(sections)])
        result = arc.plan_arc_skeleton("a test brief", client)
        self.assertEqual(result["sections"], sections)
        self.assertEqual(result["recurring_elements"], [])

    def test_returns_validated_tempo(self):
        client = _FakeClient([_arc_response([_section()], tempo_bpm=90.0)])
        result = arc.plan_arc_skeleton("a test brief", client)
        self.assertEqual(result["tempo_bpm"], 90.0)

    def test_tempo_out_of_range_is_rejected(self):
        bad = _arc_response([_section()], tempo_bpm=300.0)  # over the 220 ceiling
        good = _arc_response([_section()], tempo_bpm=140.0)
        client = _FakeClient([bad, good])
        result = arc.plan_arc_skeleton("a test brief", client, retries=1)
        self.assertEqual(result["tempo_bpm"], 140.0)

    def test_stringified_tempo_is_coerced(self):
        client = _FakeClient([_arc_response([_section()], tempo_bpm="128")])
        result = arc.plan_arc_skeleton("a test brief", client)
        self.assertEqual(result["tempo_bpm"], 128.0)

    def test_recovers_json_string_sections(self):
        sections = [_section()]
        import json
        client = _FakeClient([_arc_response(json.dumps({"sections": sections}))])
        result = arc.plan_arc_skeleton("a test brief", client)
        self.assertEqual(result["sections"], sections)

    def test_recovers_leaked_parameter_tag(self):
        import json
        sections = [_section()]
        leaked = '\n<parameter name="sections">' + json.dumps(sections)
        client = _FakeClient([_arc_response(leaked)])
        result = arc.plan_arc_skeleton("a test brief", client)
        self.assertEqual(result["sections"], sections)

    def test_retries_then_raises(self):
        bad = _arc_response([])  # zero sections is invalid
        client = _FakeClient([bad, bad, bad])
        with self.assertRaises(RuntimeError):
            arc.plan_arc_skeleton("a test brief", client, retries=2)
        self.assertEqual(len(client.messages._responses), 0)  # all 3 attempts consumed

    def test_rejects_locked_grid_without_justification(self):
        bad = _arc_response([_section(locked_grid=True, grid_justification="")])
        good_sections = [_section(locked_grid=True, grid_justification="hypnotic groove")]
        good = _arc_response(good_sections)
        client = _FakeClient([bad, good])
        result = arc.plan_arc_skeleton("a test brief", client, retries=1)
        self.assertEqual(result["sections"], good_sections)

    def test_rejects_non_positive_duration(self):
        bad = _arc_response([_section(duration_s=0)])
        client = _FakeClient([bad])
        with self.assertRaises(RuntimeError):
            arc.plan_arc_skeleton("a test brief", client, retries=0)

    def test_returns_validated_recurring_elements(self):
        sections = [_section(), _section(section_type="drop", duration_s=20.0)]
        elements = [_element(section_indices=(0, 1))]
        client = _FakeClient([_arc_response(sections, elements)])
        result = arc.plan_arc_skeleton("a test brief", client)
        self.assertEqual(result["recurring_elements"], elements)

    def test_rejects_element_with_only_one_occurrence(self):
        sections = [_section(), _section(section_type="drop", duration_s=20.0)]
        bad = _arc_response(sections, [_element(section_indices=(0,))])
        client = _FakeClient([bad])
        with self.assertRaises(RuntimeError):
            arc.plan_arc_skeleton("a test brief", client, retries=0)

    def test_rejects_out_of_range_section_index(self):
        sections = [_section(), _section(section_type="drop", duration_s=20.0)]
        bad = _arc_response(sections, [_element(section_indices=(0, 5))])
        client = _FakeClient([bad])
        with self.assertRaises(RuntimeError):
            arc.plan_arc_skeleton("a test brief", client, retries=0)

    def test_rejects_duplicate_element_id(self):
        sections = [_section(), _section(section_type="drop", duration_s=20.0)]
        bad = _arc_response(sections, [
            _element(element_id="a", section_indices=(0, 1)),
            _element(element_id="a", section_indices=(0, 1)),
        ])
        client = _FakeClient([bad])
        with self.assertRaises(RuntimeError):
            arc.plan_arc_skeleton("a test brief", client, retries=0)

    def test_returns_validated_roster(self):
        sections = [_section()]
        roster = [_role("kick"), _role("lead_arp", "a persistent lead identity")]
        client = _FakeClient([_arc_response(sections, roster=roster)])
        result = arc.plan_arc_skeleton(
            "a test brief", client, min_roster_size=1, max_roster_size=10,
        )
        self.assertEqual(result["roster"], roster)

    def test_rejects_duplicate_roster_role_id(self):
        bad = _arc_response([_section()], roster=[_role("kick"), _role("kick")])
        client = _FakeClient([bad])
        with self.assertRaises(RuntimeError):
            arc.plan_arc_skeleton("a test brief", client, retries=0,
                                   min_roster_size=1, max_roster_size=10)

    def test_rejects_empty_roster_role_id(self):
        bad = _arc_response([_section()], roster=[_role("")])
        client = _FakeClient([bad])
        with self.assertRaises(RuntimeError):
            arc.plan_arc_skeleton("a test brief", client, retries=0,
                                   min_roster_size=1, max_roster_size=10)

    def test_forced_roster_role_missing_is_rejected_then_retried(self):
        bad = _arc_response([_section()], roster=_DEFAULT_TEST_ROSTER)  # no "kick"
        good = _arc_response([_section()], roster=[_role("kick")] + _DEFAULT_TEST_ROSTER)
        client = _FakeClient([bad, good])
        result = arc.plan_arc_skeleton(
            "a test brief", client, retries=1, forced_roster_roles=("kick",),
            max_roster_size=10,
        )
        self.assertIn("kick", {r["role_id"] for r in result["roster"]})

    def test_forced_roster_roles_present_passes_immediately(self):
        client = _FakeClient([_arc_response(
            [_section()], roster=[_role("kick"), _role("percussion", "perc identity")]
                                  + _DEFAULT_TEST_ROSTER[:2],
        )])
        result = arc.plan_arc_skeleton(
            "a test brief", client, forced_roster_roles=("kick", "percussion"),
        )
        self.assertEqual(
            {"kick", "percussion"} & {r["role_id"] for r in result["roster"]},
            {"kick", "percussion"},
        )

    def test_default_roster_size_bounds_are_4_to_7(self):
        too_small = _arc_response([_section()], roster=_role_list(3))
        good = _arc_response([_section()], roster=_role_list(4))
        client = _FakeClient([too_small, good])
        result = arc.plan_arc_skeleton("a test brief", client, retries=1)
        self.assertEqual(len(result["roster"]), 4)

    def test_roster_above_max_size_is_rejected(self):
        too_big = _arc_response([_section()], roster=_role_list(8))
        client = _FakeClient([too_big])
        with self.assertRaises(RuntimeError):
            arc.plan_arc_skeleton("a test brief", client, retries=0)

    def test_roster_size_bounds_are_overridable(self):
        client = _FakeClient([_arc_response([_section()], roster=_role_list(2))])
        result = arc.plan_arc_skeleton(
            "a test brief", client, min_roster_size=2, max_roster_size=2,
        )
        self.assertEqual(len(result["roster"]), 2)


class TestPlanArcSequentialPasses(unittest.TestCase):
    """The actual point of the 2026-07-31 rewrite: section i's prompt must
    genuinely contain section i-1's real output, not just the album brief --
    that's the concrete fix for "every seam was a coin-flip discontinuity"
    (real user feedback on the single-call design this replaced)."""

    def _three_section_client(self, abstract_texts=None, spec_texts=None):
        sections = [_section(own_purpose=f"section {i}", section_type=t, duration_s=30.0)
                    for i, t in enumerate(("intro", "build", "drop"))]
        abstract_texts = abstract_texts or ["abstract A", "abstract B", "abstract C"]
        spec_texts = spec_texts or ["spec A", "spec B", "spec C"]
        responses = (
            [_arc_response(sections)]
            + [_abstract_response(t) for t in abstract_texts]
            + [_spec_response(t) for t in spec_texts]
        )
        return _FakeClient(responses), sections

    def test_full_pipeline_assembles_specs_and_locks_time_signature(self):
        client, sections = self._three_section_client()
        result = arc.plan_arc("a test brief", client)
        self.assertEqual(result["time_signature_numerator"], 4)
        self.assertEqual([s["spec"] for s in result["sections"]], ["spec A", "spec B", "spec C"])
        # skeleton fields survive untouched alongside the newly-attached spec
        self.assertEqual(result["sections"][1]["target_section_type"], "build")

    def test_call_count_is_skeleton_plus_one_pass_per_section_each(self):
        client, _ = self._three_section_client()
        arc.plan_arc("a test brief", client)
        # 1 skeleton call + 3 abstract calls + 3 spec calls
        self.assertEqual(len(client.messages.calls), 7)

    def test_second_section_abstract_sees_first_sections_real_abstract(self):
        client, _ = self._three_section_client(
            abstract_texts=["THE FIRST SECTION'S REAL ABSTRACT", "abstract B", "abstract C"],
        )
        arc.plan_arc("a test brief", client)
        # call 0 = skeleton, call 1 = section 0's abstract, call 2 = section 1's abstract
        section_1_abstract_prompt = client.messages.calls[2]["messages"][0]["content"]
        self.assertIn("THE FIRST SECTION'S REAL ABSTRACT", section_1_abstract_prompt)

    def test_spec_pass_sees_next_sections_abstract_and_previous_sections_concrete_spec(self):
        client, _ = self._three_section_client(
            abstract_texts=["abstract A", "NEXT SECTION'S REAL ABSTRACT", "abstract C"],
            spec_texts=["PREVIOUS SECTION'S REAL CONCRETE SPEC", "spec B", "spec C"],
        )
        arc.plan_arc("a test brief", client)
        # calls: 0 skeleton, 1-3 abstracts, 4 = section 0 spec, 5 = section 1 spec
        section_1_spec_prompt = client.messages.calls[5]["messages"][0]["content"]
        self.assertIn("NEXT SECTION'S REAL ABSTRACT", section_1_spec_prompt)
        self.assertIn("PREVIOUS SECTION'S REAL CONCRETE SPEC", section_1_spec_prompt)

    def test_first_section_told_it_has_no_predecessor(self):
        client, _ = self._three_section_client()
        arc.plan_arc("a test brief", client)
        section_0_abstract_prompt = client.messages.calls[1]["messages"][0]["content"]
        self.assertIn("first section", section_0_abstract_prompt.lower())

    def test_last_section_told_it_has_no_successor(self):
        client, _ = self._three_section_client()
        arc.plan_arc("a test brief", client)
        # call 6 = section 2 (last)'s spec pass
        section_2_spec_prompt = client.messages.calls[6]["messages"][0]["content"]
        self.assertIn("last section", section_2_spec_prompt.lower())

    def test_malformed_abstract_raises(self):
        sections = [_section()]
        client = _FakeClient([_arc_response(sections), _FakeResponse(
            [_FakeBlock("tool_use", "section_abstract", {"abstract": "   "})]
        )])
        with self.assertRaises(RuntimeError):
            arc.plan_arc("a test brief", client, retries=0)


class TestReviewArcContrast(unittest.TestCase):
    def test_flags_two_adjacent_sections_too_similar(self):
        result = review.review_arc_contrast([_state(-15, 440), _state(-14, 450)])
        self.assertEqual(result.status.value, "failed")
        self.assertTrue(any("section[1]" in r and "section[0]" in r for r in result.reasons))

    def test_passes_with_real_loudness_contrast(self):
        result = review.review_arc_contrast([_state(-15, 440), _state(-5, 450)])
        self.assertEqual(result.status.value, "passed")

    def test_passes_with_real_timbral_contrast(self):
        result = review.review_arc_contrast([_state(-15, 200), _state(-14, 900)])
        self.assertEqual(result.status.value, "passed")

    def test_flags_back_and_forth_aba_via_n_minus_2_leg(self):
        states = [_state(-15, 440), _state(-5, 900), _state(-15, 440)]
        result = review.review_arc_contrast(states, labels=["A", "B", "A2"])
        self.assertEqual(result.status.value, "failed")
        self.assertTrue(any("A2" in r and "A" in r for r in result.reasons))
        self.assertIn((2, 0), result.metrics["insufficient_pairs"])

    def test_two_sections_only_checks_the_one_available_pair(self):
        result = review.review_arc_contrast([_state(-15, 440), _state(-14, 450)])
        self.assertEqual(result.metrics["pairs_checked"], 1)

    def test_metrics_populated_on_pass(self):
        result = review.review_arc_contrast([_state(-15, 440), _state(-5, 450)])
        self.assertEqual(result.status.value, "passed")
        self.assertIsNotNone(result.metrics["worst_gap_db"])
        self.assertIsNotNone(result.metrics["worst_centroid_ratio"])
        self.assertEqual(result.metrics["pairs_checked"], 1)


if __name__ == "__main__":
    unittest.main()
