# Open questions for the owner

## How many params may one macro drive?

The patch DSL used to allow 1 to 4 targets per `macro` line. It now allows 1 to 16.

kabl itself sets no limit on how far one macro output fans out:

- `crates/modules/src/builtins/macros.rs` at the pin (3443dc64) says "Route each one to
  as many controls as you like".
- A route is a cable, and a patch holds them in a `Vec`. kabl-render (5a5d3760) adds no
  cap of its own.
- `MAX_MACRO_TARGETS = 16` in `crates/engine/src/morph.rs` caps something else: the macro
  knobs one cue launch may set (`crates/ui/src/cues.rs`). It does not limit fan-out.

16 matches that number and keeps a macro line readable. Should the limit stay at 16, or
should it go (no limit, as in kabl)?
