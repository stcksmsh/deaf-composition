"""Arc planning (plan §6 root tier: "root + section thinking, top
integration reviews") -- the piece nothing before this session touched:
deciding a whole song's section sequence (how many sections, what order,
what type each is, how long each runs) before any section-level
decompose() runs. Every section built so far (intro/build/drop) was
hand-picked -- a human chose target_section_type and duration_s per call --
never planned as a whole song. This module is the first real Fable-tier
consumer of node.py's ModelTier enum (FABLE is defined there but has never
been assigned by any code until this).

Design intentionally gives the model real creative freedom: no required
section-type sequence, no required drop, no forced duration variety --
those constraints live in the prompt as soft guidance only. The one hard
constraint (sections must actually differ from their recent predecessors)
is deliberately NOT enforced here at plan time -- it's checked afterward
against real rendered audio by review.review_arc_contrast, matching this
project's whole "steer by measurement, not by upfront rule" philosophy.

2026-07-31 rewrite, following real user listening feedback on a full song
built under the original single-call design: every section's `spec` used
to be invented in the SAME tool call as every other section's, simultaneously,
with zero information passed between them. The user's diagnosis, confirmed
by reading scheduler.py/song_plan.py: section N's decompose() call only ever
saw the ALBUM-level one-liner, never what section N-1 actually decided --
so every seam was a coin-flip discontinuity, not an occasional deliberate
contrast. That's now split into three passes instead of one:

1. plan_arc_skeleton() -- the one true whole-arc decision (how many
   sections, order, type, duration, recurring elements). This genuinely
   needs one mind seeing the whole song at once, same as before.
2. _plan_section_abstracts() -- SEQUENTIAL, one call per section in
   timeline order. Each section sees the album brief, its own skeleton
   slot, the immediately preceding section's just-decided abstract, and a
   cheap compressed one-line summary of every OTHER section's skeleton
   (long-range awareness without a second full pass over them).
3. _plan_section_specs_concretize() -- SEQUENTIAL again. Each section sees
   its own pass-1 abstract, the NEXT section's pass-1 abstract (so it can
   set up a real handoff instead of guessing), and the PREVIOUS section's
   already-finalized concrete spec from this same pass (so its opening
   genuinely continues from something real, not another abstract).

Two passes, not "any number of times": plan §6's own termination-economics
rule ("every run needs max_depth/max_iterations_per_node/a convergence
threshold, or nodes spin and credits evaporate") applies here too -- an
open-ended refinement loop has no convergence criterion and diminishing
returns per round, so this is fixed at 2. Backward influence (a finale
resolving something set up in the intro) is deliberately NOT folded into
this sequential pass -- that's what plan §3.4/§3.5's declared long-range
NeighborEdge + provisional-target + revisit-on-the-way-up machinery is
for, a rare root-tier decision, not something every section needs to
solve for itself.

plan_arc()'s external contract (return shape, key names) is UNCHANGED by
this rewrite -- callers (song_plan.py, arc_proof.py) don't need to change.

Also: time_signature_numerator is no longer a model decision (real user
feedback: the previous run's 5/4 "didn't help" and non-4/4 meters should
be locked back to 4/4; tempo_bpm remains a real free creative choice).
Always 4 now, kept as a dict key so nothing downstream that already reads
it needs to change.
"""
from __future__ import annotations

import json

MODEL = "claude-opus-5"  # prototype tier for faster/cheaper iteration while
                          # this module is being built out; swap to whatever
                          # model string node.py's ModelTier.FABLE resolves
                          # to once that tier is actually wired up anywhere
                          # (it currently isn't -- see node.py's own
                          # docstring: "Never assign FABLE inside the hot
                          # loop" -- the enum has never been assigned by any
                          # code before this module).

SECTION_MODEL = "claude-sonnet-5"  # per-section abstract/concretize passes
                                    # (plan §6 mid-tree tier) -- sequential
                                    # and one call per section per pass, so
                                    # this runs at real volume; Opus/Fable
                                    # stays reserved for the single whole-arc
                                    # skeleton call above.

TIME_SIGNATURE_NUMERATOR = 4  # locked (2026-07-31, real user feedback on a
                               # 5/4 song: "the strange timescale doesn't
                               # help it"). bpm stays a free creative choice.

