This slate of track briefs was written to the slate rules (the same rules as for any brief:
fields, ranges, groove families, roster, prose limited to concrete musical facts):

```json
{{SLATE}}
```

Brief {{INDEX}} (1-based) is too close to brief {{CLOSE}}: their distance is {{DISTANCE}},
below {{THRESHOLD}}. The distance is the mean of five parts in 0..1: tempo (difference / 30
bpm, capped at 1), groove (0 same family, 1 different), key (semitones between the roots
the short way round / 12, plus 0.5 for a different mode), form (summed difference of section
lengths in order, padded with 0, over the longer track's bars) and roster (1 - the overlap of
composites, drum-kit voices counted by row).

Write a new brief {{INDEX}} that is at least {{THRESHOLD}} away from every other brief of the
slate. Same rules: tempo 60 to 150, groove one of `four-on-the-floor shuffled-house
electro-break broken-idm beatless`, `key` as `<root> <mode>` and `root`, sections 8 to 64
bars each in multiples of 4 and 64 to 160 bars in all, an 8- or 16-step motif, 4 to 6
voices, macros `m1` to `m8`, section and motif names one lowercase word or two joined by `-`,
and nothing else. No artist names, no mood adjectives, no concept text, no
hip-hop beats, no drum and bass.

Answer with that one brief as a JSON object in a ```json fenced block and nothing else.
