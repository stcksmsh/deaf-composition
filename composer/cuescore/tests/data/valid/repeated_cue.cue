# The same cue launched twice in a row changes nothing; two cues on one bar launch in
# file order, so the second sets the bar (here: a then b on bar 8 is one voice change).
tempo 132
meter 4/4
bars 32
seed 1
roster kick bass hat

cue a: kick bass
cue b: kick bass hat

section first  0 16
section second 16 16

at 0  cue a
at 4  cue a
at 8  cue a
at 8  cue b
at 12 m1 0.0->1.0 over 4 bars exp
at 16 cue b
