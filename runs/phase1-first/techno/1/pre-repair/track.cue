# Techno, 132 bpm, 144 bars: intro, build, drop, break, build2, drop2, outro.
tempo 132
meter 4/4
bars 144
seed 1
roster kick hat clap bass stab pad

cue pulse:  kick hat
cue bassin: kick hat bass
cue stabin: kick hat bass stab
cue full:   kick hat clap bass stab
cue hollow: stab pad
cue return: kick hat stab pad
cue return2: kick hat bass stab pad
cue return3: kick hat bass stab
cue peak:   kick hat clap bass stab
cue thin1:  kick hat clap bass
cue thin2:  kick hat bass
cue thin3:  kick hat

section intro  0   16
section build  16  16
section drop   32  32
section break  64  16
section build2 80  16
section drop2  96  32
section outro  128 16

at 0   cue pulse
at 8   m1 0.1->0.35 over 8 bars exp     # filter opens into the build
at 16  cue bassin                       # bass enters
at 16  m1 0.35->0.8 over 16 bars exp    # long build into the drop
at 20  cue stabin                       # stab enters
at 32  cue full                         # clap enters
at 40  m2 0.0->0.5 over 8 bars lin      # echo throw on the stab
at 56  m1 0.8->0.3 over 8 bars log      # filter closes into the break
at 64  cue hollow                       # kick, hat, bass and clap leave, pad enters
at 64  morph pad wide over 16 beats
at 72  m3 0.2->0.9 over 8 bars exp      # pad opens, preparing the return
at 80  cue return                       # kick and hat return
at 80  m1 0.3->1.0 over 16 bars exp     # second long build
at 84  cue return2                      # bass enters
at 88  cue return3                      # pad leaves
at 96  cue peak                         # clap returns, peak groove
at 104 morph stab open over 16 beats
at 104 m1 1.0->0.4 over 8 bars lin
at 120 m2 0.5->0.0 over 8 bars lin      # echo pulled back before the outro
at 122 cue thin1                        # stab leaves
at 125 cue thin2                        # clap leaves
at 128 cue thin3                        # bass leaves
at 136 m1 0.4->0.0 over 8 bars lin
