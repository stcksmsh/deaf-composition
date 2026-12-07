# ARCHIVE: v0 (tag `v0-archive`)

v0 was a deaf LLM composer. A model tree (`src/planner/arc.py` → `decompose.py` → `scripts/leaf_emit.py`)
planned a song top-down and emitted MIDI notes leaf by leaf into REAPER, with Surge XT presets.
Renders came back through an analysis "return channel", and LLM review and sign-off passes iterated on them.

Why it was scrapped:
- Note-by-note LLM emission did not produce music that holds together. The owner rejected every render.
- Review measured steady state (LUFS, spectral centroid, CLAP distance to references) and missed what
  the ear hears: abrupt walls, unprepared jumps, static loops, overlong sections. Pacing was invisible to it.

What is reused:
- Return channel (`src/return_channel/`): render, RPP handling, audio analysis, reference CLI.
- Sign-off gate (`src/planner/signoff.py`, `scripts/section_signoff.py`): explicit pass/escalate gate.
- Model routing: one fixed model constant per pass (`MODEL` in `arc.py`, `decompose.py`, `mix_fix.py`,
  `leaf_emit.py` with a fallback model on retry).
- Reference library (`reference_library.json`, `src/return_channel/reference.py`; audio in `references/`, git-ignored).

Old songs and their state were moved out of the repo to `~/deaf-composition-scrap/` and are not test data.
