# expect: R2a 15
# R2: a hard_cut without a reason.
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
at 16 cue b
at 16 hard_cut ""
