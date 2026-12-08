# electro-acid: 118 bpm, E Phrygian, 128 bars
tempo 118
meter 4/4
bars 128
seed 2
roster kick snare chat bass acid

cue intro:        kick chat
cue intro_snare:  kick snare chat
cue build:        kick snare chat bass
cue build_acid:   kick snare chat bass acid
cue drop:         kick snare chat bass acid
cue break:        chat acid
cue break_bass:   chat acid bass
cue break_kick:   kick chat acid bass
cue drop2:        kick snare chat bass acid
cue outro:        kick chat bass
cue outro_end:    kick chat

section intro 0 16
section build 16 16
section drop 32 32
section break 64 16
section drop2 80 32
section outro 112 16

at 0   cue intro
at 8   cue intro_snare                  # snare enters
at 12  m2 0.0->0.4 over 4 bars lin      # bass drive up before the bass enters
at 16  cue build                        # bass enters
at 24  cue build_acid                   # acid enters
at 24  m1 0.0->0.5 over 8 bars exp      # acid filter opens into the drop
at 32  cue drop
at 48  m1 0.5->0.8 over 8 bars lin
at 56  m3 0.0->0.7 over 8 bars smooth   # echo send up into the break
at 64  cue break                        # kick, snare, bass leave
at 64  m1 0.8->0.3 over 8 bars log
at 72  morph acid squelch over 16 beats
at 74  cue break_bass                   # bass returns
at 76  cue break_kick                   # kick returns
at 80  cue drop2                        # snare returns
at 80  m3 0.7->0.1 over 4 bars lin
at 88  m2 0.4->1.0 over 8 bars exp
at 96  m1 0.3->1.0 over 8 bars exp
at 104 m1 1.0->0.2 over 8 bars lin      # filter closes into the outro
at 112 cue outro                        # acid and snare leave
at 120 cue outro_end                    # bass leaves
