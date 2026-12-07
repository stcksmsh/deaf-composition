# expect: R2b 18
# R2: a third hard_cut.
tempo 132
meter 4/4
bars 64
seed 1
roster kick bass hat pad
cue a: kick bass
cue b: kick bass hat
section s1 0 16
section s2 16 16
section s3 32 16
section s4 48 16
at 0  cue a
at 16 hard_cut "one"
at 32 hard_cut "two"
at 48 cue b
at 48 hard_cut "three"
