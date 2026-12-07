# The brief's example, with the pad morph moved to bar 28 (16 beats, kabl's longest) so it ends on bar 32
# and prepares the drop (pad and lead enter together there).
tempo 132
meter 4/4
bars 96
seed 7
roster kick bass hat pad lead

cue A1: kick bass
cue A2: kick bass hat
cue B:  kick bass hat pad lead

section intro 0 16
section build 16 16
section drop  32 32
section outro 64 32

at 0  cue A1
at 8  cue A2
at 12 m1 0.2->0.8 over 4 bars exp
at 28 morph pad bright over 16 beats
at 32 cue B
at 64 hard_cut "drop falls straight into the outro"
