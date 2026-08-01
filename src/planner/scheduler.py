"""The real recursive decompose -> emit chain (plan §11 stage 4's actual
core). build_section() (the original, single-level version) proved
decompose -> emit chains for real on a "build" section: 4 model-decided
leaves, no human picking the structure. It never actually recursed,
though -- its own decompose() prompt forced every child to be leaf-sized
("concrete enough to hand to a translation-only model with no further
creative decision"), so there was never a child marked as still-composite
to recurse into. decompose.py now asks the model to judge is_leaf
honestly per child instead of assuming it; build_tree() is what actually
acts on that -- the first real multi-level recursion in this codebase.

What this module does NOT do, on purpose (same architectural gap as
build_section() before it, and leaf_emit.py before that): execute the
emitted ops against REAPER. No standalone client exists for the ~150
reaper-mcp tools outside a real MCP session. build_tree() returns a fully
planned tree (every leaf's Leaf.implementation populated, every Split's
children populated, review_state still PENDING everywhere) for the
controlling MCP-capable session to execute, then fold results back in
with src/planner/review.py.
"""
from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent.parent
sys.path.insert(0, str(ROOT / "scripts"))

from leaf_emit import emit_leaf_implementation  # noqa: E402

from planner import decompose as decompose_mod  # noqa: E402
from planner.node import AcceptanceCriteria, Leaf, ModelTier, Node, ScopeLink, Split  # noqa: E402

FALLBACK_PRESET_PATH = "Plucks/Nice Pluck 1.fxp"  # confirmed-working live,
                                  # repeatedly, this session -- not a
                                  # theoretical "should be safe" guess.


def _fallback_implementation(track_index: int, duration_s: float, tempo_bpm: float,
                              error: str) -> dict:
    """2026-07-31: real live finding -- one recurring element's spec shape
    (dense, precisely-worded, e.g. "pick exactly one of N mechanisms...")
    reliably exhausted emit_leaf_implementation's full retry+fallback-model
    budget on SEVERAL different leaves across a real song build, even after
    three separate real fixes to the emission path (a genuine prompt
    contradiction, a missing note-key validation gap, and a final
    radically-simplified last attempt) each measurably improved but didn't
    fully solve it. Before this, ANY leaf exhausting its budget killed the
    ENTIRE tree build (build_leaf_child's caller re-raises) -- one stubborn
    leaf blocking a whole song is worse than one placeholder leaf that's
    clearly marked for a human to re-emit by hand later (same philosophy as
    plan §7.4 escalation: surface it, don't silently ship it, but don't
    block everything else either). A plain one-note-per-beat pattern on a
    confirmed-working preset is audible and inoffensive, not correct --
    `needs_reemit` on the returned dict is the durable marker a later pass
    (or a human) uses to find and fix every leaf that took this path."""
    duration_beats = duration_s * tempo_bpm / 60.0
    notes = [
        {"pitch": 60, "velocity": 70, "start_beat": float(b), "length_beats": 1.0}
        for b in range(max(1, int(duration_beats)))
    ]
    return {
        "ops": [
            {"tool": "apply_surge_preset",
             "args": {"track_index": track_index, "fx_index": 0, "preset_path": FALLBACK_PRESET_PATH}},
            {"tool": "create_midi_item",
             "args": {"track_index": track_index, "position": 0, "length": duration_s}},
            {"tool": "add_midi_notes_batch",
             "args": {"track_index": track_index, "item_index": 0, "notes": notes}},
        ],
        "source": "FALLBACK (emit_leaf_implementation exhausted every attempt)",
        "needs_reemit": True,
        "emit_error": error,
    }


DEFAULT_MAX_DEPTH = 3  # plan §6: "every run needs max_depth... or nodes spin
                        # and credits evaporate" -- never enforced anywhere
                        # before this; a hard cap here is that enforcement.


class MaxDepthExceeded(RuntimeError):
    pass


