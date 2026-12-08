# s1-6: 124 bpm, 112 bars
tempo 124
meter 4/4
bars 112
seed 1
roster kick clap chat stab bass lead

cue count: kick
cue stab1: kick stab
cue chat1: kick stab chat
cue bass1: kick stab chat bass
cue clap1: kick stab chat bass clap
cue lift:  stab chat bass clap
cue drop:  kick stab chat bass clap
cue lead1: kick stab chat bass clap lead
cue lead2: kick stab chat bass clap lead
cue strip: kick stab chat bass
cue out1:  kick stab chat
cue out2:  kick chat

section count 0 8
section stab  8 16
section bass  24 16
section lift  40 8
section drop  48 16
section lead  64 24
section strip 88 8
section outro 96 16

at 0   cue count
at 4   fade kick 0.6->1 over 4 bars lin
at 8   cue stab1
at 8   fade stab 0->1 over 2 bars lin
at 16  cue chat1
at 16  fade chat 0->1 over 2 bars lin
at 24  cue bass1
at 24  fade bass 0->1 over 2 bars lin
at 28  cue clap1
at 38  m3 0->1 over 2 bars lin
at 40  cue lift
at 40  fade bass 1->0.3 over 8 bars lin
at 40  m1 0->1 over 8 bars smooth
at 40  m3 1->0 over 2 bars lin
at 48  cue drop
at 48  fade bass 0.3->1 over 2 bars lin
at 48  m2 0->1 over 4 bars lin
at 62  m3 0->1 over 2 bars lin
at 64  cue lead1
at 64  fade lead 0->1 over 2 bars lin
at 64  m3 1->0 over 2 bars lin
at 72  cue lead2
at 80  morph lead open over 16 beats
at 86  m3 0->1 over 2 bars lin
at 88  cue strip
at 88  m1 1->0.17 over 8 bars smooth
at 88  m3 1->0 over 2 bars lin
at 96  cue out1
at 102 fade stab 1->0 over 2 bars lin
at 104 cue out2
