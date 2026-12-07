# expect: R1 12
# R1a: the ramp into bar 16 moves only 0.19.
tempo 132
meter 4/4
bars 32
seed 1
roster kick bass hat pad
cue a: kick bass
cue b: kick bass hat
cue c: kick bass hat pad
section intro 0 16
section main 16 16
at 0  cue a
at 12 m1 0.3->0.49 over 4 bars lin
at 16 cue b
