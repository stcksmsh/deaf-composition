# 132 bpm, 104 bars
tempo 132
meter 4/4
bars 104
seed 1
roster kick snare cowbell bass lead

cue c_intro:  kick snare
cue c_bass:   kick snare bass
cue c_cow:    kick snare cowbell bass
cue c_lead:   kick snare cowbell bass lead
cue c_lead2:  kick snare cowbell bass lead
cue c_cut:    cowbell bass lead
cue c_back:   kick snare cowbell bass lead
cue c_nolead: kick snare cowbell bass
cue c_nocow:  kick snare bass

section intro 0 8
section bass  8 24
section lead  32 32
section cut   64 16
section end   80 24

at 0   cue c_intro
at 4   tone snare 0.8->1 over 4 bars smooth
at 8   cue c_bass
at 8   fade bass 0->1 over 4 bars exp
at 16  cue c_cow
at 24  m1 0->1 over 8 bars exp
at 32  cue c_lead
at 32  fade lead 0->1 over 4 bars exp
at 48  cue c_lead2
at 48  morph lead open over 16 beats
at 60  m3 0->1 over 4 bars lin
at 64  cue c_cut
at 64  m3 1->0 over 8 bars lin
at 64  fade bass 1->0.6 over 2 bars lin
at 64  fade lead 1->0.4 over 2 bars lin
at 72  m2 0->1 over 8 bars smooth
at 80  cue c_back
at 80  fade bass 0.6->1 over 1 bars lin
at 80  fade lead 0.4->1 over 1 bars lin
at 85  fade lead 1->0 over 3 bars log
at 88  cue c_nolead
at 90  cue c_nocow
at 96  m1 1->0 over 8 bars lin
