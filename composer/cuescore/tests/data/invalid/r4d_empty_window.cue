# expect: R4d 11
# R4: a 48-bar section with nothing starting in bars 16-31.
tempo 132
meter 4/4
bars 48
seed 1
roster kick bass hat pad
cue a: kick bass
cue b: kick bass hat
cue c: kick bass hat pad
section long 0 48
at 0  cue a
at 36 m1 0.0->0.5 over 4 bars lin