ARC_TOOL = {
    "name": "plan_arc",
    "description": (
        "Plan the SKELETON of one song's arc: how many sections, what "
        "order, what type each is, and how long each runs. Real creative "
        "freedom -- no required sequence, no required drop at all, any "
        "order or repeats of existing reference types. Each section's full "
        "creative content (spec) is decided in a SEPARATE, later, "
        "sequential pass that lets each section actually know what its "
        "neighbors decided -- don't try to fully compose any section here, "
        "just its role, type, and shape. Contrast between sections is "
        "checked later against real rendered audio, not enforced by this "
        "plan -- don't over-engineer artificial variety here."
    ),
    "input_schema": {
        "type": "object",
        "properties": {
            "tempo_bpm": {
                "type": "number",
                "description": (
                    "This song's tempo, in beats per minute -- your own "
                    "creative call, not fixed. Pick whatever actually serves "
                    "the piece (a slow ballad might want 70bpm, a driving "
                    "track 140bpm). Must be between 40 and 220."
                ),
            },
            "sections": {
                "type": "array",
                "minItems": 1,
                "items": {
                    "type": "object",
                    "properties": {
                        "own_purpose": {
                            "type": "string",
                            "description": (
                                "This section's job in the arc, in its own "
                                "words -- a skeleton-level intent (e.g. "
                                "'first full-force realization of the "
                                "motif'), not the full creative spec. The "
                                "full spec is written afterward by a "
                                "separate sequential pass that can see this "
                                "section's actual neighbors."
                            ),
                        },
                        "target_section_type": {
                            "type": "string",
                            "description": (
                                "One of the reference library's existing "
                                "types (intro/build/drop/breakdown/outro), "
                                "or a new folder-driven type if the "
                                "reference library has grown one -- used "
                                "only as a light outlier sanity check "
                                "later, not a mold to match."
                            ),
                        },
                        "duration_s": {
                            "type": "number",
                            "description": (
                                "Section length in seconds. Cells are ~40s "
                                "soft default; a section can span multiple "
                                "cells (e.g. 80s = 2 cells). High-intensity/"
                                "climax sections should default toward the "
                                "SHORTER end -- a sustained climax loses "
                                "potency."
                            ),
                        },
                        "locked_grid": {
                            "type": "boolean",
                            "description": (
                                "true ONLY if this section is a locked-grid/"
                                "hypnotic-groove type whose staying static "
                                "past ~40s is the point, not an accident. "
                                "Requires grid_justification."
                            ),
                        },
                        "grid_justification": {
                            "type": "string",
                            "description": (
                                "Required, non-empty, real reason when "
                                "locked_grid is true -- state why this "
                                "section needs to stay static longer than "
                                "the soft cap. Empty string otherwise."
                            ),
                        },
                    },
                    "required": [
                        "own_purpose", "target_section_type",
                        "duration_s", "locked_grid", "grid_justification",
                    ],
                },
            },
            "recurring_elements": {
                "type": "array",
                "description": (
                    "Optional (empty array is fine): elements that recur "
                    "across sections, varied but recognizable, instead of "
                    "every section being a self-contained, unrelated 40s "
                    "window. Real user finding this exists to fix: a song "
                    "with none of these reads as 'a melange of windows,' "
                    "not a song."
                ),
                "items": {
                    "type": "object",
                    "properties": {
                        "element_id": {
                            "type": "string",
                            "description": "Short unique slug, e.g. 'lead_motif_a'.",
                        },
                        "description": {
                            "type": "string",
                            "description": (
                                "What makes this recognizable across "
                                "occurrences -- can be timbral (the same "
                                "instrument/patch coming back), thematic "
                                "(the same melodic/rhythmic shape on a "
                                "DIFFERENT instrument), or both. Specific "
                                "enough that a section-level decompose call "
                                "later, seeing only this text, could "
                                "recognize when it's supposed to carry this "
                                "element."
                            ),
                        },
                        "section_indices": {
                            "type": "array",
                            "items": {"type": "integer"},
                            "description": (
                                "Ordered list of section indices (into the "
                                "sections array above) this element appears "
                                "in -- at least 2 (a 'recurring' element "
                                "that only appears once isn't recurring). "
                                "First index is the introduction; later "
                                "ones are recalls."
                            ),
                        },
                    },
                    "required": ["element_id", "description", "section_indices"],
                },
            },
            "roster": {
                "type": "array",
                "description": (
                    "The song's persistent instrument roster (2026-08-01): "
                    "a small set of named identities, each realized as ONE "
                    "REAPER track reused throughout the whole song, instead "
                    "of every section inventing fresh instruments. This is "
                    "a DIFFERENT concern from recurring_elements above -- "
                    "recurring_elements is about the same MOTIF recurring, "
                    "even on a different instrument; roster is about the "
                    "same INSTRUMENT/TRACK persisting, even playing "
                    "different notes each time. Any human-required roles "
                    "given below MUST appear here verbatim; add as many "
                    "more as this song's concept genuinely needs (typically "
                    "a handful) -- no hard cap, but a roster bloated with "
                    "roles that only ever appear once defeats the point."
                ),
                "items": {
                    "type": "object",
                    "properties": {
                        "role_id": {
                            "type": "string",
                            "description": "Short unique slug, e.g. 'kick', 'sub_bass', 'lead_arp'.",
                        },
                        "description": {
                            "type": "string",
                            "description": (
                                "What this persistent identity IS, "
                                "musically/timbrally -- specific enough "
                                "that a later section-level decompose call, "
                                "seeing only this text, can recognize when "
                                "its own part should bind to this role."
                            ),
                        },
                    },
                    "required": ["role_id", "description"],
                },
            },
        },
        "required": ["tempo_bpm", "sections", "recurring_elements", "roster"],
    },
}


