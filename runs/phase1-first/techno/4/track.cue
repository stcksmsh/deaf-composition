# Techno, 132 bpm, 144 bars: intro, build, drop, break, build2, drop2, outro.
tempo 132
meter 4/4
bars 144
seed 4
roster kick hat clap bass stab pad

cue intro:  kick hat
cue groove: kick hat bass
cue stabin: kick hat bass stab
cue drop:   kick hat bass clap stab
cue break:  stab pad
cue rise1:  kick hat stab pad
cue rise2:  kick hat bass stab pad
cue rise3:  kick hat bass stab
cue peak:   kick hat bass clap stab
cue out1:   kick hat bass clap
cue out2:   kick hat bass
cue outro:  kick hat

section intro  0   16
section build  16  16
section drop   32  32
section break  64  16
section build2 80  16
section drop2  96  32
section outro  128 16

at 0   cue intro
at 0   m1 0.1->0.1 over 1 bars lin        # filter rests closed
at 8   m1 0.1->0.35 over 8 bars exp       # lead-in to the build
at 16  cue groove                         # bass enters
at 16  m1 0.35->0.8 over 16 bars exp      # long filter build into the drop
at 20  cue stabin                         # stab enters
at 32  cue drop                           # clap enters
at 40  m2 0.0->0.5 over 8 bars lin        # echo throws on the stab
at 56  m1 0.8->0.3 over 8 bars log        # filter closes into the break
at 64  cue break                          # kick, hat, bass, clap leave; pad enters
at 64  morph pad wide over 16 beats
at 72  m3 0.2->0.9 over 8 bars exp        # pad opens, prepares the return
at 80  cue rise1                          # kick and hat return
at 80  m1 0.3->1.0 over 16 bars exp       # second long build
at 84  cue rise2                          # bass enters
at 88  cue rise3                          # pad leaves
at 96  cue peak                           # clap returns
at 104 morph stab open over 16 beats
at 104 m1 1.0->0.4 over 8 bars lin
at 120 m2 0.5->0.0 over 8 bars lin        # echo pulled back before the outro
at 122 cue out1                           # stab leaves
at 125 cue out2                           # clap leaves
at 128 cue outro                          # bass leaves
at 136 m1 0.4->0.0 over 8 bars lin
