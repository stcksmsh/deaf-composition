# Techno, 132 bpm, F minor, 144 bars: intro, build, drop, break, build2, drop2, outro.
tempo 132
meter 4/4
bars 144
seed 3
roster kick hat clap bass stab pad

cue intro:   kick hat
cue groove:  kick hat bass
cue build:   kick hat bass stab
cue drop:    kick hat clap bass stab
cue break:   stab pad
cue return:  kick hat stab pad
cue return2: kick hat bass stab pad
cue build2:  kick hat bass stab
cue peak:    kick hat clap bass stab
cue thin1:   kick hat clap bass
cue thin2:   kick hat bass
cue outro:   kick hat

section intro  0   16
section build  16  16
section drop   32  32
section break  64  16
section build2 80  16
section drop2  96  32
section outro  128 16

at 0   cue intro
at 0   m1 0.1->0.1 over 1 bars lin      # rest the filter closed
at 0   m3 0.2->0.2 over 1 bars lin      # rest the pad tone
at 8   m1 0.1->0.35 over 8 bars exp     # intro filter opens into the build
at 16  cue groove                       # bass enters
at 16  m1 0.35->0.8 over 16 bars exp    # long filter build into the drop
at 20  cue build                        # stab enters
at 32  cue drop                         # clap enters
at 40  m2 0.0->0.5 over 8 bars lin      # echo throws on the stab
at 56  m1 0.8->0.3 over 8 bars log      # filter closes: kick, hat, clap and bass leave at 64
at 64  cue break                        # pad enters
at 64  morph pad wide over 16 beats
at 72  m3 0.2->0.9 over 8 bars exp      # pad opens, preparing the return
at 80  cue return                       # kick and hat return
at 80  m1 0.3->1.0 over 16 bars exp     # second long build
at 84  cue return2                      # bass enters
at 88  cue build2                       # pad leaves
at 96  cue peak                         # clap returns
at 104 morph stab open over 16 beats
at 104 m1 1.0->0.4 over 8 bars lin
at 120 m2 0.5->0.0 over 8 bars lin      # echo pulled back before the outro
at 122 cue thin1                        # stab leaves
at 125 cue thin2                        # clap leaves
at 128 cue outro                        # bass leaves
at 136 m1 0.4->0.0 over 8 bars lin
