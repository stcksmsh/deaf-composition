# Two hard cuts (the maximum), each on a boundary, each with a reason.
tempo 134
meter 4/4
bars 48
seed 9
roster kick bass hat lead

cue full: kick bass hat lead
cue none: lead
cue back: kick bass hat

section a 0 16
section b 16 16
section c 32 16

at 0  cue full
at 16 cue none
at 16 hard_cut "silence slam: everything but the lead stops"
at 32 cue back
at 32 hard_cut "the groove returns without warning"
