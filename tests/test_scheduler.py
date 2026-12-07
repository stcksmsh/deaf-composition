"""Tests for src/planner/scheduler.py's recurring-element registry threading
and sequential sibling-context emission (2026-07-27, rewritten 2026-07-31 for
the sequential build_tree() design) -- fake-client style matching
tests/test_arc.py / tests/test_pipeline.py. Real Anthropic calls (decompose,
plan_sibling_abstracts, emit_leaf_implementation) are faked; the thing under
test is build_tree()'s own plumbing: spec augmentation, element_realizations
collection/merging, deterministic track assignment, and that real sibling
data (not just prose) actually flows from one child to the next."""

import sys
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))

from planner import scheduler  # noqa: E402
from planner.node import AcceptanceCriteria, Node, ScopeLink, Split  # noqa: E402

# leaf_emit._validate_ops (2026-08-02) now rejects any preset_path not in the
# offered catalog -- real fix for a live hallucinated-category crash, but
# this file's fixture preset names (Plucks/A.fxp etc.) are pure placeholders
# for track/roster-assignment logic, never meant to resolve to real Surge
# patches. Patch the catalog these tests are validated against rather than
# renaming every fixture to a real on-disk preset.
_FIXTURE_PRESET_NAMES = [
    "Basses/Deep Sub.fxp", "FX/Riser.fxp", "Other/Thing.fxp",
    "Pads/Distant.fxp", "Percussion/Hats.fxp", "Percussion/Kick.fxp",
    "Plucks/A.fxp", "Plucks/B.fxp", "Plucks/First.fxp", "Plucks/Metallic.fxp",
    "Plucks/Nested.fxp", "Plucks/Other.fxp", "Plucks/Snap.fxp",
]
_preset_patcher = patch("leaf_emit._factory_preset_names", return_value=_FIXTURE_PRESET_NAMES)


def setUpModule():
    _preset_patcher.start()


def tearDownModule():
    _preset_patcher.stop()


class _FakeBlock:
    def __init__(self, type_, name=None, input=None):
        self.type = type_
        self.name = name
        self.input = input


class _FakeResponse:
    def __init__(self, content):
        self.content = content


class _FakeMessages:
    """Keyed by tool name -- build_tree() now dispatches every child
    sequentially, but decompose/plan_sibling_abstracts/leaf_emit calls are
    still naturally interleaved (a composite child's own decompose+abstract
    calls happen in between its parent's other children's leaf_emit calls),
    so per-tool queues (rather than one single strict pop-in-order list)
    keep each test's setup readable: queue responses grouped by what
    they're for, not by exact call order across tools."""

    def __init__(self):
        self._queues: dict[str, list] = {}
        self.calls = []

    def add(self, tool_name: str, response):
        self._queues.setdefault(tool_name, []).append(response)

    def create(self, **kwargs):
        self.calls.append(kwargs)
        tool_choice = kwargs.get("tool_choice", {})
        name = tool_choice.get("name") if isinstance(tool_choice, dict) else None
        if name is None:
            # leaf_emit uses tool_choice={"type": "any"} -- infer from the
            # single-leaf-emit queue key used throughout this test module.
            name = "leaf_emit"
        queue = self._queues.get(name)
        if not queue:
            raise AssertionError(f"no queued response for tool {name!r}")
        return queue.pop(0)


class _FakeClient:
    def __init__(self, messages: _FakeMessages):
        self.messages = messages


def _decompose_response(children):
    return _FakeResponse([_FakeBlock("tool_use", "decompose", {"children": children})])


def _sibling_abstract_response(abstract="a short abstract"):
    return _FakeResponse([_FakeBlock("tool_use", "sibling_abstract", {"abstract": abstract})])


