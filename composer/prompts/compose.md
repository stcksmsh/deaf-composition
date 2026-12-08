Write the patch and the cue score for this track brief.

Track brief:
{{BRIEF}}

Rules:
- The cue score's header: `tempo` the brief's tempo, `meter 4/4`, `bars` the sum of the
  section lengths, `seed {{SEED}}`, `roster` the brief's voice names in its order.
- Sections in the brief's order and lengths. Every boundary needs a lead-in (R1) or a
  `hard_cut` (at most 2); two voices entering or leaving on one bar need a lead-in ending
  there (R3); a section over 32 bars needs a cue or ramp start in every 16-bar window (R4d).
- The patch's `tempo` equals the score's; its voices are exactly the roster, each with the
  composite the brief gives (a `drum-kit` voice with its `row`).
- Put the brief's motif in a `motif` line and play it from the voice the brief names.
- Set each melodic voice's pitch so that step 0 is the brief's root.
- Use per-step probability (`n?p`, `x?p`) and banks B/C for variation, snapshots with
  morphs for timbre changes, and macros ramped in the score for builds. Every macro the
  score ramps must be declared in the patch.
- Mixer levels leave headroom: the mix's true peak must stay below -0.5 dBTP.
- Every roster voice must sound in at least one cue.

Answer with exactly two fenced blocks and nothing else: first ```patch, then ```cue.