def _validate_tempo(tempo_bpm) -> float:
    """tempo_bpm is a real per-song creative call (2026-07-29, real user
    request to stop hardcoding 120bpm everywhere) -- no double-encoding
    recovery needed since it's a plain scalar, not a nested structure, but
    the model can still return it as a numeric string (observed on other
    scalar fields elsewhere in this project), so coerce before
    range-checking rather than raising on a merely-stringified number."""
    try:
        tempo_bpm = float(tempo_bpm)
    except (TypeError, ValueError):
        raise TypeError(f"tempo_bpm was not a number: {tempo_bpm!r}")
    if not (40 <= tempo_bpm <= 220):
        raise ValueError(f"tempo_bpm must be between 40 and 220, got {tempo_bpm!r}")
    return tempo_bpm


def _validate(sections) -> list[dict]:
    """Two distinct string-encoding failure modes observed live against
    this module's real (long, multi-paragraph) prompt -- confirmed
    empirically, not assumed:

    1. decompose._validate's original quirk (whole tool input
       double-encoded as a JSON string) -- handled the same way, by
       json.loads()-ing the string directly.
    2. A DIFFERENT failure hit only with arc.py's fuller prompt, not
       decompose's shorter one: the model leaks a raw tool-call parameter
       tag into the string value itself, e.g.
       '\\n<parameter name="sections">[{...}]' -- not valid JSON as-is,
       but a real JSON array sits right after the tag. Stripping up to the
       first '[' before parsing recovers it. Reproduced multiple times
       against the real prompt (3/3 in one run) before this fix; the
       content recovered this way was genuinely well-formed, not garbage,
       same lesson decompose.py already drew -- worth recovering, not just
       retrying and hoping."""
    if isinstance(sections, str):
        candidate = sections
        if candidate.lstrip().startswith("<parameter"):
            bracket = candidate.find("[")
            if bracket != -1:
                candidate = candidate[bracket:]
        try:
            parsed = json.loads(candidate)
            sections = parsed.get("sections", parsed) if isinstance(parsed, dict) else parsed
        except json.JSONDecodeError:
            pass  # let the TypeError below report the original shape
    if not isinstance(sections, list):
        raise TypeError(f"'sections' was {type(sections).__name__}, not a list")
    if len(sections) < 1:
        raise ValueError("plan_arc returned zero sections")
    for s in sections:
        if not isinstance(s, dict):
            raise TypeError(f"malformed section: {s!r}")
        for key in ("own_purpose", "target_section_type",
                    "duration_s", "locked_grid", "grid_justification"):
            if key not in s:
                raise TypeError(f"section missing {key!r}: {s!r}")
        if not isinstance(s["duration_s"], (int, float)) or s["duration_s"] <= 0:
            raise ValueError(f"duration_s must be > 0, got {s['duration_s']!r}")
        if not isinstance(s["locked_grid"], bool):
            raise TypeError(f"locked_grid must be a bool: {s!r}")
        if s["locked_grid"] and not str(s["grid_justification"]).strip():
            raise ValueError(
                f"locked_grid=True requires non-empty grid_justification: {s!r}"
            )
    return sections


