# expect: S09 13
# Structural: a ramp from bar 28 over 8 bars runs past bar 32.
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
at 28 m1 0.0->1.0 over 8 bars lin
