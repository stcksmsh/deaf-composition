# electro-acid, 118 bpm, 128 bars
tempo 118
meter 4/4
bars 128
seed 4
roster kick snare chat bass acid

cue intro: kick chat
cue intro2: kick snare chat
cue build: kick snare chat bass
cue build2: kick snare chat bass acid
cue drop: kick snare chat bass acid
cue break: chat acid
cue rein1: chat acid bass
cue rein2: chat acid bass kick
cue drop2: kick snare chat bass acid
cue outro: kick chat bass
cue outro2: kick chat

section intro 0 16
section build 16 16
section drop 32 32
section break 64 16
section drop2 80 32
section outro 112 16

at 0 cue intro
at 8 cue intro2
at 12 m2 0.0->0.4 over 4 bars lin
at 16 cue build
at 24 cue build2
at 24 m1 0.0->0.5 over 8 bars exp
at 32 cue drop
at 48 m1 0.5->0.8 over 8 bars lin
at 56 m3 0.0->0.7 over 8 bars smooth
at 64 cue break
at 64 m1 0.8->0.3 over 8 bars log
at 72 morph acid squelch over 16 beats
at 74 cue rein1
at 76 cue rein2
at 80 cue drop2
at 80 m3 0.7->0.1 over 4 bars lin
at 88 m2 0.4->1.0 over 8 bars exp
at 96 m1 0.3->1.0 over 8 bars exp
at 104 m1 1.0->0.2 over 8 bars lin
at 112 cue outro
at 120 cue outro2