def _validate_recurring(recurring_elements, num_sections: int) -> list[dict]:
    """Same double-JSON-encoding/parameter-tag-leak recovery as _validate --
    the model can produce either failure mode on any field in this tool's
    input, not just 'sections'."""
    if isinstance(recurring_elements, str):
        candidate = recurring_elements
        if candidate.lstrip().startswith("<parameter"):
            bracket = candidate.find("[")
            if bracket != -1:
                candidate = candidate[bracket:]
        try:
            parsed = json.loads(candidate)
            recurring_elements = (
                parsed.get("recurring_elements", parsed) if isinstance(parsed, dict) else parsed
            )
        except json.JSONDecodeError:
            pass
    if not isinstance(recurring_elements, list):
        raise TypeError(
            f"'recurring_elements' was {type(recurring_elements).__name__}, not a list"
        )
    seen_ids = set()
    for e in recurring_elements:
        if not isinstance(e, dict):
            raise TypeError(f"malformed recurring element: {e!r}")
        for key in ("element_id", "description", "section_indices"):
            if key not in e:
                raise TypeError(f"recurring element missing {key!r}: {e!r}")
        if not str(e["element_id"]).strip():
            raise ValueError(f"recurring element has empty element_id: {e!r}")
        if e["element_id"] in seen_ids:
            raise ValueError(f"duplicate element_id {e['element_id']!r}")
        seen_ids.add(e["element_id"])
        indices = e["section_indices"]
        if not isinstance(indices, list) or len(indices) < 2:
            raise ValueError(
                f"element {e['element_id']!r} needs >=2 section_indices to "
                f"actually be 'recurring', got {indices!r}"
            )
        for idx in indices:
            if not isinstance(idx, int) or not (0 <= idx < num_sections):
                raise ValueError(
                    f"element {e['element_id']!r} has out-of-range "
                    f"section_index {idx!r} (num_sections={num_sections})"
                )
    return recurring_elements


def _validate_roster(roster, forced_roster_roles: tuple[str, ...],
                      min_roster_size: int, max_roster_size: int) -> list[dict]:
    """Same double-JSON-encoding/parameter-tag-leak recovery as _validate/
    _validate_recurring. Two checks unique to this field: every
    human-forced role_id must actually appear, verbatim -- a silently
    dropped forced role is a real failure (the human set this boundary
    deliberately), not something to soft-default around like a missing
    prominence value. And (2026-08-01, real user directive: the AI decides
    WHAT the roster is, but the human still sets hard count bounds -- "it
    needs hard lower and upper bounds") the roster's SIZE must fall in
    [min_roster_size, max_roster_size] -- too few and there's no real
    arrangement (kick+bass+lead already uses 3, zero room for texture);
    too many and this just reinvents the per-leaf sprawl this feature
    exists to fix, with extra bookkeeping on top."""
    if isinstance(roster, str):
        candidate = roster
        if candidate.lstrip().startswith("<parameter"):
            bracket = candidate.find("[")
            if bracket != -1:
                candidate = candidate[bracket:]
        try:
            parsed = json.loads(candidate)
            roster = parsed.get("roster", parsed) if isinstance(parsed, dict) else parsed
        except json.JSONDecodeError:
            pass
    if not isinstance(roster, list):
        raise TypeError(f"'roster' was {type(roster).__name__}, not a list")
    seen_ids = set()
    for r in roster:
        if not isinstance(r, dict):
            raise TypeError(f"malformed roster entry: {r!r}")
        for key in ("role_id", "description"):
            if key not in r:
                raise TypeError(f"roster entry missing {key!r}: {r!r}")
        if not str(r["role_id"]).strip():
            raise ValueError(f"roster entry has empty role_id: {r!r}")
        if r["role_id"] in seen_ids:
            raise ValueError(f"duplicate roster role_id {r['role_id']!r}")
        seen_ids.add(r["role_id"])
    missing = [rid for rid in forced_roster_roles if rid not in seen_ids]
    if missing:
        raise ValueError(
            f"forced_roster_roles {missing} were required but missing from "
            f"the returned roster (got role_ids: {sorted(seen_ids)})"
        )
    if not (min_roster_size <= len(roster) <= max_roster_size):
        raise ValueError(
            f"roster has {len(roster)} role(s), must be between "
            f"{min_roster_size} and {max_roster_size} (got role_ids: {sorted(seen_ids)})"
        )
    return roster