def build_section(root: Node, decompose_client, emit_client, *,
                   target_section_type: str, duration_s: float,
                   track_start_index: int,
                   tempo_bpm: float = 120.0, time_signature_numerator: int = 4) -> list[Node]:
    """The original single-level entry point, kept for backward
    compatibility with build_section_proof.py -- equivalent to calling
    build_tree() with max_depth=1: the root decomposes once, and any
    child that comes back with is_leaf=false raises MaxDepthExceeded
    (fails loud rather than silently mistreating a composite child as a
    leaf) instead of being recursed into. New code wanting real multi-
    level trees should call build_tree() directly with a higher
    max_depth."""
    leaves, _, _, _ = build_tree(
        root, decompose_client, emit_client,
        target_section_type=target_section_type, duration_s=duration_s,
        track_counter=_Counter(track_start_index), max_depth=1,
        tempo_bpm=tempo_bpm, time_signature_numerator=time_signature_numerator,
    )
    return leaves


class _Counter:
    """Sequential track allocation threaded through the recursion -- every
    leaf anywhere in the tree needs a distinct track, regardless of how
    deep it sits, so this can't just be a per-call local variable."""
    def __init__(self, start: int):
        self.next_index = start

    def take(self) -> int:
        i = self.next_index
        self.next_index += 1
        return i


def _note_summary(notes: list[dict]) -> str:
    """Compact, register-independent description of a note pattern's shape
    -- pitches relative to the pattern's own first note, so the 'same'
    motif transposed to a different register still summarizes
    recognizably. Deliberately not a full musical analysis, just enough
    for a later recurrence prompt (decompose.py's recurring_context) to
    reason about what it's being asked to vary."""
    if not notes:
        return "(no notes)"
    ordered = sorted(notes, key=lambda n: n.get("start_beat", 0))
    base = ordered[0].get("pitch", 60)
    intervals = [n.get("pitch", 60) - base for n in ordered]
    suffix = "..." if len(intervals) > 16 else ""
    return f"{len(ordered)} notes, pitch-intervals-from-first {intervals[:16]}{suffix}"


def _extract_realization(child: Node) -> dict:
    """What a leaf that realizes a recurring element actually chose --
    recorded so a LATER section's recurrence of the same element can be
    told what it's varying from, not just the element's abstract
    description."""
    ops = child.body.implementation.get("ops", [])
    preset_op = next((op for op in ops if op["tool"] == "apply_surge_preset"), None)
    notes_op = next((op for op in ops if op["tool"] == "add_midi_notes_batch"), None)
    return {
        "preset_path": preset_op["args"]["preset_path"] if preset_op else None,
        "note_summary": _note_summary(notes_op["args"]["notes"]) if notes_op else None,
    }


def _augment_spec_for_element(spec_text: str, element: dict) -> str:
    """Bakes the recurrence instruction straight into the leaf's own spec
    text -- deliberately NOT a change to leaf_emit.py's prompt or call
    signature, since node.spec is already what it reads verbatim. Keeps
    the recurring-element mechanism entirely a scheduler/decompose-level
    concern."""
    if element.get("is_recurrence") and element.get("prior_realization"):
        prior = element["prior_realization"]
        return (
            f"{spec_text} This leaf realizes recurring element "
            f"'{element['element_id']}' ({element['description']}) -- a "
            f"RECALL, previously realized as preset "
            f"'{prior.get('preset_path')}' playing note pattern "
            f"{prior.get('note_summary')}. Vary it (register, rhythm, a "
            f"different instrument on the same notes, added processing, or "
            f"some combination) while keeping it recognizably a callback, "
            f"not a literal repeat."
        )
    return (
        f"{spec_text} This leaf realizes recurring element "
        f"'{element['element_id']}' ({element['description']}) -- its "
        f"FIRST appearance in the song; later sections will recall it, so "
        f"make its identity clear and memorable."
    )


