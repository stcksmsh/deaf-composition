# expect: S06 12
# Structural: bars 16-19 are in no section.
tempo 132
meter 4/4
bars 36
seed 1
roster kick bass hat pad
cue a: kick bass
cue b: kick bass hat
cue c: kick bass hat pad
section intro 0 16
section main 20 16
at 0  cue a
at 16 m1 0.0->0.5 over 4 bars lin
