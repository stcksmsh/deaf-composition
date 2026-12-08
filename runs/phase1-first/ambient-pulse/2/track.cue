# ambient-pulse: 80 bpm, 112 bars. Drone dawn, pulse and pad swell, bell and sub bloom, staged thinning, hard cut to the fade.
tempo 80
meter 4/4
bars 112
seed 2
roster drone pad pulse bell sub

cue dawn:   drone
cue swell1: drone pulse
cue swell2: drone pad pulse
cue bloom1: drone pad pulse bell
cue bloom2: drone pad pulse bell sub
cue bloom3: drone pad pulse bell sub
cue thin1:  drone pad pulse sub
cue thin2:  drone pad pulse
cue hush:   drone pad
cue fade:   drone

section dawn  0  16
section swell 16 32
section bloom 48 32
section hush  80 16
section fade  96 16

at 0   cue dawn
at 12  morph pad warm over 16 beats     # lead-in to the pulse entry at 16
at 16  cue swell1                       # pulse enters
at 24  cue swell2                       # pad enters
at 32  m1 0.2->0.6 over 16 bars smooth  # pad cutoff opens
at 40  m3 0.0->0.4 over 8 bars lin      # pulse brightens into the bell entry
at 48  cue bloom1                       # bell enters
at 52  morph pad glass over 16 beats
at 56  cue bloom2                       # sub enters
at 60  m2 0.0->0.5 over 16 bars smooth  # room and echo widen
at 64  cue bloom3                       # bell switches to bank B
at 72  morph pad dark over 16 beats
at 74  cue thin1                        # bell leaves
at 77  cue thin2                        # sub leaves
at 80  cue hush                         # pulse leaves, pad plays bank B
at 80  m1 0.6->0.3 over 12 bars log
at 96  cue fade                         # pad leaves
at 96  hard_cut "everything but the drone vanishes, leaving the space tail"
at 100 morph drone warm over 16 beats
at 104 m2 0.5->0.2 over 8 bars lin
