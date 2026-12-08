# Intent table

There is no automated "is this good" signal, and the loop does not fake one. Instead the
composer says what its track does, in numbers, and the critic measures the same numbers on
the render. The difference is the **gap list** the critic loop (`composer/loop.py`,
docs/composer.md) revises from. The composer sets every target and every tolerance; nothing
here judges a musical choice.

The composer writes the table as JSON in one ```intent block, next to its ```patch, ```cue
and ```mix blocks. `composer/intent.py` parses it (`parse`), checks it against the score
(`check`: section names in the score's order, voices in the roster, runs inside the track,
the payoff with 8 bars on each side) and computes the gaps (`gaps`). A table that does not
parse or fails the check goes to the repair call like a DSL error.

## Format

```json
{
  "sections": [
    {"name": "intro", "voices": ["kick", "hat"], "loudness_lu": -4, "density": 6, "emphasis": "low"},
    {"name": "build", "voices": ["kick", "hat", "bass"], "loudness_lu": -1.5, "density": 7, "emphasis": "low"},
    {"name": "drop", "voices": ["kick", "hat", "bass", "stab"], "loudness_lu": 1.5, "density": 9, "emphasis": "sub"},
    {"name": "outro", "voices": ["kick", "hat"], "loudness_lu": -3, "density": 6, "emphasis": "low"}
  ],
  "voices": [
    {"voice": "kick", "runs": [{"enter": 0, "exit": 64, "rise_bars": 0, "fall_bars": 0}]},
    {"voice": "hat", "runs": [{"enter": 0, "exit": 64, "rise_bars": 0, "fall_bars": 2}]},
    {"voice": "bass", "runs": [{"enter": 16, "exit": 48, "rise_bars": 4, "fall_bars": 0}]},
    {"voice": "stab", "runs": [{"enter": 32, "exit": 48, "rise_bars": 0, "fall_bars": 4}]}
  ],
  "payoff": {"bar": 32, "loudness_lu": 2, "density": 2, "band": "sub", "band_db": 6},
  "tolerance": {"plays": 1, "loudness_lu": 1.5, "density": 2, "emphasis_db": 3, "enter_bar": 1,
                "exit_bar": 1, "rise_bars": 1, "fall_bars": 1, "payoff_lu": 1, "payoff_density": 2,
                "payoff_band_db": 3}
}
```

This is a 64-bar track with sections intro 0-16, build 16-32, drop 32-48 and outro 48-64.
The bass fades in over 4 bars at bar 16. At the payoff (bar 32) the stab enters, the track
gets 2 LU louder and 2 onsets per bar denser, and the sub band comes up by 6 dB.

- `sections`: one per score section, in the score's order. `voices` (required) lists the
  voices that play in the section. `loudness_lu` is the section's loudness relative to the
  whole track, `density` is onsets per bar, and `emphasis` is the band that should carry the
  most energy (`sub`, `low`, `lowmid`, `mid`, `high`, `air`). The last three are optional.
- `voices`: each voice's runs. A run is `enter` (the first bar it sounds) and `exit` (the
  first bar it no longer sounds; the track's bar count if it plays to the end). `rise_bars`
  and `fall_bars` (optional) say how it enters and leaves: 0 is a cut, n a fade or a filter
  opening of n bars. The critic measures level, so a filter entry counts as the bars its
  level takes to come up. A voice left out of `voices` has no entry gaps.
