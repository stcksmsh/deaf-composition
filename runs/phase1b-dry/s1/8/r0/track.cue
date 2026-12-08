# s1_8: 146 bpm, 160 bars
tempo 146
meter 4/4
bars 160
seed 1
roster kick ohat perc tom bass seq

cue c_a: kick
cue c_b: kick ohat
cue c_c: kick ohat bass
cue c_d: kick ohat bass perc
cue c_e: kick ohat bass perc seq
cue c_f: kick ohat bass perc seq tom
cue brk: ohat perc tom seq
cue pk:  kick ohat perc tom bass seq
cue pkb: kick ohat perc tom bass seq
cue o1:  kick ohat perc bass
cue o2:  kick ohat bass

section intro  0   16
section rumble 16  32
section seq    48  32
section break  80  16
section peak   96  48
section outro  144 16

at 0   cue c_a
at 8   cue c_b                              # ohat enters
at 12  tone kick 0.7->1.0 over 4 bars smooth  # lead-in to bass entry
at 16  cue c_c                              # bass enters
at 24  cue c_d                              # perc enters
at 40  m1 0.0->1.0 over 8 bars exp          # bass cutoff 150Hz to 1.5kHz, ends on 48
at 48  cue c_e                              # seq enters
at 64  cue c_f                              # tom enters
at 72  fade bass 1->0 over 8 bars lin       # bass fades into the break
at 80  cue brk                              # kick and bass exit
at 80  m2 0.1->0.6 over 8 bars lin          # space room 10% to 60%
at 88  m3 0.0->1.0 over 8 bars exp          # seq tone opens into the peak
at 96  cue pk                               # kick and bass re-enter
at 112 cue pkb                              # seq switches to bank B
at 128 m1 1.0->0.0 over 8 bars lin          # bass cutoff drops back
at 136 fade seq 1->0 over 8 bars lin        # seq fades before the outro
at 144 cue o1                               # seq and tom exit
at 152 cue o2                               # perc exits
