# expect: R1 12
# R1c: voices change on bars 15 and 16, but the first change must be by bar 14.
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
at 15 cue b
at 16 cue c
