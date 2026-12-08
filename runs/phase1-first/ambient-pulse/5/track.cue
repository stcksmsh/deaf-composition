# Ambient pulse, 80 bpm, 112 bars: dawn drone, swell, bloom, staged thinning, hard cut to the fade.
tempo 80
meter 4/4
bars 112
seed 5
roster drone pad pulse bell sub

cue open:     drone
cue pulsing:  drone pulse
cue padded:   drone pad pulse
cue belled:   drone pad pulse bell
cue subbed:   drone pad pulse bell sub
cue subbed_b: drone pad pulse bell sub
cue nobell:   drone pad pulse sub
cue nopulse:  drone pad
cue bare:     drone

section dawn  0  16
section swell 16 32
section bloom 48 32
section hush  80 16
section fade  96 16

at 0   cue open
at 12  morph pad warm over 16 beats      # lead-in to bar 16
at 16  cue pulsing                       # pulse enters
at 24  cue padded                        # pad enters
at 24  m1 0.0->0.2 over 8 bars lin
at 32  m1 0.2->0.6 over 16 bars smooth   # pad cutoff opens
at 40  m3 0.0->0.4 over 8 bars exp       # lead-in to the bell at 48
at 48  cue belled                        # bell enters
at 52  morph pad glass over 16 beats
at 56  cue subbed                        # sub enters
at 60  m2 0.0->0.5 over 16 bars smooth   # room and echo widen
at 64  cue subbed_b                      # bell and pad move to bank B
at 72  morph pad dark over 16 beats
at 74  cue nobell                        # bell exits
at 77  cue padded                        # sub exits
at 80  cue nopulse                       # pulse exits
at 80  m1 0.6->0.3 over 12 bars lin
at 96  cue bare                          # pad exits
at 96  hard_cut "the pad and pulse world vanishes, leaving the drone and the space tail"
at 100 morph drone warm over 16 beats
at 104 m2 0.5->0.2 over 8 bars lin
