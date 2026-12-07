# Lead-ins at their limits: a ramp of exactly 0.2 over exactly 2 bars, a morph of exactly
# 8 beats, and a mid-section change of 2 voices prepared by a ramp.
tempo 136
meter 4/4
bars 48
seed 8
roster kick bass hat lead

cue a: kick
cue b: kick bass hat
cue c: kick bass hat lead

section a 0 16
section b 16 16
section c 32 16

at 0  cue a
at 14 m1 0.3->0.5 over 2 bars lin     # |0.5 - 0.3| = 0.2, 2 bars, ends on 16
at 20 m2 0.9->0.1 over 4 bars exp     # ends on 24, where bass and hat enter together (R3)
at 24 cue b
at 30 morph lead closed over 8 beats  # ends on 32
at 32 cue c