- `payoff`: the bar where the payoff lands (on the 4-bar grid, with 8 bars on each side)
  and what changes there, all optional: `loudness_lu` and `density` (the 8 bars from the
  payoff minus the 8 bars before), and `band` with `band_db` (that band's level change).
- `tolerance`: one per quantity, all 11 required, in the quantity's unit. A gap is within
  when `|intended - measured| <= tolerance`. Any value of at least 0 is allowed; a
  tolerance of 0 or wider than the "wide" column below is flagged in the record so the
  owner can see it.

## Field to feature

Every field maps to a measured feature of `critic-features/1` (docs/critic-report.md).
`composer/intent.py`'s `FIELDS` holds the same table, and a test checks they agree.

| field | measured feature | quantity |
|---|---|---|
| `sections[].name` | `mix.sections[].name` (the score's sections) | - |
| `sections[].voices` | bars inside the section that each voice sounds in: its `stems.entries` runs (`on_bar` to `off_bar`, a bar is on above -60 dBFS) overlapped with the section; intended is the section's length for a listed voice, 0 for any other | `plays` |
| `sections[].loudness_lu` | `mix.sections[].lufs` minus `mix.track.lufs` | `loudness_lu` |
| `sections[].density` | `mix.sections[].onsets_per_bar` | `density` |
| `sections[].emphasis` | `mix.sections[].bands_db`: the loudest band; the gap is the loudest band's level minus the named band's, dB (0 when the named band is the loudest) | `emphasis_db` |
| `voices[].voice` | `stems.voices` (the stems of the roster) | - |
| `voices[].runs[].enter` | `on_bar` of the voice's measured run whose `on_bar` is nearest | `enter_bar` |
| `voices[].runs[].exit` | `off_bar` of the measured run that overlaps the intended run and whose `off_bar` is nearest (any run if none overlaps) | `exit_bar` |
| `voices[].runs[].rise_bars` | `rise_bars` of the run matched for `enter` | `rise_bars` |
| `voices[].runs[].fall_bars` | `fall_bars` of the run matched for `exit` | `fall_bars` |
| `payoff.bar` | the 4-bar blocks `mix.blocks[]` from the payoff bar and before it | - |
| `payoff.loudness_lu` | power mean of `mix.blocks[].lufs` over the 8 bars from the payoff minus the same over the 8 bars before | `payoff_lu` |
| `payoff.density` | mean `mix.blocks[].onsets_per_bar`, the same two spans | `payoff_density` |
| `payoff.band`, `payoff.band_db` | power mean of `mix.blocks[].bands_db[band]`, the same two spans | `payoff_band_db` |
| `tolerance.<quantity>` | the quantity's gap | - |

## Gaps

`gaps(intent, features)` is deterministic. It lists, in this order: per section, the bars
played by every voice that is listed or sounds there, then loudness, density and emphasis;
per voice run, enter, exit, rise and fall; then the payoff. Each gap has a `key` that stays
the same across rounds (`drop/bass/plays`, `bass/run1/enter_bar`, `payoff/sub_db`), the
`section`, the `voice` (or null), the `quantity`, `intended`, `measured`, `tolerance`,
`gap` (`|intended - measured|`, null when the critic could not measure it) and `within`.

The loop compares rounds by two numbers (`summary`): the **gap count** (gaps outside their
tolerance) and the **total gap**, the sum of each outside gap's excess over its tolerance in
the quantity's scale units, so bars, LU and dB add up. A gap that could not be measured
counts as 4 units.

| quantity | unit | scale | wide above |
|---|---|---|---|
| `plays` | bars | 4 | 8 |
| `loudness_lu` | LU | 1 | 6 |
| `density` | onsets per bar | 2 | 8 |
| `emphasis_db` | dB | 3 | 20 |
| `enter_bar`, `exit_bar` | bars | 4 | 8 |
| `rise_bars`, `fall_bars` | bars | 1 | 8 |
| `payoff_lu` | LU | 1 | 6 |
| `payoff_density` | onsets per bar | 2 | 8 |
| `payoff_band_db` | dB | 3 | 20 |

Example: the bass above enters at bar 20 instead of 16. Its `bass/run1/enter_bar` gap is 4
bars, outside the 1-bar tolerance by 3 bars, which adds 0.75 to the total.

## Frozen after round 0

The intent table is written once, in round 0, and frozen: targets and tolerances alike.
Revisions (rounds 1..3) change the patch, the cue score and the mix spec only, and every
round's gaps, the stop rules and the "did it move" report use round 0's table. A gap
therefore closes only when the render moves toward its target, not because a target moved
onto the render or a tolerance was widened. An ```intent block in a revision is ignored; if
it differs from round 0's table, the round records `intent_edit_ignored: true` and the
fields it would have changed (`intent_edit`). A voice of the table that a revision drops
from the score is not an error: its gaps stay in the list, measured as absent. It plays 0
bars in each section where the table lists it, and each of its run quantities scores the
largest gap any run inside the track could have (`max(intended, track bars - intended)`), so
removing a voice never scores better than playing it anywhere. Where the table has it
silent, its absence is no gap.

Progress between two rounds is reported per gap key (`moved` in each `round.json`, against
the round it revised; `moved_since_round0` in `record.json`, the kept round against round
0): the frozen target, the measured value and the gap in both rounds, and whether the
measured value moved toward the target, moved away, did not move, is now within or stayed
within its tolerance.

## Informational metrics

`metrics(features, intent)` gives numbers per track that are reported, not used as the loop
signal:

- `sharpness`: each voice's runs with their rise and fall in bars (entry and exit sharpness).
- `entry_spacing`: every run start in bar order with the bars since the previous one.
- `grid8`: how many entries and exits (exits at the last bar left out) fall on the 8-bar
  grid, and the share.
- `payoff`: the change across the intent's payoff bar (8 bars after against 8 before) in
  loudness, density and every band.
- `evolution`: per 16 bars, the mean spectral change between consecutive 8-bar blocks
  (`mix.change`), and the mean over the track.
- `kick`: per voice, the mean `duck_db` (ducking depth) and `low_vs_kick_db` (masking of
  the kick) over the sections where it sounds with the kick.
