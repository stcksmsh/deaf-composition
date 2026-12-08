Tools you have (all in the references above):
- `fade` and `tone` lanes in the cue score, one line each: `at <bar> fade <voice> a->b over
  n bars <curve>` ramps the voice's level (0 silent, 1 its patch level); `at <bar> tone
  <voice> a->b over n bars <curve>` ramps its tone control (`cutoff` of an analog-voice,
  `tone` of a sequenced-part, `bus-tone` of a drum-kit). Curves `lin`, `exp`, `log`,
  `smooth`. `lin` on a fade is linear in gain, so most of an audible fade-in happens in its
  first bars; for a fade even in dB use `exp` in and `log` out.
- Macros `m1`..`m8`, each driving 1 to 16 params, ramped in the score.
- Snapshots (up to 16 per voice) and `morph` in the score for timbre changes.
- Two drum-kit voices may both play row `kick`, so two kick voices can be blended with fades.
- The glue bus's `duck` (-60dB..0dB) in the patch, and per-voice `duck` in the mix spec, to
  lower other voices under the kick.
- The mix spec: per-voice level, pan, filters, EQ, compressor and duck; buses; the master.
- A drum-kit's `tone` lane runs from 4kHz at 0 (hats darker but audible) to fully open at 1.
- Drum-kit rows are `kick snare clap chat ohat tom`. Rows `perc1` and `perc2` have no drum
  voice in this kit: the patch compiler rejects them.
