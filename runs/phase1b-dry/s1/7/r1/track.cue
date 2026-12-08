# 132 bpm, 104 bars
tempo 132
meter 4/4
bars 104
seed 1
roster kick snare cowbell bass lead

cue c-intro: kick snare
cue c-groove: kick snare bass
cue c-bell: kick snare cowbell bass
cue c-lead: kick snare cowbell bass lead
cue c-leadb: kick snare cowbell bass lead
cue c-cut: cowbell bass lead
cue c-out1: kick snare cowbell bass
cue c-out2: kick snare bass

section intro 0 8
section bass 8 24
section lead 32 32
section cut 64 16
section end 80 24

at 0  cue c-intro
at 4  tone snare 0.7->1.0 over 4 bars smooth
at 8  cue c-groove
at 8  fade bass 0->1 over 4 bars exp
at 16 cue c-bell
at 16 fade cowbell 0->1 over 2 bars lin
at 24 m1 0.0->1.0 over 8 bars smooth
at 32 cue c-lead
at 32 fade lead 0->1 over 4 bars lin
at 32 tone lead 0.6->0.9 over 16 bars smooth
at 48 cue c-leadb
at 60 tone lead 0.9->0.6 over 4 bars lin
at 64 cue c-cut
at 72 m2 0.0->1.0 over 8 bars smooth
at 80 cue c-leadb
at 84 fade lead 1->0 over 4 bars log
at 88 cue c-out1
at 88 fade cowbell 1->0 over 4 bars log
at 92 cue c-out2
at 96 m1 1.0->0.0 over 8 bars smooth
