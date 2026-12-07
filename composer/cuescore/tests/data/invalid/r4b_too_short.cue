# expect: R4b 12
# R4: a 4-bar section.
tempo 132
meter 4/4
bars 20
seed 1
roster kick bass hat pad
cue a: kick bass
cue b: kick bass hat
cue c: kick bass hat pad
section intro 0 16
section tag 16 4
at 0  cue a
at 12 m1 0.0->0.5 over 4 bars lin
