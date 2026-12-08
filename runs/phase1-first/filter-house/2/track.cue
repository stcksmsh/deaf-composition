# Filter house, 124 bpm, 128 bars: intro, build, groove, break, open, outro.
tempo 124
meter 4/4
bars 128
seed 2
roster kick clap hat bass chords

cue intro:   kick hat
cue intro2:  kick hat chords
cue build:   kick hat bass chords
cue build2:  kick clap hat bass chords
cue groove:  kick clap hat bass chords
cue groove2: kick clap bass chords
cue groove3: kick bass chords
cue break:   bass chords
cue open:    kick clap hat bass chords
cue open2:   kick clap hat bass chords
cue outro:   kick hat chords
cue outro2:  kick hat

section intro  0   16
section build  16  16
section groove 32  32
section break  64  16
section open   80  32
section outro  112 16

at 0   cue intro
at 8   cue intro2                         # chords enter near closed
at 8   m1 0.0->0.1 over 4 bars lin
at 12  m1 0.1->0.3 over 4 bars lin        # lead-in to the build
at 16  cue build                          # bass enters
at 20  cue build2                         # clap enters
at 28  m1 0.3->0.5 over 4 bars lin        # lead-in to the groove
at 28  m2 0.0->0.3 over 4 bars lin
at 32  cue groove                         # chords switch to bank B
at 40  m1 0.5->0.7 over 16 bars smooth    # slow sweep
at 56  m1 0.7->0.2 over 8 bars lin        # closes into the break
at 58  cue groove2                        # hat leaves
at 61  cue groove3                        # clap leaves
at 64  cue break                          # kick leaves
at 64  morph chords soft over 16 beats
at 68  m1 0.2->1.0 over 12 bars exp       # filter fully open on bar 80
at 80  cue open                           # drums return, chords on bank B
at 80  morph chords tight over 8 beats
at 88  m2 0.3->0.6 over 8 bars lin
at 96  cue open2                          # bass, kick and hat on bank B
at 104 m1 1.0->0.4 over 8 bars lin        # lead-in to the outro
at 104 m2 0.6->0.0 over 8 bars lin
at 112 cue outro                          # bass and clap leave
at 112 m1 0.4->0.0 over 12 bars lin
at 120 cue outro2                         # chords leave