def _emit_response(preset_path="Plucks/Metallic.fxp", notes=None):
    notes = notes if notes is not None else [
        {"pitch": 60, "velocity": 100, "start_beat": 0, "length_beats": 8},
    ]
    return _FakeResponse([
        _FakeBlock("tool_use", "apply_surge_preset",
                   {"track_index": 0, "fx_index": 0, "preset_path": preset_path}),
        _FakeBlock("tool_use", "create_midi_item",
                   {"track_index": 0, "position": 0, "length": 16}),
        _FakeBlock("tool_use", "add_midi_notes_batch",
                   {"track_index": 0, "item_index": 0, "notes": notes}),
    ])


def make_root():
    return Node(
        node_id="song/section_0",
        own_purpose="an intro section",
        spec="sparse and atmospheric",
        acceptance_criteria=AcceptanceCriteria(structural_facts={}),
        scope_chain=(ScopeLink(level="album", summary="x"),),
        body=Split(children=()),
    )


class TestElementRealizationThreading(unittest.TestCase):
    def test_leaf_realizing_an_element_is_recorded(self):
        messages = _FakeMessages()
        messages.add("decompose", _decompose_response([
            {"own_purpose": "lead", "spec": "carries the motif", "is_leaf": True,
             "realizes_element_id": "lead_motif"},
            {"own_purpose": "texture", "spec": "background pad", "is_leaf": True,
             "realizes_element_id": ""},
        ]))
        messages.add("sibling_abstract", _sibling_abstract_response())
        messages.add("sibling_abstract", _sibling_abstract_response())
        messages.add("leaf_emit", _emit_response(preset_path="Pads/Distant.fxp"))
        messages.add("leaf_emit", _emit_response(preset_path="Plucks/Metallic.fxp"))
        client = _FakeClient(messages)

        recurring_context = [{
            "element_id": "lead_motif", "description": "a signature lead line",
            "is_recurrence": False, "prior_realization": None,
        }]
        leaves, all_nodes, realizations, _ = scheduler.build_tree(
            make_root(), client, client,
            target_section_type="intro", duration_s=32.0,
            track_counter=0, max_depth=2,
            recurring_context=recurring_context,
        )
        self.assertIn("lead_motif", realizations)
        self.assertEqual(realizations["lead_motif"]["preset_path"], "Pads/Distant.fxp")
        self.assertEqual(len(leaves), 2)

    def test_spec_is_augmented_with_recurrence_instruction(self):
        messages = _FakeMessages()
        messages.add("decompose", _decompose_response([
            {"own_purpose": "lead", "spec": "carries the motif", "is_leaf": True,
             "realizes_element_id": "lead_motif"},
            {"own_purpose": "texture", "spec": "background pad", "is_leaf": True,
             "realizes_element_id": ""},
        ]))
        messages.add("sibling_abstract", _sibling_abstract_response())
        messages.add("sibling_abstract", _sibling_abstract_response())
        messages.add("leaf_emit", _emit_response())
        messages.add("leaf_emit", _emit_response())
        client = _FakeClient(messages)

        recurring_context = [{
            "element_id": "lead_motif", "description": "a signature lead line",
            "is_recurrence": True,
            "prior_realization": {"preset_path": "Plucks/Metallic.fxp",
                                   "note_summary": "3 notes, pitch-intervals-from-first [0, 3, 5]"},
        }]
        leaves, _, _, _ = scheduler.build_tree(
            make_root(), client, client,
            target_section_type="drop", duration_s=32.0,
            track_counter=0, max_depth=2,
            recurring_context=recurring_context,
        )
        lead_leaf = next(l for l in leaves if "lead" in l.own_purpose)
        self.assertIn("lead_motif", lead_leaf.spec)
        self.assertIn("Vary it", lead_leaf.spec)
        other_leaf = next(l for l in leaves if l is not lead_leaf)
        self.assertNotIn("lead_motif", other_leaf.spec)

    def test_unclaimed_element_is_dropped_and_not_raised(self):
        messages = _FakeMessages()
        messages.add("decompose", _decompose_response([
            {"own_purpose": "a", "spec": "x", "is_leaf": True, "realizes_element_id": ""},
            {"own_purpose": "b", "spec": "y", "is_leaf": True, "realizes_element_id": ""},
        ]))
        messages.add("sibling_abstract", _sibling_abstract_response())
        messages.add("sibling_abstract", _sibling_abstract_response())
        messages.add("leaf_emit", _emit_response())
        messages.add("leaf_emit", _emit_response())
        client = _FakeClient(messages)

        recurring_context = [{
            "element_id": "never_claimed", "description": "n/a",
            "is_recurrence": False, "prior_realization": None,
        }]
        leaves, _, realizations, _ = scheduler.build_tree(
            make_root(), client, client,
            target_section_type="intro", duration_s=32.0,
            track_counter=0, max_depth=2,
            recurring_context=recurring_context,
        )
        self.assertEqual(realizations, {})
        self.assertEqual(len(leaves), 2)

    def test_track_indices_are_deterministic_in_sequential_build(self):
        messages = _FakeMessages()
        messages.add("decompose", _decompose_response([
            {"own_purpose": f"leaf{i}", "spec": "x", "is_leaf": True, "realizes_element_id": ""}
            for i in range(4)
        ]))
        for _ in range(4):
            messages.add("sibling_abstract", _sibling_abstract_response())
        for _ in range(4):
            messages.add("leaf_emit", _emit_response())
        client = _FakeClient(messages)

        leaves, _, _, _ = scheduler.build_tree(
            make_root(), client, client,
            target_section_type="intro", duration_s=32.0,
            track_counter=10, max_depth=2,
        )
        track_indices = sorted(l.body.implementation["track_index"] for l in leaves)
        self.assertEqual(track_indices, [10, 11, 12, 13])

    def test_nested_realization_merges_up_through_recursion(self):
        messages = _FakeMessages()
        # top-level: one leaf (unrelated), one composite child that will
        # itself decompose into the leaf that actually claims the element.
        messages.add("decompose", _decompose_response([
            {"own_purpose": "unrelated", "spec": "x", "is_leaf": True, "realizes_element_id": ""},
            {"own_purpose": "composite", "spec": "needs further split", "is_leaf": False,
             "realizes_element_id": ""},
        ]))
        messages.add("sibling_abstract", _sibling_abstract_response())  # outer: unrelated
        messages.add("sibling_abstract", _sibling_abstract_response())  # outer: composite
        messages.add("decompose", _decompose_response([
            {"own_purpose": "nested lead", "spec": "carries it", "is_leaf": True,
             "realizes_element_id": "lead_motif"},
            {"own_purpose": "nested texture", "spec": "background", "is_leaf": True,
             "realizes_element_id": ""},
        ]))
        messages.add("sibling_abstract", _sibling_abstract_response())  # inner: nested lead
        messages.add("sibling_abstract", _sibling_abstract_response())  # inner: nested texture
        # Sequential build order: outer's "unrelated" leaf is built before
        # the outer loop recurses into the composite child, so the FIRST
        # queued leaf_emit response goes to "unrelated", not to the nested
        # leaf that actually claims the element.
        messages.add("leaf_emit", _emit_response(preset_path="Pads/Distant.fxp"))  # unrelated
        messages.add("leaf_emit", _emit_response(preset_path="Plucks/Snap.fxp"))  # nested lead
        messages.add("leaf_emit", _emit_response())  # nested texture
        client = _FakeClient(messages)

        recurring_context = [{
            "element_id": "lead_motif", "description": "a signature lead line",
            "is_recurrence": False, "prior_realization": None,
        }]
        leaves, all_nodes, realizations, trailing = scheduler.build_tree(
            make_root(), client, client,
            target_section_type="build", duration_s=40.0,
            track_counter=0, max_depth=3,
            recurring_context=recurring_context,
        )
        self.assertIn("lead_motif", realizations)
        self.assertEqual(realizations["lead_motif"]["preset_path"], "Plucks/Snap.fxp")
        self.assertEqual(len(leaves), 3)
        # trailing_summary bubbles up from the composite child's LAST leaf
        # (nested texture), not the outer's own last child's spec alone.
        self.assertIsNotNone(trailing)


