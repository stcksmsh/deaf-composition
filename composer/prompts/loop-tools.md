Tools you have (all in the references above):
- `fade` and `tone` lanes in the cue score, one line each: `at <bar> fade <voice> a->b over
  n bars <curve>` ramps the voice's level (0 silent, 1 its patch level); `at <bar> tone
  <voice> a->b over n bars <curve>` ramps its tone control (`cutoff` of an analog-voice,
  `tone` of a sequenced-part, `bus-tone` of a drum-kit). Curves `lin`, `exp`, `log`,
  `smooth`. `lin` on a fade is linear in gain, so most of an audible fade-in happens in its
  first bars; for a fade even in dB use `exp` in and `log` out.
- Macros `m1`..`m8`, each driving 1 to 16 params, ramped in the score.
- The `space` bus (echo, then room) is on every voice, drums included. It is dry unless the
  patch sets it: `echo` and `room` start at 0%. `sync` locks the echo to the tempo (default
  3, a dotted 1/8; 1 a 1/16, 2 a 1/8, 4 a 1/4); a `bus space time` line instead plays a free
  time. `space.echo`, `space.room`, `space.feedback` and `space.decay` are macro targets, e.g.
  `macro m3 space.echo 0%..35% space.feedback 30%..60%`, which the score can ramp: wet in a
  breakdown, an echo throw on the bar before a drop (`at 31 m3 0->1 over 1 bars lin`, then
  `at 32 m3 1->0 over 2 bars lin`), dry under a busy groove.
- Variation: per-step probability (`n?p`, `x?p`) and banks B/C vary a pattern, and `bank
  <cue> <voice> <B|C>` picks one per cue; macros ramped in the score make builds.
- Snapshots (up to 16 per voice) and `morph` in the score for timbre changes.
- Two drum-kit voices may both play row `kick`, so two kick voices can be blended with fades.
- The glue bus's `duck` (-60dB..0dB) in the patch, and per-voice `duck` in the mix spec, to
  lower other voices under the kick.
- The mix spec: per-voice level, pan, filters, EQ, compressor and duck; buses; the master.
- A drum-kit's `tone` lane runs from 4kHz at 0 (hats darker but audible) to fully open at 1.
- Drum-kit rows are `kick snare clap chat ohat tom`. Rows `perc1` and `perc2` have no drum
  voice in this kit: the patch compiler rejects them.
