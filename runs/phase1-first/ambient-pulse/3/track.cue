# ambient-pulse: D Dorian, 80 bpm, 112 bars
tempo 80
meter 4/4
bars 112
seed 3
roster drone pad pulse bell sub

cue cdawn:  drone
cue cpulse: drone pulse
cue cpad:   drone pulse pad
cue cbell:  drone pulse pad bell
cue csub:   drone pulse pad bell sub
cue cbellb: drone pulse pad bell sub
cue cthin1: drone pulse pad sub
cue cthin2: drone pulse pad
cue chush:  drone pad
cue cfade:  drone

section dawn  0  16
section swell 16 32
section bloom 48 32
section hush  80 16
section fade  96 16

at 0   cue cdawn
at 12  morph pad warm over 16 beats       # lead-in to the swell
at 16  cue cpulse                         # pulse enters
at 24  cue cpad                           # pad enters
at 32  m1 0.2->0.6 over 16 bars smooth    # pad cutoff opens
at 40  m3 0.0->0.4 over 8 bars lin        # pulse brightens into the bell
at 48  cue cbell                          # bell enters
at 52  morph pad glass over 16 beats
at 56  cue csub                           # sub enters
at 60  m2 0.0->0.5 over 16 bars smooth    # space widens
at 64  cue cbellb                         # bell on bank B
at 72  morph pad dark over 16 beats
at 74  cue cthin1                         # bell leaves
at 77  cue cthin2                         # sub leaves
at 80  cue chush                          # pulse leaves
at 80  m1 0.6->0.3 over 12 bars log
at 96  cue cfade                          # pad leaves
at 96  hard_cut "the room empties to the drone and its space tail"
at 100 morph drone warm over 16 beats
at 104 m2 0.5->0.2 over 8 bars lin
