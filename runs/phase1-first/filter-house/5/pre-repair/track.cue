# filter-house, 124 bpm, 128 bars
tempo 124
meter 4/4
bars 128
seed 5
roster kick clap hat bass chords

cue intro:  kick hat
cue intro2: kick hat chords
cue build1: kick hat chords bass
cue build2: kick clap hat bass chords
cue groove: kick clap hat bass chords
cue groove2: kick clap bass chords
cue groove3: kick bass chords
cue break:  bass chords
cue peak:   kick clap hat bass chords
cue peak2:  kick clap hat bass chords
cue outro:  kick hat chords
cue outro2: kick hat

section intro  0   16
section build  16  16
section groove 32  32
section break  64  16
section open   80  32
section outro  112 16

at 0   cue intro
at 0   m1 0.0->0.1 over 1 bars lin
at 8   cue intro2                         # chords enter, filter near closed
at 12  m1 0.1->0.3 over 4 bars lin        # lead-in to the build
at 16  cue build1                         # octave bass enters
at 20  cue build2                         # clap on 2 and 4
at 28  m1 0.3->0.5 over 4 bars lin        # lead-in to the groove
at 28  m2 0.0->0.3 over 4 bars lin        # echo send grows
at 32  cue groove                         # chords on busier bank B
at 40  m1 0.5->0.7 over 16 bars lin       # slow low-pass sweep
at 56  m1 0.7->0.2 over 8 bars lin        # filter closes into the break
at 56  m2 0.3->0.6 over 8 bars lin
at 58  cue groove2                        # hat leaves
at 61  cue groove3                        # clap leaves
at 64  cue break                          # kick leaves, chords and bass alone
at 64  morph chords soft over 16 beats
at 68  m1 0.2->1.0 over 12 bars exp       # filter fully open on bar 80
at 78  morph chords tight over 8 beats
at 80  cue peak                           # drums return, filter open
at 96  cue peak2                          # bass bank B, hat bank B
at 104 m1 1.0->0.4 over 8 bars lin        # lead-in to the outro
at 104 m2 0.6->0.2 over 8 bars lin
at 112 cue outro                          # bass and clap leave
at 112 m1 0.4->0.0 over 12 bars lin
at 120 cue outro2                         # chords drop out, kick and hat remain