def plan_arc_skeleton(brief: str, client, *, retries: int = 2,
                       forced_roster_roles: tuple[str, ...] = (),
                       min_roster_size: int = 4, max_roster_size: int = 7) -> dict:
    """Fable-tier (prototyping on Opus, see MODEL). Pass 1 of 3 (see module
    docstring): the ONE whole-arc decision that genuinely needs one mind
    seeing the whole song at once -- how many sections, order, type,
    duration, recurring elements. Does NOT decide any section's actual
    creative content (spec) -- that's _plan_section_abstracts() +
    _plan_section_specs_concretize() below, sequential passes that let each
    section see what its real neighbors decided instead of all sections
    being invented simultaneously in this one call.

    Returns {"tempo_bpm": float, "sections": [...without spec...],
    "recurring_elements": [...], "roster": [...]}.

    forced_roster_roles (2026-08-01): a per-song human-set list of role_ids
    that MUST appear in the returned roster verbatim. Empty by default --
    real user follow-up: the AI should decide the WHOLE roster (names
    included), the human's actual veto point is the brief itself, not
    dictating specific instrument names. Kept as a real param for the rare
    case a human does want to pin something, just not the default path.

    min_roster_size/max_roster_size (2026-08-01, same follow-up: "it needs
    hard lower and upper bounds"): the human-set cage boundary from plan
    §2's "Curated instrument palette" row, now applied as a hard COUNT
    range on persistent track identity rather than specific names --
    default 4-7 (below 4, no room for a real arrangement; above 7, this
    just reinvents the per-leaf sprawl this feature exists to fix)."""
    forced_block = (
        f"\n\nThe human running this build REQUIRES these roster roles to "
        f"exist, verbatim: {list(forced_roster_roles)}. You decide how many "
        f"MORE roles this song needs beyond them, within the total-count "
        f"range below."
        if forced_roster_roles else
        "\n\nNo roster roles are human-required this time -- decide the "
        "whole roster yourself, within the total-count range below."
    )
    roster_size_block = (
        f"The roster must have between {min_roster_size} and "
        f"{max_roster_size} roles, total -- this is a hard requirement, "
        f"not a suggestion. Too few and there's no room for a real "
        f"arrangement; too many and you're back to reinventing a fresh "
        f"instrument for every part, which is exactly what this roster "
        f"exists to prevent."
    )
    prompt = f"""You are planning the SKELETON of one song's arc -- the \
one and only place the whole-song structural decision gets made (plan §6: \
"only the top thinking node has the whole-album view"). Every section's \
actual creative content is written afterward by a separate sequential pass \
that can see this section's real neighbors -- your job here is ONLY \
structure: how many sections, order, type, duration, and which elements \
recur. Do not try to fully compose any section's content in this call.

brief: {brief}

tempo_bpm is your own creative call too, not fixed infrastructure -- pick \
whatever actually serves this piece (40-220bpm). Time signature is fixed \
at 4/4 for this pipeline (not your decision here).

Real pattern found across this pipeline's last few builds, worth actively \
resisting here: a conceptually/philosophically loaded brief keeps getting \
read as an instruction to go slow, sparse, freely-timed, and sombre -- as \
if "this song is ABOUT something" and "this song grooves" were in tension. \
They are not. A locked-grid, high-energy, danceable, four-on-the-floor \
piece can carry exactly as much conceptual weight as an ambient one -- \
techno/dance music routinely IS about repetition, control, drift, and \
mechanism, its idiom already resonates with exactly that territory. Don't \
default toward slow/ambient/freely-timed just because the brief is heady; \
treat tempo, pulse, and energy as a real creative decision independent of \
how cerebral the concept is, and lean toward a grid-locked pulse being \
audible early rather than earned only late, unless the brief gives you a \
specific concrete reason otherwise.

You have real creative freedom over structure. No required section-type \
sequence, no required drop at all -- you may repeat a type, skip types \
entirely, or propose something the existing reference types \
(intro/build/drop/breakdown/outro) don't name if the composition calls \
for it. Don't force a conventional form just because it's conventional.

Duration: think in ~40-second cells. That's a soft default per section, \
not a quota -- a section can span multiple cells if it needs to develop, \
and sections are NOT required to differ in length artificially. Let each \
section's own cell-count choice create whatever variety the song actually \
needs, rather than forcing variation for its own sake. If a section is \
genuinely a locked-grid/hypnotic-groove type where staying static well \
past 40s IS the point, not an oversight, mark locked_grid=true and state \
a real reason in grid_justification -- an empty or decorative reason will \
be rejected.

Real finding from a prior generation of this pipeline, not a hypothetical \
worry: EVERY section came out too long relative to how much it actually \
had to say, not just the climax -- a section spanning N cells needs to \
justify each additional cell with real content (a genuine new idea, a real \
structural turn), not just "more time for the existing idea to sit." \
Multi-cell length is not free -- default toward FEWER cells per section \
across the board, and only extend a section when you can point to what \
specifically fills the extra time. When in doubt between two adjacent cell \
counts, pick the shorter one.

A high-intensity/climax section (a drop or equivalent) should default \
toward the SHORTER end of what its content deserves -- a sustained climax \
tends to lose potency. This is a bias, not a rule: deviate if the \
composition genuinely calls for a longer climax.

Total length is entirely your call -- there's no hard cap. As ordinary \
guidance (not a cage): most tracks in this kind of idiom run roughly in \
the 2-5 minute range, but a deliberate short interlude or an atypical \
total length is fine if the composition calls for it. Decide your own \
section list; the total falls out of that, not the other way around.

One more thing, so you don't try to solve it here: whether consecutive \
sections actually sound different enough from each other will be checked \
automatically against the real rendered audio afterward, not read from \
this plan. Don't try to artificially engineer contrast into the text of \
this plan -- just plan the arc that's actually right for this song; the \
measurement step is what enforces the difference, later, for real.

recurring_elements -- a real, separate concern from the contrast check \
above: a song where every section is a self-contained window, with \
nothing carried between them, reads as a melange, not a song, no matter \
how well each individual section works or how well adjacent sections \
contrast. Name 2-3 elements that recur across the arc, each recognizable \
through EITHER the same instrument/patch coming back, OR the same \
melodic/rhythmic shape realized on a different instrument, OR both -- \
describe each clearly enough that a later section-level pass (which won't \
see this reasoning, only your description) can recognize when it's \
supposed to carry it. Each element needs at least 2 occurrences (that's \
what makes it recurring, not incidental) spread across sections that \
aren't all adjacent -- a callback lands better with distance since the \
last occurrence. Empty is a legitimate answer if the composition genuinely \
doesn't call for it, but for most songs in this idiom, 2-3 real recurring \
elements make it feel like one piece instead of several.

roster -- a DIFFERENT, separate concern from recurring_elements: a small \
set of named persistent INSTRUMENT identities (e.g. "kick", "sub_bass", \
"lead_arp"), each realized as ONE real track reused throughout the whole \
song wherever a section's music calls for that instrument, instead of \
every section inventing a fresh one-off sound. A recurring_element can \
legitimately migrate to a different instrument on each occurrence; a \
roster role is the opposite guarantee -- the SAME track, the same \
instrument identity, every time it's used, even though what it plays \
changes section to section. Real productions build this way: the kick is \
basically the same track the whole record. Decide how many roles this \
song needs and what they are -- typically a handful, no hard cap, but \
don't invent more than the song will actually reuse. {roster_size_block}{forced_block}"""

    last_error: Exception | None = None
    for attempt in range(retries + 1):
        response = client.messages.create(
            model=MODEL,
            max_tokens=4096,
            tools=[ARC_TOOL],
            tool_choice={"type": "tool", "name": "plan_arc"},
            messages=[{"role": "user", "content": prompt}],
        )
        block = next(b for b in response.content if b.type == "tool_use")
        try:
            tempo_bpm = _validate_tempo(block.input.get("tempo_bpm"))
            sections = _validate(block.input.get("sections"))
            recurring = _validate_recurring(
                block.input.get("recurring_elements", []), len(sections)
            )
            roster = _validate_roster(
                block.input.get("roster", []), forced_roster_roles,
                min_roster_size, max_roster_size,
            )
            return {
                "tempo_bpm": tempo_bpm,
                "sections": sections,
                "recurring_elements": recurring,
                "roster": roster,
            }
        except (TypeError, ValueError) as e:
            last_error = e
    raise RuntimeError(
        f"plan_arc_skeleton produced a malformed result {retries + 1} times in a row: {last_error}"
    )


