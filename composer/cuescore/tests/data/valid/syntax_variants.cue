   # Comments, blank lines and the accepted spacing variants.

tempo 128.5   # fractional bpm
meter 4/4
bars 32
seed 4
roster kick bass pad

cue start : kick      # space before the colon
cue more2:   kick bass

section in   0  16
section out  16 16

at 0  cue start
at 10 m4 0.25 -> 0.75 over 6 bars smooth   # spaces around the arrow
at 16 cue more2
at 16 hard_cut "a reason may contain # and 'quotes'"
