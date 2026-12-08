# Techno, 132 bpm, 144 bars: intro, build, drop, break, build2, drop2, outro.
tempo 132
meter 4/4
bars 144
seed 2
roster kick hat clap bass stab pad

cue intro:   kick hat
cue groove:  kick hat bass
cue groove2: kick hat bass stab
cue full:    kick hat clap bass stab
cue brk:     stab pad
cue b2a:     kick hat stab pad
cue b2b:     kick hat bass stab pad
cue b2c:     kick hat bass stab
cue peak:    kick hat clap bass stab
cue p1:      kick hat clap bass
cue p2:      kick hat bass
cue outro:   kick hat

section intro  0   16
section build  16  16
section drop   32  32
section break  64  16
section build2 80  16
section drop2  96  32
section outro  128 16

at 0   cue intro
at 8   m1 0.1->0.35 over 8 bars exp
at 16  cue groove
at 16  m1 0.35->0.8 over 16 bars exp
at 20  cue groove2
at 32  cue full
at 40  m2 0.0->0.5 over 8 bars lin
at 56  m1 0.8->0.3 over 8 bars log
at 64  cue brk
at 64  morph pad wide over 16 beats
at 72  m3 0.2->0.9 over 8 bars exp
at 80  cue b2a
at 80  m1 0.3->1.0 over 16 bars exp
at 84  cue b2b
at 88  cue b2c
at 96  cue peak
at 104 morph stab open over 16 beats
at 104 m1 1.0->0.4 over 8 bars lin
at 120 m2 0.5->0.0 over 8 bars lin
at 122 cue p1
at 125 cue p2
at 128 cue outro
at 136 m1 0.4->0.0 over 8 bars lin
