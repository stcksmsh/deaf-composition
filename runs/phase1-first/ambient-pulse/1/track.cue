# ambient-pulse: D Dorian, 80 bpm, 112 bars.
# dawn (drone alone), swell (pulse, then pad), bloom (bell, sub), hush (staged thinning), fade (hard cut).
tempo 80
meter 4/4
bars 112
seed 1
roster drone pad pulse bell sub

cue c_dawn:  drone
cue c_pulse: drone pulse
cue c_pad:   drone pad pulse
cue c_bell:  drone pad pulse bell
cue c_sub:   drone pad pulse bell sub
cue c_drift: drone pad pulse bell sub
cue c_thin1: drone pad pulse sub
cue c_thin2: drone pad pulse
cue c_hush:  drone pad
cue c_fade:  drone

section dawn  0  16
section swell 16 32
section bloom 48 32
section hush  80 16
section fade  96 16

at 0   cue c_dawn
at 12  morph pad warm over 16 beats      # lead-in to bar 16
at 16  cue c_pulse                       # pulse enters
at 24  cue c_pad                         # pad enters
at 32  m1 0.2->0.6 over 16 bars smooth   # pad cutoff opens under the warm morph
at 40  m3 0.0->0.4 over 8 bars lin       # pulse brightens into the bell entry
at 48  cue c_bell                        # bell enters with the motif
at 52  morph pad glass over 16 beats
at 56  cue c_sub                         # sub enters
at 60  m2 0.0->0.5 over 16 bars smooth   # room and echo widen
at 64  cue c_drift                       # bell moves to bank B, the broken motif
at 72  morph pad dark over 16 beats
at 74  cue c_thin1                       # bell leaves
at 77  cue c_thin2                       # sub leaves
at 80  cue c_hush                        # pulse leaves, pad moves to bank B
at 80  m1 0.6->0.3 over 12 bars log
at 96  cue c_fade
at 96  hard_cut "pad leaves at once, the drone is left alone in the space tail"
at 100 morph drone warm over 16 beats
at 104 m2 0.5->0.2 over 8 bars lin
