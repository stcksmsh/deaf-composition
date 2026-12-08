Write the patch, the cue score, the intent table and the mix spec for this track brief.

Keep your thinking and your answer together under 20000 tokens; the answer alone takes about
6000. Keep your thinking under 8000 tokens: decide, do not draft the files in your thinking,
then write them once. An answer cut off by the limit is lost.

Track brief:
{{BRIEF}}

Rules:
- The cue score's header: `tempo` the brief's tempo, `meter 4/4`, `bars` the sum of the
  section lengths, `seed 1`, `roster` the brief's voice names in its order.
- Sections in the brief's order and lengths. Every boundary needs a lead-in (R1) or a
  `hard_cut` (at most 2); two voices entering or leaving on one bar need a lead-in ending
  there (R3); a section over 32 bars needs a cue or ramp start in every 16-bar window (R4d).
- The patch's `tempo` equals the score's; its voices are exactly the roster, each with the
  composite the brief gives (a `drum-kit` voice with its `row`).
- Put the brief's motif in a `motif` line and play it from the voice the brief names.
- Set each melodic voice's pitch so that step 0 is the brief's root.
- Every macro the score ramps must be declared in the patch. Every roster voice must sound
  in at least one cue.
- The intent table (the intent table reference above) says in numbers what the track does:
  which voices play in each section, where each voice enters and leaves and over how many
  bars, how loud and dense each section is, which band carries it, and what changes at the
  payoff. Set every tolerance yourself. This round sets the targets: the intent table is
  fixed for the rest of the track, and later rounds change the patch, the cue score or the
  mix spec only. A critic measures the same numbers on each render and you will get the gaps
  against this table back. Numbers only: no artist names, no description of the track's
  concept, no mood adjectives anywhere in your answer.
- The mix spec (the mix reference above) is merged over the default mix: give only what you
  change, or `{}`.

{{TOOLS}}

{{NOTES}}

Answer with exactly four fenced blocks: ```patch, ```cue, ```intent (JSON) and ```mix
(JSON). After them, a line `STATUS: done` if you expect every gap to be within its tolerance
as written, else `STATUS: revise`.