def _peer_summary(sections: list[dict], exclude_idx: int) -> str:
    """Cheap long-range awareness (plan §3.4's "compressed, not verbatim"
    discipline, applied one level up from ScopeLink's leaf-level taper): one
    line per OTHER section's skeleton, not a second full pass over them. Lets
    a section avoid redundancy with something several slots away without the
    cost of carrying every other section's full abstract/spec."""
    lines = []
    for j, s in enumerate(sections):
        if j == exclude_idx:
            continue
        lines.append(f"  [{j}] {s['target_section_type']} ({s['duration_s']:.0f}s): {s['own_purpose']}")
    return "\n".join(lines) if lines else "  (no other sections)"


def _recurring_for_section(recurring_elements: list[dict], idx: int) -> str:
    relevant = [e for e in recurring_elements if idx in e["section_indices"]]
    if not relevant:
        return "  (none)"
    return "\n".join(f"  [{e['element_id']}] {e['description']}" for e in relevant)


def _extract_text_field(raw, field_name: str) -> str:
    """Same double-encoding/parameter-leak recovery _validate()/
    _validate_recurring() already use for structured fields, applied here to
    a plain string field -- the failure mode is at the tool-call level, not
    specific to arrays."""
    if isinstance(raw, dict):
        raw = raw.get(field_name, raw)
    if not isinstance(raw, str) or not raw.strip():
        raise TypeError(f"{field_name!r} was not a non-empty string: {raw!r}")
    return raw.strip()