class TestRosterRegistryThreading(unittest.TestCase):
    """2026-08-01: the actual point of the instrument-roster fix -- a role
    reused across separate build_tree() calls (i.e. separate sections in
    song_plan.py's real per-section loop) must land on the SAME track,
    minted only once, not a fresh one every time."""

    def test_reused_role_gets_same_track_across_two_build_tree_calls(self):
        messages = _FakeMessages()
        messages.add("decompose", _decompose_response([
            {"own_purpose": "kick section 1", "spec": "x", "is_leaf": True,
             "realizes_element_id": "", "roster_role_id": "kick"},
            {"own_purpose": "hats section 1", "spec": "y", "is_leaf": True,
             "realizes_element_id": "", "roster_role_id": "hats"},
        ]))
        messages.add("decompose", _decompose_response([
            {"own_purpose": "kick section 2", "spec": "z", "is_leaf": True,
             "realizes_element_id": "", "roster_role_id": "kick"},
            {"own_purpose": "hats section 2", "spec": "w", "is_leaf": True,
             "realizes_element_id": "", "roster_role_id": "hats"},
        ]))
        for _ in range(4):
            messages.add("sibling_abstract", _sibling_abstract_response())
        messages.add("leaf_emit", _emit_response(preset_path="Percussion/Kick.fxp"))
        messages.add("leaf_emit", _emit_response(preset_path="Percussion/Hats.fxp"))
        messages.add("leaf_emit", _emit_response(preset_path="Percussion/Kick.fxp"))
        messages.add("leaf_emit", _emit_response(preset_path="Percussion/Hats.fxp"))
        client = _FakeClient(messages)

        roster_registry = {
            "kick": {"description": "the kick", "track_index": None, "last_realization": None},
            "hats": {"description": "the hats", "track_index": None, "last_realization": None},
        }
        track_counter = scheduler._Counter(0)

        leaves1, _, _, _ = scheduler.build_tree(
            make_root(), client, client,
            target_section_type="intro", duration_s=32.0,
            track_counter=track_counter, max_depth=1,
            roster_registry=roster_registry,
        )
        root2 = Node(
            node_id="song/section_1", own_purpose="a second section", spec="x",
            acceptance_criteria=AcceptanceCriteria(structural_facts={}),
            scope_chain=(ScopeLink(level="album", summary="x"),), body=Split(children=()),
        )
        leaves2, _, _, _ = scheduler.build_tree(
            root2, client, client,
            target_section_type="build", duration_s=32.0,
            track_counter=track_counter, max_depth=1,
            roster_registry=roster_registry,
        )

        kick1 = next(l for l in leaves1 if l.body.implementation["roster_role_id"] == "kick")
        kick2 = next(l for l in leaves2 if l.body.implementation["roster_role_id"] == "kick")
        hats1 = next(l for l in leaves1 if l.body.implementation["roster_role_id"] == "hats")
        hats2 = next(l for l in leaves2 if l.body.implementation["roster_role_id"] == "hats")

        self.assertEqual(kick1.body.implementation["track_index"],
                          kick2.body.implementation["track_index"])
        self.assertEqual(hats1.body.implementation["track_index"],
                          hats2.body.implementation["track_index"])
        self.assertNotEqual(kick1.body.implementation["track_index"],
                             hats1.body.implementation["track_index"])
        # only 2 real tracks ever minted (kick, hats), not 4 -- track_counter
        # started at 0, so its next value proves it only advanced twice.
        self.assertEqual(track_counter.next_index, 2)

        # The reusing leaf's spec must say it's a continuation, not a fresh
        # introduction -- reusing the SAME instrument identity, not just a
        # recognizably-similar one.
        self.assertIn("REUSES", kick2.spec)
        self.assertIn("Percussion/Kick.fxp", kick2.spec)
        self.assertIn("IS the song's persistent", kick1.spec)

    def test_cross_section_reusable_role_claimed_twice_in_one_later_section_still_collides(self):
        """2026-08-01, the SECOND real bug found on the same live plan: a
        role legitimately established in an earlier section is genuinely
        reusable -- but nothing stopped it being "reused" by TWO
        simultaneous leaves in a LATER section, since reusable_roles alone
        never gets consumed. The very first fix (this test's sibling above)
        wasn't sufficient by itself; claimed_this_section closes this."""
        messages = _FakeMessages()
        messages.add("decompose", _decompose_response([
            {"own_purpose": "kick section 1", "spec": "x", "is_leaf": True,
             "realizes_element_id": "", "roster_role_id": "kick"},
            {"own_purpose": "other section 1", "spec": "x2", "is_leaf": True,
             "realizes_element_id": "", "roster_role_id": "other"},
        ]))
        messages.add("decompose", _decompose_response([
            {"own_purpose": "kick echo A", "spec": "y", "is_leaf": True,
             "realizes_element_id": "", "roster_role_id": "kick"},
            {"own_purpose": "kick echo B", "spec": "z", "is_leaf": True,
             "realizes_element_id": "", "roster_role_id": "kick"},
        ]))
        for _ in range(4):
            messages.add("sibling_abstract", _sibling_abstract_response())
        messages.add("leaf_emit", _emit_response(preset_path="Percussion/Kick.fxp"))
        messages.add("leaf_emit", _emit_response(preset_path="Other/Thing.fxp"))
        messages.add("leaf_emit", _emit_response(preset_path="Percussion/Kick.fxp"))
        messages.add("leaf_emit", _emit_response(preset_path="Percussion/Kick.fxp"))
        client = _FakeClient(messages)

        roster_registry = {"kick": {"description": "the kick", "track_index": None,
                                     "last_realization": None}}
        track_counter = scheduler._Counter(0)

        leaves1, _, _, _ = scheduler.build_tree(
            make_root(), client, client,
            target_section_type="intro", duration_s=32.0,
            track_counter=track_counter, max_depth=1,
            roster_registry=roster_registry,
        )
        root2 = Node(
            node_id="song/section_1", own_purpose="a later section", spec="x",
            acceptance_criteria=AcceptanceCriteria(structural_facts={}),
            scope_chain=(ScopeLink(level="album", summary="x"),), body=Split(children=()),
        )
        leaves2, _, _, _ = scheduler.build_tree(
            root2, client, client,
            target_section_type="build", duration_s=32.0,
            track_counter=track_counter, max_depth=1,
            roster_registry=roster_registry,
        )
        self.assertEqual(len(leaves2), 2)
        tracks2 = {l.body.implementation["track_index"] for l in leaves2}
        self.assertEqual(len(tracks2), 2)  # never both land on section 1's kick track

    def test_new_role_mid_song_gets_a_fresh_track(self):
        messages = _FakeMessages()
        messages.add("decompose", _decompose_response([
            {"own_purpose": "kick", "spec": "x", "is_leaf": True,
             "realizes_element_id": "", "roster_role_id": "kick"},
            {"own_purpose": "a one-time riser", "spec": "y", "is_leaf": True,
             "realizes_element_id": "", "roster_role_id": "riser_fx"},
        ]))
        for _ in range(2):
            messages.add("sibling_abstract", _sibling_abstract_response())
        messages.add("leaf_emit", _emit_response(preset_path="Percussion/Kick.fxp"))
        messages.add("leaf_emit", _emit_response(preset_path="FX/Riser.fxp"))
        client = _FakeClient(messages)

        roster_registry = {"kick": {"description": "the kick", "track_index": 5,
                                     "last_realization": {"preset_path": "Percussion/Kick.fxp",
                                                           "note_summary": "1 notes, pitch-intervals-from-first [0]"}}}
        track_counter = scheduler._Counter(10)

        leaves, _, _, _ = scheduler.build_tree(
            make_root(), client, client,
            target_section_type="intro", duration_s=32.0,
            track_counter=track_counter, max_depth=1,
            roster_registry=roster_registry,
        )
        kick_leaf = next(l for l in leaves if l.body.implementation["roster_role_id"] == "kick")
        riser_leaf = next(l for l in leaves if l.body.implementation["roster_role_id"] == "riser_fx")
        # kick already had track 5 -- reused, track_counter never touched for it.
        self.assertEqual(kick_leaf.body.implementation["track_index"], 5)
        # riser_fx is brand new -- gets the counter's next value.
        self.assertEqual(riser_leaf.body.implementation["track_index"], 10)
        self.assertEqual(track_counter.next_index, 11)

    def test_within_section_role_collision_gets_a_separate_track_not_shared(self):
        """2026-08-01: real bug found live on the first real song built with
        the roster -- 6 SIMULTANEOUS leaves in one section all claimed the
        same role_id, so 5/6 leaves' real emitted work got silently deleted
        (execute_section_direct.py's non-fresh-track path deletes the
        previous item before adding a new one). Two leaves in the SAME
        section wanting the "same instrument" must never share a track --
        they're simultaneous by construction, not a real recall."""
        messages = _FakeMessages()
        messages.add("decompose", _decompose_response([
            {"own_purpose": "echo mode A", "spec": "x", "is_leaf": True,
             "realizes_element_id": "", "roster_role_id": "theme_echo"},
            {"own_purpose": "echo mode B", "spec": "y", "is_leaf": True,
             "realizes_element_id": "", "roster_role_id": "theme_echo"},
        ]))
        for _ in range(2):
            messages.add("sibling_abstract", _sibling_abstract_response())
        messages.add("leaf_emit", _emit_response(preset_path="Plucks/A.fxp"))
        messages.add("leaf_emit", _emit_response(preset_path="Plucks/B.fxp"))
        client = _FakeClient(messages)

        roster_registry: dict = {}
        track_counter = scheduler._Counter(0)

        leaves, _, _, _ = scheduler.build_tree(
            make_root(), client, client,
            target_section_type="drop", duration_s=32.0,
            track_counter=track_counter, max_depth=1,
            roster_registry=roster_registry,
        )
        self.assertEqual(len(leaves), 2)
        tracks = {l.body.implementation["track_index"] for l in leaves}
        self.assertEqual(len(tracks), 2)  # two DISTINCT tracks, never shared
        # the registry's canonical pointer for "theme_echo" still points at
        # whichever leaf claimed it FIRST -- later sections reusing
        # "theme_echo" should land on that one, not the collision leaf.
        self.assertEqual(roster_registry["theme_echo"]["track_index"],
                          leaves[0].body.implementation["track_index"])

    def test_role_introduced_earlier_this_section_is_not_reusable_by_a_nested_child(self):
        """The deeper case from the same live bug: a role claimed by an
        early sibling must also not be "reusable" by a leaf several levels
        deeper in the SAME section's recursion -- reusable_roles is frozen
        once at the top of the section, before any of this section's own
        leaves run."""
        messages = _FakeMessages()
        messages.add("decompose", _decompose_response([
            {"own_purpose": "first claim", "spec": "x", "is_leaf": True,
             "realizes_element_id": "", "roster_role_id": "theme_echo"},
            {"own_purpose": "nested branch", "spec": "y", "is_leaf": False,
             "realizes_element_id": "", "roster_role_id": ""},
        ]))
        messages.add("sibling_abstract", _sibling_abstract_response())
        messages.add("sibling_abstract", _sibling_abstract_response())
        messages.add("decompose", _decompose_response([
            {"own_purpose": "nested claim of the same role", "spec": "z", "is_leaf": True,
             "realizes_element_id": "", "roster_role_id": "theme_echo"},
            {"own_purpose": "something else", "spec": "w", "is_leaf": True,
             "realizes_element_id": "", "roster_role_id": "something_else"},
        ]))
        messages.add("sibling_abstract", _sibling_abstract_response())
        messages.add("sibling_abstract", _sibling_abstract_response())
        messages.add("leaf_emit", _emit_response(preset_path="Plucks/First.fxp"))
        messages.add("leaf_emit", _emit_response(preset_path="Plucks/Nested.fxp"))
        messages.add("leaf_emit", _emit_response(preset_path="Plucks/Other.fxp"))
        client = _FakeClient(messages)

        roster_registry: dict = {}
        leaves, _, _, _ = scheduler.build_tree(
            make_root(), client, client,
            target_section_type="drop", duration_s=32.0,
            track_counter=0, max_depth=2,
            roster_registry=roster_registry,
        )
        self.assertEqual(len(leaves), 3)
        echo_leaves = [l for l in leaves if l.body.implementation["roster_role_id"] == "theme_echo"]
        self.assertEqual(len(echo_leaves), 2)
        self.assertNotEqual(echo_leaves[0].body.implementation["track_index"],
                             echo_leaves[1].body.implementation["track_index"])


