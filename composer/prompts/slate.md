Write a slate of 8 track briefs. Each brief is a different track; together they should
cover the owner's taste space: French touch, filter house, electro, IDM, techno and ambient.
You choose what each track is. A listener hears the 8 tracks one after another, so no two
may sound like variants of one track: spread them across tempo, groove family, key and mode,
form (how many sections, how long) and roster.

Rules for every brief:
- `tempo_bpm`: a whole number, 60 to 150. Spread the slate across that range; slow, sparse
  tracks are welcome.
- `groove`: the groove family, exactly one of `four-on-the-floor`, `shuffled-house`,
  `electro-break`, `broken-idm`, `beatless`. Use at least four of them across the slate and
  at most two briefs per family. No hip-hop beats and no drum and bass.
- `key`: `<root> <mode>`, the root one of the 12 pitch names (`C`, `F#`, `Bb` ...) and the
  mode one of `major minor dorian phrygian lydian mixolydian aeolian locrian`. `root`: the
  same root alone. Use different roots and at least four different modes across the slate.
- `sections`: they tile the track, 64 to 160 bars in all, each a multiple of 4 bars, 8 to 64
  bars long. Section and motif names are labels: one lowercase word or two joined by `-`, at
  most 16 characters (`intro`, `drop-2`). Vary the section count (from 3 to 8) and the lengths across the slate.
- `motif`: one recurring step pattern of 8 or 16 steps in the patch DSL's melodic step syntax
  (semitones from the voice root, `.` for a rest, `n?p` for a step played with p %
  probability), and the voice that plays it.
- `roster`: 4 to 6 voices. Each names one composite: `analog-voice`, `drum-kit`,
  `sequenced-part` or `sequenced-part-sub`. A `drum-kit` voice plays one row, so name the
  row (`kick snare clap chat ohat tom perc1 perc2`); several drum rows are several voices.
  Two drum-kit voices may both play row `kick` (for example a short and a long kick that the
  score crossfades). A `beatless` track has no kick. Vary the rosters across the slate.
- `macros`: what each macro (`m1` to `m8`) moves and when.
- The fields above and nothing else. The words (section and motif names, `sections[].plan`,
  `roster[].part`, `macros[].target` and `.use`) state concrete musical facts only: what plays, on which steps or bars, which
  parameter moves from where to where. No artist names, no mood adjectives (dark, dreamy,
  euphoric, hypnotic ...) in place of a constraint, no concept, story, image or philosophy.

How distinct the briefs are is measured, from the structured fields only, as the mean of five
parts in 0..1: tempo (difference / 30 bpm, capped at 1), groove (0 same family, 1 different),
key (semitones between the roots the short way round / 12, plus 0.5 for a different mode),
form (summed difference of section lengths in order, padded with 0, over the longer track's
bars) and roster (1 - the overlap of composites, drum-kit voices counted by row). Every pair
must be at least 0.3 apart; a brief closer than that to an earlier one is sent back.

Answer with one JSON array of 8 brief objects in a ```json fenced block and nothing else:

```json
[
  {
    "tempo_bpm": 124,
    "groove": "four-on-the-floor",
    "key": "F minor",
    "root": "F",
    "sections": [{"name": "intro", "bars": 16, "plan": "what enters, which macro moves"}],
    "motif": {"name": "stab", "steps": "0 . . 3 . . 7 . . . . . . . . .", "voice": "stab"},
    "roster": [
      {"voice": "kick", "composite": "drum-kit", "row": "kick", "part": "every quarter note"},
      {"voice": "bass", "composite": "analog-voice", "part": "16th notes on the root, cutoff on m1"}
    ],
    "macros": [{"macro": "m1", "target": "bass cutoff", "use": "rises over the 16 bars before bar 32"}]
  }
]
```
{{PREVIOUS}}
