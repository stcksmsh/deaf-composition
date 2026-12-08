Revise this track. Round {{ROUND}} of at most {{ROUNDS}} revisions. Below are the brief, your
previous answer, the critic's full report on its render, the gap list between your intent
table and what the critic measured, and what your last revision changed.

Your thinking and your answer share one limit of 20000 tokens; the answer alone takes about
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

The loop stops when a revision reduces neither the number of gaps outside their tolerance
nor the total gap, and then keeps your previous answer. You may change the music to meet the
intent, or the intent where the render shows your target was wrong; either way the intent
must still describe the track. A gap can also close because a tolerance was widened: a
tolerance of 0 or one wider than the reference's "wide" column is flagged for the owner.
Numbers only: no artist names, no description of the track's concept, no mood adjectives.

Answer with, first, one ```addressing block: one line per gap key or listener note (L1..L7)
you address, each with the change you make for it. Then the four complete files as fenced
blocks: ```patch, ```cue, ```intent (JSON) and ```mix (JSON). Then a line `STATUS: done` if
you expect every gap to be within its tolerance, else `STATUS: revise`.
