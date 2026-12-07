# expect: S10 14
# Structural: m1 starts again while still ramping.
tempo 132
meter 4/4
bars 32
seed 1
roster kick bass hat pad
cue a: kick bass
cue b: kick bass hat
cue c: kick bass hat pad
section only 0 32
at 0  cue a
at 4  m1 0.0->1.0 over 8 bars lin
at 8  m1 1.0->0.0 over 4 bars lin