def _augment_spec_with_sibling_context(spec_text: str, own_abstract: str | None,
                                        next_abstract: str | None,
                                        prev_realization: dict | None) -> str:
    """2026-07-31 generalization of _augment_spec_for_element: every leaf
    gets this now, not just recurring-element carriers. own_abstract is
    this child's own musical-relationship abstract from
    decompose.plan_sibling_abstracts(); next_abstract is the following
    sibling's abstract (from the same pass); prev_realization is whatever
    the immediately preceding sibling actually built -- a leaf's own
    _extract_realization() output, or a composite subtree's bubbled-up
    trailing summary (same shape), whichever the previous child produced.
    All three are optional (a node's first/last child, or a node with only
    one child, legitimately has fewer of these than a middle child does)."""
    parts = [spec_text]
    if own_abstract:
        parts.append(f"Your relationship to your siblings: {own_abstract}")
    if prev_realization:
        parts.append(
            f"The sibling immediately before you actually ended on preset "
            f"'{prev_realization.get('preset_path')}' playing this note "
            f"pattern: {prev_realization.get('note_summary')} -- your own "
            f"opening should feel like it grew out of that, not an "
            f"unrelated part."
        )
    if next_abstract:
        parts.append(
            f"The sibling right after you: {next_abstract} -- set up a "
            f"real handoff into it."
        )
    return " ".join(parts)


def _augment_spec_for_roster_role(spec_text: str, role_id: str, is_new: bool,
                                   prior_realization: dict | None) -> str:
    """2026-08-01: the instrument-roster fix (real user finding: every leaf
    got a brand-new track, so nothing recognizable persisted across a song
    the way a real record's kick is basically the same track throughout).
    A DIFFERENT axis from _augment_spec_for_element above -- that one
    explicitly allows a motif to migrate to a different instrument; this
    one guarantees the opposite: same track, same instrument identity,
    every time role_id is reused, even though what it plays changes."""
    if is_new or not prior_realization:
        return (
            f"{spec_text} This leaf IS the song's persistent {role_id!r} "
            f"instrument -- its FIRST appearance. This exact track/preset "
            f"identity will be reused by later sections whenever they need "
            f"this same instrument, so make its identity clear and "
            f"consistent, not a one-off choice."
        )
    return (
        f"{spec_text} This leaf REUSES the song's persistent {role_id!r} "
        f"instrument -- the SAME track, same instrument identity as "
        f"before (previously played preset "
        f"'{prior_realization.get('preset_path')}' with note pattern "
        f"{prior_realization.get('note_summary')}). Keep that same core "
        f"identity/preset; only change what it plays here (notes/rhythm) "
        f"to fit this section, unless the spec above explicitly calls for "
        f"the instrument itself to evolve."
    )


