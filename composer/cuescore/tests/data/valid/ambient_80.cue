# Ambient pulse, 80 bpm, 104 bars: one long swell, a staged thinning, a hard cut to the fade.
tempo 80
meter 4/4
bars 104
seed 3
roster drone pulse pad bell sub

cue A:  drone
cue B:  drone pulse
cue C:  drone pulse pad
cue C2: drone pulse pad bell
cue D:  drone pulse pad bell sub
cue E:  drone pad
cue F:  drone

section dawn   0  16
section swell  16 48
section hush   64 24
section fade   88 16

at 0  cue A
at 12 morph drone warm over 16 beats    # drone warms up over the last 4 bars of dawn
at 16 cue B                             # pulse enters
at 24 cue C                             # pad enters
at 32 m1 0.2->0.6 over 16 bars smooth   # swell is 48 bars, so every 16-bar window needs a cue or ramp
at 48 m2 0.0->0.3 over 8 bars lin
at 58 cue C2                            # bell enters
at 61 cue D                             # sub enters
at 64 cue E                             # pulse, bell and sub leave together: staged by 58 and 61
at 66 m1 0.6->0.3 over 12 bars log
at 88 cue F
at 88 hard_cut "the room empties at once"
