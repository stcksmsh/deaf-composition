# expect: S11 13
# Structural: no cue named 'z'.
tempo 132
meter 4/4
bars 32
seed 1
roster kick bass hat pad
cue a: kick bass
cue b: kick bass hat
cue c: kick bass hat pad
section only 0 32
at 0 cue a
at 8 cue z
