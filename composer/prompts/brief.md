Turn this style row into a concrete track brief.

Style row:
{{ROW}}

Rules:
- Keep the tempo and key/mode of the row exactly.
- Every constraint of the row must be met by something concrete in the brief: a voice, a
  pattern, a macro or a section.
- 64 to 160 bars in total. Sections tile the track; each is a multiple of 4 bars, 8 to 64
  bars long.
- One recurring motif: a step pattern of 8 or 16 steps in the patch DSL's melodic step
  syntax (semitones from the voice root, `.` for a rest, `n?p` for a step played with p %
  probability).
- A roster of 4 to 6 voices. Each names one composite: `analog-voice`, `drum-kit`,
  `sequenced-part` or `sequenced-part-sub`. A `drum-kit` voice plays one row, so name the
  row (`kick snare clap chat ohat tom perc1 perc2`); several drum rows are several voices.
- Concrete musical constraints only: tempo, key/mode, sections with bar lengths, the motif,
  the roster and what each voice plays. No mood words, no references to artists or
  genres outside the row. No hip-hop beats and no drum and bass.

Answer with one JSON object in a ```json fenced block and nothing else:

```json
{
  "tempo_bpm": 132,
  "key": "F minor",
  "root": "F",
  "sections": [{"name": "intro", "bars": 16, "plan": "what enters, which macro moves"}],
  "motif": {"name": "stab", "steps": "0 . . 3 . . 7 . . . . . . . . .", "voice": "stab"},
  "roster": [
    {"voice": "kick", "composite": "drum-kit", "row": "kick", "part": "four-on-the-floor, every quarter note"},
    {"voice": "bass", "composite": "analog-voice", "part": "16th notes on the root, filter on macro m1"}
  ],
  "macros": [{"macro": "m1", "target": "bass cutoff", "use": "16-bar build before the drop"}]
}
```
