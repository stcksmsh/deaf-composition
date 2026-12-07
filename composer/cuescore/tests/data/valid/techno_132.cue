# Techno, 132 bpm, 128 bars: intro, build, drop, break, second drop, outro.
tempo 132
meter 4/4
bars 128
seed 11
roster kick bass hat clap pad lead

cue intro:  kick hat
cue groove: kick bass hat
cue full:   kick bass hat clap
cue break:  pad
cue break2: pad lead
cue peak:   kick bass hat clap lead
cue outro:  kick hat

section intro  0   16
section build  16  16
section drop   32  32
section break  64  16
section drop2  80  32
section outro  112 16

at 0   cue intro
at 8   m1 0.1->0.5 over 8 bars exp      # filter opens into the build
at 16  cue groove                       # bass enters
at 24  m2 0.0->0.6 over 8 bars smooth   # riser into the drop
at 32  cue full                         # clap enters
at 48  m1 0.5->0.7 over 8 bars lin
at 56  m3 0.0->1.0 over 8 bars exp      # low-cut sweep: everything but the pad drops out at 64
at 64  cue break
at 64  morph pad wide over 16 beats
at 72  m1 0.7->0.2 over 4 bars log
at 76  cue break2                       # lead enters
at 76  m2 0.6->1.0 over 4 bars exp      # short riser back into the drop
at 80  cue peak
at 96  morph lead open over 16 beats
at 104 m1 0.2->0.0 over 8 bars lin      # filter closes into the outro
at 112 cue outro
