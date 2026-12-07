# expect: R2c 15
# R2: a hard_cut in the middle of a section.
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
at 12 m1 0.0->0.5 over 4 bars lin
at 24 hard_cut "mid-section slam"
