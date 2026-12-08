# s1-5: 120 bars
tempo 120
meter 4/4
bars 120
seed 1
roster kick ohat perc chord bass

cue c_intro:   kick
cue c_intro2:  kick ohat
cue c_filter:  kick ohat chord
cue c_groove:  kick ohat chord bass
cue c_full:    kick ohat perc chord bass
cue c_break:   ohat perc chord
cue c_return:  kick ohat perc chord bass
cue c_return2: kick ohat perc chord bass
cue c_out1:    kick ohat perc bass
cue c_out2:    kick ohat bass
cue c_out3:    kick ohat

section intro     0   16
section filter    16  16
section groove    32  32
section breakdown 64  16
section return    80  24
section outro     104 16

at 0   cue c_intro
at 8   cue c_intro2
at 8   fade ohat 0->1 over 2 bars lin
at 12  tone ohat 0.7->1 over 4 bars smooth
at 16  cue c_filter
at 16  m1 0->1 over 16 bars lin
at 32  cue c_groove
at 32  fade bass 0->1 over 2 bars lin
at 40  cue c_full
at 40  fade perc 0->1 over 2 bars lin
at 48  m2 0->1 over 8 bars smooth
at 60  fade bass 1->0 over 4 bars lin
at 64  cue c_break
at 64  m1 1->0.15 over 8 bars smooth
at 72  m1 0.15->1 over 8 bars smooth
at 80  cue c_return
at 80  fade bass 0->1 over 2 bars lin
at 88  cue c_return2
at 88  morph chord bright over 16 beats
at 100 fade chord 1->0 over 4 bars lin
at 104 cue c_out1
at 106 fade perc 1->0 over 2 bars lin
at 108 cue c_out2
at 108 fade bass 1->0 over 4 bars lin
at 112 cue c_out3