def build_tree(node: Node, decompose_client, emit_client, *,
                target_section_type: str, duration_s: float,
                track_counter: _Counter | int, max_depth: int = DEFAULT_MAX_DEPTH,
                depth: int = 0,
                recurring_context: list[dict] | None = None,
                sibling_context: dict | None = None,
                roster_registry: dict[str, dict] | None = None,
                reusable_roles: frozenset[str] | None = None,
                claimed_this_section: set[str] | None = None,
                tempo_bpm: float = 120.0, time_signature_numerator: int = 4,
                ) -> tuple[list[Node], list[Node], dict, dict | None]:
    """Recursively decomposes `node` for real, emitting a real
    implementation for every leaf reached along the way -- at whatever
    depth it's actually reached, not assumed to be depth 1.

    Returns (leaves, all_nodes, element_realizations, trailing_summary):
    `leaves` is every Leaf-shaped Node built (implementation populated,
    ready to execute); `all_nodes` is every node touched including
    intermediate Split nodes (for persisting the whole tree, not just its
    leaves); `element_realizations` (2026-07-27) maps element_id ->
    {node_id, preset_path, note_summary} for every recurring element
    actually realized anywhere in this call's subtree -- the caller
    (scripts/song_plan.py) merges this into a song-wide registry so a
    LATER section's recurrence of the same element knows what it's
    varying from. `trailing_summary` (new 2026-07-31) is what this
    subtree's LAST child actually ended on -- its own realization if that
    child was a leaf, or that child's own bubbled-up trailing_summary if
    it was itself composite -- so a sibling one level up can hand real
    audio data forward exactly the way a plain leaf does (None if this
    subtree built no leaves at all). Mutates `node.body` into a Split
    referencing its immediate children's node_ids.

    Every child at this level is now built SEQUENTIALLY, in skeleton
    order (2026-07-31 rewrite, generalizing arc.py's proven 3-pass
    skeleton -> sequential-abstract -> sequential-concretize design down
    from arc->sections to every Split node's own children): the original
    version emitted sibling leaves concurrently via a ThreadPoolExecutor,
    so no leaf ever saw what a sibling actually played, only its prose
    description in the shared skeleton call -- real user listening
    feedback traced unrelated-sounding siblings within one section
    directly to this. sibling_context (only set when THIS node is itself
    a composite child of a parent's own concretize pass) is threaded into
    this call's own decompose() so a nested section's children are
    written with real knowledge of where their parent sits among ITS
    siblings, not just the parent's own spec text.

    recurring_context propagation is deliberately shallow, not threaded to
    arbitrary depth: elements unclaimed by any leaf child at this level are
    handed to at most the FIRST still-composite (is_leaf=false) child one
    level down, then dropped (logged, not silently) if still unclaimed
    after that. A real recurring element being buried 3+ levels deep in a
    section's tree is rare enough in practice that deeper propagation
    would add real complexity for a case that hasn't come up -- flagged
    here rather than silently building it out further than it's been
    needed.

    roster_registry (new 2026-08-01): {role_id: {description, track_index,
    last_realization}}, threaded through the recursion EXACTLY like
    track_counter -- one shared mutable dict across the whole song (the
    caller, scripts/song_plan.py, passes the same object into every
    section's build_tree() call), not per-call state. Unlike
    recurring_context, this is never "consumed" or scoped down -- every
    leaf at any depth sees and can add to the same registry, since a
    persistent instrument can legitimately be introduced or reused at any
    point in the tree. Defaults to a fresh empty dict when not given, so
    existing callers (build_section(), any proof script not using the
    roster feature) are unaffected -- they simply get no cross-call reuse.

    reusable_roles (2026-08-01, real bug found live on the first real song
    built with the roster feature: 6 leaves within ONE section all claimed
    role_id 'theme_echo', each deleting the previous one's MIDI item off
    the shared track since every leaf within a section is simultaneous by
    construction -- 5 of 6 leaves' real API-paid-for work silently lost.
    Fixed once already with reusable_roles below -- and STILL reproduced a
    second way on the same live plan: a role already legitimately
    established in an EARLIER section is correctly "reusable," but nothing
    stopped it from being reused more than once WITHIN the current
    section, e.g. two leaves 40s apart in track-allocation history but
    simultaneous in this section both correctly finding it "reusable" and
    colliding anyway).

    A role can only be safely REUSED (same track, no new allocation) if it
    was already realized in an EARLIER, already-built section, AND this is
    the FIRST leaf to claim it within the CURRENT section -- a role, once
    claimed by any leaf in this section (whether that claim was a genuine
    reuse or a brand-new mint), is unconditionally off-limits to every
    other leaf in this same section; a second claim always gets its own
    fresh track, no exceptions. reusable_roles is frozen (whatever
    roster_registry already contains) once, at depth 0 for a given
    section, and threaded unchanged through that section's own recursion.
    claimed_this_section is a plain mutable set doing the actual per-
    section consumption -- also created fresh only at depth 0, then
    threaded and mutated in place through the whole section's recursion,
    same shared-object pattern as roster_registry itself.
    """
    if isinstance(track_counter, int):
        track_counter = _Counter(track_counter)
    if roster_registry is None:
        roster_registry = {}
    if reusable_roles is None:
        # Only computed here (the top-level call for THIS section) -- a
        # role introduced anywhere else in this same section's recursion
        # after this point is deliberately NOT added to this frozen set,
        # even though it lands in roster_registry, so it reads as
        # not-yet-reusable for the rest of this section's build.
        reusable_roles = frozenset(
            rid for rid, entry in roster_registry.items()
            if entry.get("track_index") is not None
        )
    if claimed_this_section is None:
        claimed_this_section = set()
    if depth >= max_depth:
        raise MaxDepthExceeded(
            f"{node.node_id} needs to split at depth {depth}, but max_depth="
            f"{max_depth} -- either the tree is genuinely too deep for this "
            f"run's budget (plan §6), or decompose is over-splitting"
        )

    roster_context = [
        {"role_id": rid, "description": r["description"]}
        for rid, r in roster_registry.items()
    ]
    raw_children = decompose_mod.decompose(
        node, decompose_client, duration_s=duration_s, recurring_context=recurring_context,
        sibling_context=sibling_context, roster_context=roster_context,
        tempo_bpm=tempo_bpm, time_signature_numerator=time_signature_numerator,
        force_leaf=(depth == max_depth - 1),
    )

    leaves: list[Node] = []
    all_nodes: list[Node] = []
    child_ids: list[str] = []
    element_realizations: dict = {}

    context_by_id = {e["element_id"]: e for e in (recurring_context or [])}
    claimed_ids = {c["realizes_element_id"] for c in raw_children if c["realizes_element_id"]}
    unclaimed = [e for eid, e in context_by_id.items() if eid not in claimed_ids]

    abstracts = (
        decompose_mod.plan_sibling_abstracts(node, raw_children, decompose_client)
        if len(raw_children) > 1 else [""] * len(raw_children)
    )

    consumed_unclaimed = False
    prev_realization: dict | None = None
    for i, spec in enumerate(raw_children):
        child_id = f"{node.node_id}/child_{i}"
        child_ids.append(child_id)
        own_abstract = abstracts[i] if i < len(abstracts) else None
        next_abstract = abstracts[i + 1] if i + 1 < len(abstracts) else None

        if spec["is_leaf"]:
            role_id = spec["roster_role_id"]
            if role_id in claimed_this_section:
                # Unconditional collision -- this role was ALREADY claimed
                # by some other leaf earlier in this same section (whether
                # that claim was itself a genuine cross-section reuse or a
                # brand-new mint doesn't matter here): every leaf within one
                # section is simultaneous by construction, so a second claim
                # can never share that track, full stop.
                track_index = track_counter.take()
                is_new_role_realization = True
                owns_registry_slot = False
                role_entry = roster_registry.get(role_id, {})
                prior_track = role_entry.get("track_index")
                print(
                    f"  [roster collision] {child_id} claimed {role_id!r}, "
                    f"already claimed by another leaf earlier in this same "
                    f"section (track {prior_track}) -- gave it its own track "
                    f"({track_index}) instead of colliding."
                )
            else:
                role_entry = roster_registry.get(role_id)
                can_reuse = (
                    role_id in reusable_roles and role_entry is not None
                    and role_entry["track_index"] is not None
                )
                owns_registry_slot = True
                if can_reuse:
                    track_index = role_entry["track_index"]
                    is_new_role_realization = False
                else:
                    track_index = track_counter.take()
                    is_new_role_realization = True
                    if role_entry is None:
                        role_entry = {"description": spec["own_purpose"], "track_index": None,
                                      "last_realization": None}
                        roster_registry[role_id] = role_entry
                    role_entry["track_index"] = track_index
                claimed_this_section.add(role_id)

            element_id = spec["realizes_element_id"] or None
            spec_text = spec["spec"]
            if element_id and element_id in context_by_id:
                spec_text = _augment_spec_for_element(spec_text, context_by_id[element_id])
            spec_text = _augment_spec_with_sibling_context(
                spec_text, own_abstract, next_abstract, prev_realization,
            )
            spec_text = _augment_spec_for_roster_role(
                spec_text, role_id, is_new_role_realization, role_entry.get("last_realization"),
            )
            child = Node(
                node_id=child_id,
                own_purpose=spec["own_purpose"],
                spec=(
                    f"{spec_text} (track_index={track_index}, fx_index=0, "
                    f"duration {duration_s}s at {tempo_bpm:.0f}bpm/"
                    f"{time_signature_numerator}-4)"
                ),
                acceptance_criteria=AcceptanceCriteria(
                    target_section_type=target_section_type,
                    max_measured_distance=4.0,
                    max_embedding_distance=0.85,
                ),
                scope_chain=node.scope_chain + (
                    ScopeLink(level="section", summary=node.own_purpose),
                ),
                body=Leaf(implementation={}),
                assigned_model=ModelTier.HAIKU,
                prominence=spec.get("prominence", "midground"),
            )
            try:
                implementation = emit_leaf_implementation(
                    child, emit_client, duration_s=duration_s,
                    tempo_bpm=tempo_bpm, time_signature_numerator=time_signature_numerator,
                )
            except RuntimeError as e:
                implementation = _fallback_implementation(track_index, duration_s, tempo_bpm, str(e))
            child.body.implementation.update(implementation)
            child.body.implementation["track_index"] = track_index
            child.body.implementation["roster_role_id"] = role_id

            leaves.append(child)
            all_nodes.append(child)
            realization = _extract_realization(child)
            if owns_registry_slot:
                role_entry["last_realization"] = realization
            prev_realization = realization
            if element_id and element_id in context_by_id:
                element_realizations[element_id] = {"node_id": child.node_id, **realization}
                element = context_by_id[element_id]
                prior = element.get("prior_realization")
                if element.get("is_recurrence") and prior and (
                    prior.get("preset_path") == realization["preset_path"]
                    and prior.get("note_summary") == realization["note_summary"]
                ):
                    print(
                        f"  [recurrence flag] {child_id} realizes {element_id!r} "
                        f"IDENTICALLY to its prior occurrence (same preset+note "
                        f"pattern) -- the 'vary it' guidance was ignored; not a "
                        f"failure (recurrence is encouraged, not forced), just "
                        f"worth noticing."
                    )
        else:
            child = Node(
                node_id=child_id,
                own_purpose=spec["own_purpose"],
                spec=spec["spec"],
                acceptance_criteria=AcceptanceCriteria(structural_facts={}),
                scope_chain=node.scope_chain + (
                    ScopeLink(level="section", summary=node.own_purpose),
                ),
                body=Split(children=()),
                prominence=spec.get("prominence", "midground"),
            )
            child_recurring = None
            if unclaimed and not consumed_unclaimed:
                child_recurring = unclaimed
                consumed_unclaimed = True  # hand unclaimed elements down at most once
            child_sibling_context = {
                "own_abstract": own_abstract,
                "prev_realization": prev_realization,
                "next_abstract": next_abstract,
            }
            sub_leaves, sub_all, sub_realizations, sub_trailing = build_tree(
                child, decompose_client, emit_client,
                target_section_type=target_section_type, duration_s=duration_s,
                track_counter=track_counter, max_depth=max_depth, depth=depth + 1,
                recurring_context=child_recurring,
                sibling_context=child_sibling_context,
                roster_registry=roster_registry, reusable_roles=reusable_roles,
                claimed_this_section=claimed_this_section,
                tempo_bpm=tempo_bpm, time_signature_numerator=time_signature_numerator,
            )
            leaves += sub_leaves
            all_nodes.append(child)
            all_nodes += sub_all
            element_realizations.update(sub_realizations)
            prev_realization = sub_trailing

    if unclaimed and not consumed_unclaimed:
        for e in unclaimed:
            print(
                f"  [recurrence flag] element {e['element_id']!r} was scheduled "
                f"for {node.node_id} but no child (leaf or further split) "
                f"claimed it -- dropped for this section."
            )

    node.body = Split(children=tuple(child_ids))
    return leaves, all_nodes, element_realizations, prev_realization
