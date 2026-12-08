Revise this track. Round {{ROUND}} of at most {{ROUNDS}} revisions. Below are the brief, your
previous answer, the critic's full report on its render, the gap list between your intent
table and what the critic measured, and what your last revision changed.

Keep your thinking and your answer together under 20000 tokens; the answer alone takes about
6000. Keep your thinking under 8000 tokens: decide, do not draft the files in your thinking,
then write them once. An answer cut off by the limit is lost.

Track brief:
{{BRIEF}}

Your previous answer:
{{PREVIOUS}}

Critic report:
{{REPORT}}

Gap list (OUTSIDE first, largest first). {{SUMMARY}}
{{GAPS}}

Informational metrics of the previous render (reported, not the loop signal; see the
intent table reference):
{{METRICS}}

Last revision:
{{DIFF}}

{{TOOLS}}

{{NOTES}}

Round 0 set the targets: the intent table in your previous answer is fixed for the rest of
this track, tolerances included. This round changes the music only: the patch, the cue score
or the mix spec. Every gap is measured against that fixed table, so a gap closes only when
the render moves toward its target. Do not write an ```intent block; one you write is
ignored. A voice you drop from the score keeps its gaps, measured as absent. The loop stops
when a revision reduces neither the number of gaps outside their tolerance nor the total
gap, and then keeps your previous answer. Numbers only: no artist names, no description of
the track's concept, no mood adjectives.

Answer with, first, one ```addressing block: one line per gap key or listener note (L1..L7)
you address, each with the change you make for it. Then the three complete files as fenced
blocks: ```patch, ```cue and ```mix (JSON). Then a line `STATUS: done` if you expect every
gap to be within its tolerance, else `STATUS: revise`.
