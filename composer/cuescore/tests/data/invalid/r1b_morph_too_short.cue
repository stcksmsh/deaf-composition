# expect: R1 12
# R1b: the morph into bar 16 lasts 4 beats.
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
at 15 morph pad dark over 4 beats
at 16 cue b
