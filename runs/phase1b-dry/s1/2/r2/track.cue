# s1-2: 78 bpm, 80 bars
tempo 78
meter 4/4
bars 80
seed 1
roster pulse pad arp bass lead

cue c1: pulse
cue c2: pulse pad
cue c3: pulse pad arp
cue c4: pulse pad arp bass
cue c5: pulse pad arp bass lead
cue c6: pad arp
cue c7: pulse pad arp

section pulse 0 16
section arp 16 16
section full 32 24
section gap 56 8
section return 64 16

at 0  cue c1
at 8  cue c2
at 8  fade pad 0.3->1 over 8 bars exp        # lead-in ending on 16
at 16 cue c3
at 24 m1 0->1 over 8 bars smooth             # arp tone opens, lead-in ending on 32
at 32 cue c4
at 32 fade bass 0.05->1 over 4 bars exp
at 32 morph pad open over 16 beats
at 40 cue c5
at 40 fade lead 0.05->1 over 4 bars exp
at 40 m2 0->1 over 8 bars lin                # echo feedback 20% -> 60%
at 56 cue c6
at 56 hard_cut "bass, lead and pulse exit together on bar 56"
at 56 fade pad 0.6->1 over 8 bars smooth     # lead-in ending on 64
at 64 cue c7
at 64 morph pad home over 16 beats
at 72 m1 1->0 over 8 bars smooth             # arp tone closes to 600Hz