SECTION_ABSTRACT_TOOL = {
    "name": "section_abstract",
    "description": "Write a short abstract sketch of one section's real content -- pass 1 of 2.",
    "input_schema": {
        "type": "object",
        "properties": {
            "abstract": {
                "type": "string",
                "description": (
                    "3-5 sentences: the real creative decisions for this "
                    "section (what happens, what continues/evolves from the "
                    "previous section, what it sets up for what comes "
                    "next). Not full production detail yet -- a second pass "
                    "will make it concrete."
                ),
            },
        },
        "required": ["abstract"],
    },
}

SECTION_SPEC_TOOL = {
    "name": "section_spec",
    "description": "Write the full concrete spec for one section -- pass 2 of 2.",
    "input_schema": {
        "type": "object",
        "properties": {
            "spec": {
                "type": "string",
                "description": (
                    "The full concrete spec for this section: specific "
                    "enough to hand to section-level decompose() -- "
                    "instruments, harmony, rhythm, dynamics, how it opens, "
                    "how it ends, how it hands off into the next section. "
                    "Not notes/presets (that's a separate, later, "
                    "translation-only step)."
                ),
            },
        },
        "required": ["spec"],
    },
}


def _plan_section_abstracts(brief: str, tempo_bpm: float, sections: list[dict],
                             recurring_elements: list[dict], client,
                             *, retries: int = 2) -> list[str]:
    """Pass 2 of 3 (see module docstring). SEQUENTIAL, one call per section
    in timeline order -- section i sees section i-1's just-decided abstract,
    not just the album brief, which is the actual fix for the real bug this
    rewrite exists to close (every seam used to be a coin-flip discontinuity
    because nothing was ever passed between simultaneously-invented
    sections)."""
    abstracts: list[str] = []
    for i, sec in enumerate(sections):
        prev = f"\"{abstracts[i - 1]}\"" if i > 0 else "(this is the first section -- nothing precedes it)"
        prompt = f"""You are sketching section {i + 1} of {len(sections)} in one \
song's arc (album brief below). This is pass 1 of 2: a short abstract, not \
the full concrete spec -- a second pass will concretize it once every \
section has an abstract.

brief: {brief}
tempo_bpm: {tempo_bpm}

this section: {sec['target_section_type']} ({sec['duration_s']:.0f}s)
own_purpose: {sec['own_purpose']}

immediately PRECEDING section's abstract (this is what you must actually \
continue from -- your section's opening should feel like it grew out of \
this, not an unrelated window that happens to come next):
{prev}

other sections in this song, for long-range awareness only (don't restate \
these, just avoid redundancy with something several sections away and, if \
useful, plant something this far-off section could pay off later):
{_peer_summary(sections, i)}

recurring elements this section must carry, if any:
{_recurring_for_section(recurring_elements, i)}

A conceptual brief is not an instruction to go slow/sparse/ambient -- \
match the energy and pulse tempo_bpm and the section type actually call \
for, don't default toward sombre just because the concept is heady.

Write a 3-5 sentence abstract of what this section actually does musically \
-- the real creative decision, in enough detail that pass 2 can concretize \
it, but not full production detail yet."""

        last_error: Exception | None = None
        for _attempt in range(retries + 1):
            response = client.messages.create(
                model=SECTION_MODEL, max_tokens=1024,
                tools=[SECTION_ABSTRACT_TOOL],
                tool_choice={"type": "tool", "name": "section_abstract"},
                messages=[{"role": "user", "content": prompt}],
            )
            block = next(b for b in response.content if b.type == "tool_use")
            try:
                abstracts.append(_extract_text_field(block.input, "abstract"))
                break
            except TypeError as e:
                last_error = e
        else:
            raise RuntimeError(
                f"section_abstract malformed for section {i} {retries + 1} times in a row: {last_error}"
            )
    return abstracts


