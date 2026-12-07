# expect: S07 12
# Structural: the first cue is on bar 4.
tempo 132
meter 4/4
bars 32
seed 1
roster kick bass hat pad
cue a: kick bass
cue b: kick bass hat
cue c: kick bass hat pad
section only 0 32
at 0 m1 0.0->0.5 over 4 bars lin
at 4 cue a
