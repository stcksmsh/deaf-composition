# Boundary at 16 prepared by a staged entry: hat at 14 (exactly b-2), pad at 16.
tempo 130
meter 4/4
bars 32
seed 5
roster kick bass hat pad

cue a: kick bass
cue b: kick bass hat
cue c: kick bass hat pad

section intro 0 16
section main 16 16

at 0  cue a
at 14 cue b
at 16 cue c