def _plan_section_specs_concretize(brief: str, tempo_bpm: float, sections: list[dict],
                                    abstracts: list[str], recurring_elements: list[dict],
                                    client, *, retries: int = 2) -> list[str]:
    """Pass 3 of 3 (see module docstring). SEQUENTIAL again, forward along
    the timeline (plan §3.5: "implementation proceeds along the timeline, so
    each node's heaviest neighbor is already concrete"). Section i sees its
    own abstract, the NEXT section's abstract (so it can set up a real
    handoff instead of guessing what comes after it), and the PREVIOUS
    section's already-finalized concrete spec from this same pass (a real
    landing point, not another abstract) -- so both directions are informed,
    but only the backward edge is ever "real" (concrete), matching the
    forward-build-order design already established for leaf execution."""
    specs: list[str] = []
    for i, sec in enumerate(sections):
        next_abstract = (
            f"\"{abstracts[i + 1]}\"" if i + 1 < len(sections)
            else "(this is the last section -- nothing follows it)"
        )
        prev_spec = f"\"{specs[i - 1]}\"" if i > 0 else "(this is the first section -- nothing precedes it)"
        prompt = f"""You are writing the full concrete spec for section {i + 1} of \
{len(sections)} in one song's arc. This is pass 2 of 2 -- every section \
already has an abstract; now make this one real.

brief: {brief}
tempo_bpm: {tempo_bpm}

this section: {sec['target_section_type']} ({sec['duration_s']:.0f}s)
own_purpose: {sec['own_purpose']}
this section's own abstract (what you're concretizing): "{abstracts[i]}"

NEXT section's abstract -- use this to set up a real handoff (your \
section's ending should point toward this, not just stop):
{next_abstract}

PREVIOUS section's already-finalized concrete spec -- your section's \
OPENING must genuinely continue from this real, specific state (same \
instruments carrying over where that makes sense, same harmonic area \
unless a deliberate contrast is the point, etc.), not restate the album \
brief as if this were a self-contained window:
{prev_spec}

recurring elements this section must carry, if any:
{_recurring_for_section(recurring_elements, i)}

A conceptual brief is not an instruction to go slow/sparse/ambient -- \
match the energy and pulse tempo_bpm and the section type actually call \
for, don't default toward sombre just because the concept is heady.

Write the full concrete spec: instruments, harmony, rhythm, dynamics, how \
it opens (continuing from the previous section above), how it develops, \
and how it ends (setting up the next section above). Same level of detail \
a section-level decompose() call needs to work from -- not notes/presets, \
that's a separate later step."""

        last_error: Exception | None = None
        for _attempt in range(retries + 1):
            response = client.messages.create(
                # 2026-07-31: 1536 measured too tight against a real (long)
                # brief -- a simplified test prompt used 1316/1536 tokens for
                # a full spec, and the real prompt (full brief + abstract +
                # neighbor context) pushed past the cap, truncating the
                # tool_use JSON mid-generation into an unparseable empty
                # input. 4096 leaves real headroom for a real brief.
                model=SECTION_MODEL, max_tokens=4096,
                tools=[SECTION_SPEC_TOOL],
                tool_choice={"type": "tool", "name": "section_spec"},
                messages=[{"role": "user", "content": prompt}],
            )
            block = next(b for b in response.content if b.type == "tool_use")
            try:
                specs.append(_extract_text_field(block.input, "spec"))
                break
            except TypeError as e:
                last_error = (
                    f"{e} (stop_reason={response.stop_reason!r}, "
                    f"output_tokens={response.usage.output_tokens})"
                )
        else:
            raise RuntimeError(
                f"section_spec malformed for section {i} {retries + 1} times in a row: {last_error}"
            )
    return specs


def plan_arc(brief: str, client, *, retries: int = 2,
             forced_roster_roles: tuple[str, ...] = (),
             min_roster_size: int = 4, max_roster_size: int = 7) -> dict:
    """Full 3-pass arc plan (see module docstring for why 3 passes replaced
    the original single call). External contract from before this rewrite
    is otherwise UNCHANGED: returns {"tempo_bpm": float,
    "time_signature_numerator": int (always 4 now), "sections": [...with
    spec...], "recurring_elements": [...], "roster": [...]} (2026-08-01:
    "roster" is new -- see plan_arc_skeleton's docstring), so callers
    (song_plan.py, arc_proof.py) reading the pre-existing keys don't need
    to change.

    The caller is responsible for turning each section into a real Node
    (node_id, track allocation, scope_chain -- structural/plumbing
    decisions, same division of labor as decompose()) and for threading
    recurring_elements AND roster into each section's decompose() call
    (scripts/song_plan.py does this)."""
    skeleton = plan_arc_skeleton(brief, client, retries=retries,
                                  forced_roster_roles=forced_roster_roles,
                                  min_roster_size=min_roster_size,
                                  max_roster_size=max_roster_size)
    abstracts = _plan_section_abstracts(
        brief, skeleton["tempo_bpm"], skeleton["sections"],
        skeleton["recurring_elements"], client, retries=retries,
    )
    specs = _plan_section_specs_concretize(
        brief, skeleton["tempo_bpm"], skeleton["sections"], abstracts,
        skeleton["recurring_elements"], client, retries=retries,
    )
    sections = [dict(s, spec=specs[i]) for i, s in enumerate(skeleton["sections"])]
    return {
        "tempo_bpm": skeleton["tempo_bpm"],
        "time_signature_numerator": TIME_SIGNATURE_NUMERATOR,
        "sections": sections,
        "recurring_elements": skeleton["recurring_elements"],
        "roster": skeleton["roster"],
    }