class TestSiblingContextThreading(unittest.TestCase):
    """2026-07-31: the actual fix this rewrite exists for -- a sibling's
    spec must carry the PREVIOUS sibling's real realized preset/notes and
    its own decided abstract, not just prose invented in the shared
    skeleton call."""

    def test_second_leaf_spec_carries_first_leafs_real_realization_and_abstract(self):
        messages = _FakeMessages()
        messages.add("decompose", _decompose_response([
            {"own_purpose": "bass", "spec": "a bassline", "is_leaf": True,
             "realizes_element_id": ""},
            {"own_purpose": "lead", "spec": "a lead line", "is_leaf": True,
             "realizes_element_id": ""},
        ]))
        messages.add("sibling_abstract", _sibling_abstract_response("sits low, anchors the harmony"))
        messages.add("sibling_abstract", _sibling_abstract_response("sits a third above the bass, syncopated"))
        messages.add("leaf_emit", _emit_response(
            preset_path="Basses/Deep Sub.fxp",
            notes=[{"pitch": 36, "velocity": 100, "start_beat": 0, "length_beats": 4}],
        ))
        messages.add("leaf_emit", _emit_response(preset_path="Plucks/Metallic.fxp"))
        client = _FakeClient(messages)

        leaves, _, _, trailing = scheduler.build_tree(
            make_root(), client, client,
            target_section_type="intro", duration_s=32.0,
            track_counter=0, max_depth=2,
        )
        bass_leaf = next(l for l in leaves if l.own_purpose == "bass")
        lead_leaf = next(l for l in leaves if l.own_purpose == "lead")

        # The lead leaf's own spec (what leaf_emit actually reads verbatim)
        # must name the bass leaf's real preset and note pattern, not just
        # "a bassline".
        self.assertIn("Basses/Deep Sub.fxp", lead_leaf.spec)
        self.assertIn("pitch-intervals-from-first", lead_leaf.spec)
        # And its own decided relationship-to-siblings abstract.
        self.assertIn("sits a third above the bass, syncopated", lead_leaf.spec)
        # The first leaf has no predecessor -- nothing to fabricate.
        self.assertNotIn("Plucks/Metallic.fxp", bass_leaf.spec)
        # trailing_summary bubbles up as the LAST leaf's real realization.
        self.assertEqual(trailing["preset_path"], "Plucks/Metallic.fxp")


if __name__ == "__main__":
    unittest.main()
