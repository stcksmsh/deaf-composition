# A 64-bar and a 40-bar section; every 16-bar window (the last one clipped to 8 bars)
# has a cue or macro-ramp start.
tempo 128
meter 4/4
bars 104
seed 21
roster kick bass hat perc

cue a: kick bass
cue b: kick bass hat
cue c: kick bass hat perc

section long  0  64
section tail  64 40

at 0   cue a
at 16  m1 0.0->0.4 over 16 bars lin
at 32  cue b
at 52  m2 0.3->0.9 over 12 bars smooth   # lead-in for 64
at 64  cue c
at 80  m1 0.4->0.1 over 8 bars log
at 96  m3 0.5->0.6 over 4 bars lin       # window 96-103
