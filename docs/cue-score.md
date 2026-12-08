# Cue score

A cue score is a short text file (30-80 lines) that describes a track's form at bar level:
which voices sound when, which macros ramp, which voices morph, and where the sections are.
An LLM writes it; `composer/cuescore` checks it and compiles it to `score.json`
(schema `kabl-score/1`), which `kabl-render` plays.

Everything is in musical units: bars, beats, values 0-1. Bars are 0-based and an event
happens on its bar's downbeat. Errors are reported in DSL terms:

```
track.cue: line 13, field 'over': ramp runs past the last bar (32) [S09]
```

Every error in the file is reported, sorted by line, not just the first.

## Commands

```sh
python -m composer.cuescore check track.cue
python -m composer.cuescore meta track.cue --out score.meta.json
python -m composer.cuescore compile track.cue --binding binding.json --out score.json
```

`check` validates only and needs no binding. `meta` validates and writes only
`score.meta.json`, byte-identical to the sidecar `compile` writes; it needs no binding.
`compile` validates, resolves morph names through the binding, and writes `score.json` and
`score.meta.json` next to it. Exit code 0 means valid, 1 means the score has errors (nothing
is written), 2 means a file could not be read or the binding is malformed.

The binding comes from the patch, and the patch is compiled against the score's meta, so a
track is built in this order:

1. `python -m composer.cuescore meta track.cue --out track.score.meta.json`
2. `python -m composer.patch compile track.patch --score-meta track.score.meta.json --kabl <kabl> --out <dir>`
   (`docs/patch-dsl.md`; writes `<dir>/binding.json`)
3. `python -m composer.cuescore compile track.cue --binding <dir>/binding.json --out track.score.json`

Tests: `python3 -m unittest discover -s composer/cuescore/tests -t .` (stdlib only, Python 3.12).

## Syntax

One statement per line. `#` starts a comment that runs to the end of the line; blank lines
are ignored. Lines are split on whitespace like a shell splits them, so a `hard_cut` reason
is written in double quotes (and may then contain `#`). Names are letters, digits, `_` and
`-`, not starting with a digit.

### Header (all required, each once)

| statement | meaning |
|---|---|
| `tempo 132` | bpm, 20-300, may be fractional |
| `meter 4/4` | only 4/4 is accepted |
| `bars 96` | total bars |
| `seed 7` | whole number >= 0, passed to the renderer |
| `roster kick bass hat pad lead` | 1-8 voice names |

### Cues

```
cue A1: kick bass
cue B : kick bass hat pad lead
```

A cue names the roster voices that sound while it is active. A cue may list no voices
(silence). Cues are numbered 1, 2, ... in declaration order (at most 32); `score.json`
refers to them by number.

### Sections

```
section intro 0 16      # name, start bar, length in bars
```

Sections must tile the track: no gaps, no overlaps, from bar 0 to the last bar. Each
section start after bar 0 is a **boundary**.

### Events

Every event is `at <bar> <event>`, with `0 <= bar < bars`.

| event | meaning |
|---|---|
| `at 0 cue A1` | launch cue A1 on this downbeat |
| `at 12 m1 0.2->0.8 over 4 bars exp` | ramp macro 1 (m1-m8) from 0.2 to 0.8 over bars 12-15; curve `lin`, `exp`, `log` or `smooth`; spaces around `->` are allowed |
| `at 4 fade bass 0->1 over 4 bars lin` | ramp voice `bass`'s level: 0 is silent, 1 is the `level` its patch gives it; same values, curves and lengths as a macro ramp, no macro spent |
| `at 8 tone bass 0.2->0.9 over 8 bars smooth` | ramp voice `bass`'s tone control along its knob travel, 0 at the bottom, 1 at the top: `cutoff` of an `analog-voice`, `tone` of a `sequenced-part`, `bus-tone` of a `drum-kit` (a raw voice has none). A `drum-kit`'s 0 is 4kHz, not 20Hz, so its hats stay audible (docs/patch-dsl.md) |
| `at 24 morph pad bright over 8 beats` | morph voice `pad` to snapshot `bright` over 8 beats; at most 16 beats, kabl's longest morph |
| `at 64 hard_cut "drop falls straight into the outro"` | mark an unprepared boundary on purpose; the reason is required |

A ramp holds at its `to` value after it ends. Ramps on the same macro may not overlap
(one may start on the bar the previous one ends); the same rule holds for each voice's
`fade` and its `tone`, which are separate lanes (S10). Before a voice's first `fade` its
level sits at that fade's `from`, so a fade in from 0 keeps the voice silent until it
starts; the same goes for `tone`. A voice with no `fade` plays at its patch level. Ramps and morphs may not run past the
last bar. The track needs a cue event at bar 0. Two cue events on the same bar launch in
file order, so the last one decides which voices sound on that bar. `hard_cut` produces no
event in `score.json`.

### Voice activity

On each bar the voices of the active cue (the last cue launched on or before that bar)
sound. A voice **enters** on a bar where it sounds and did not on the bar before, and
**exits** on a bar where it stopped. Bar 0 has no entries or exits. Launching the cue that
is already active changes nothing.

## Transition rules

No critic can tell a prepared transition from a broken one, so the validator requires the
preparation to be written down.

### Lead-in

A lead-in **ends on bar b** when one of these holds:

- (a) a ramp (macro, `fade` or `tone`) ends exactly on b (`start + bars = b`), lasts at least 2 bars, and moves by at least 0.2 (`|to - from| >= 0.2`, compared exactly as decimals);
- (b) a morph ends exactly on b (`4 * start + beats = 4 * b`) and lasts at least 8 beats;
- (c) a staged entry: voices enter or exit on at least 2 different bars in `b-8 .. b`, and the first of those bars is at most `b-2`.

A ramp or morph serves only the bar it ends on; a ramp that starts on another boundary
does not prepare that one.

### R1: every boundary needs a lead-in (code `R1`, reported on the section line)

Passes (ramp of exactly 0.2 over exactly 2 bars ending on 16):

```
section intro 0 16
section main 16 16
at 0  cue a
at 14 m1 0.3->0.5 over 2 bars lin
```

Fails: the same ramp moving 0.19 (`0.3->0.49`), or lasting 1 bar (`at 15 ... over 1 bars`),
or a morph of 4 beats ending on 16 (`at 15 morph pad dark over 4 beats`), or a staged entry
that starts too late:

```
at 0  cue a        # kick bass
at 15 cue b        # hat enters at b-1: too late, must be by b-2 = 14
at 16 cue c        # pad enters
```

With `at 14 cue b` instead the staged entry passes.

### R2: hard cuts

A boundary without a lead-in passes only with a `hard_cut` on exactly that bar.

- `R2a`: the reason is missing or blank. Fails: `at 16 hard_cut ""`. Passes: `at 16 hard_cut "silence slam"`.
- `R2b`: at most 2 hard cuts per track; the third and later are errors. Fails: hard cuts at 16, 32 and 48. Passes: two of them.
- `R2c`: a hard cut must sit on a boundary. Fails: `at 24 hard_cut "slam"` inside a section 16-32. Passes: `at 16 hard_cut "slam"` with a section starting on 16.

### R3: simultaneous changes (code `R3`, reported on the cue line)

On any bar, boundary or not, where 2 or more voices enter or exit together, a lead-in must
end on that bar, or there must be a hard cut on it (hard cuts are only allowed on
boundaries, so mid-section a lead-in is required).

Fails (hat and pad enter together mid-section):

```
section only 0 32
at 0  cue a        # kick bass
at 20 cue c        # kick bass hat pad
```

Passes: add `at 18 m1 0.0->1.0 over 2 bars lin`, or `at 20 cue b` (one voice).

### R4: section length (reported on the section line)

- `R4a`: a multiple of 4 bars. Fails: `section main 16 10`. Passes: `section main 16 8`.
- `R4b`: at least 8 bars. Fails: `section tag 16 4`.
- `R4c`: at most 64 bars. Fails: `section endless 0 72`. Passes: `section long 0 64`.
- `R4d`: a section over 32 bars needs a cue event or a ramp start in every 16-bar
  window `[s, s+16)`, `[s+16, s+32)`, ...; the last window is clipped to the section end,
  so a 40-bar section's third window is its last 8 bars. Morphs do not count. Fails:
  `section long 0 48` with events only on 0 and 36 (nothing in bars 16-31). Passes: add
  `at 16 cue b`.

### Structural errors

| code | meaning |
|---|---|
| `E00` | empty score (only blanks and comments) |
| `S01` | syntax: unknown statement or event, wrong number of words, a bad number or name, an unquoted reason |
| `S02` | a header field is missing (reported on line 1) |
| `S03` | something declared twice: a header field, a cue, a section, a voice in a roster or cue |
| `S04` | meter is not 4/4 |
| `S05` | a value out of range: tempo, roster size, more than 32 cues, macro number, ramp values outside 0-1, lengths below 1 |
| `S06` | sections do not tile the track (gap, overlap, wrong end) |
| `S07` | no cue event at bar 0 (reported on the first event line) |
| `S08` | an event outside the track |
| `S09` | a ramp or morph runs past the last bar |
| `S10` | two ramps on the same macro, or two `fade`s or two `tone`s on the same voice, overlap (reported on the later one) |
| `S11` | an unknown name: a cue event naming no declared cue, a cue, morph, `fade` or `tone` naming a voice not in the roster |
| `S12` | a morph lasts more than 16 beats (kabl's `MAX_MORPH_BEATS`), on field `over` |
| `B01` | compile only: the morph voice has no entry in the binding |
| `B02` | compile only: the voice's binding has no such snapshot |
| `B03` | compile only: the binding has no lane for a `fade` or `tone` (the patch was compiled against another score), or no macro module for an `mK` ramp |

## Output

### score.json (`kabl-score/1`)

```json
{"schema": "kabl-score/1", "tempo_bpm": 132.0, "meter": [4, 4], "total_bars": 96, "seed": 7,
 "sections": [{"name": "intro", "start_bar": 0, "bars": 16}],
 "events": [
   {"bar": 0,  "type": "cue",   "cue": 1},
   {"bar": 12, "type": "macro", "macro": 1, "from": 0.2, "to": 0.8, "bars": 4, "curve": "exp"},
   {"bar": 4,  "type": "macro", "macro": 1, "module": "41", "from": 0.0, "to": 1.0, "bars": 4, "curve": "lin"},
   {"bar": 24, "type": "morph", "composite": "<instance id>", "snapshot": "<snapshot id>", "beats": 8}]}
```

A `fade` or `tone` compiles to a macro ramp on the voice's own macro module (`module`;
output 1 drives the level, 2 the tone). When a score has any, the patch has more than one
macro module, so its `mK` ramps name the patch's main one too.

Sections are sorted by start bar, events by bar and then file order. Keys are sorted, the
indent is 2 spaces and floats are written the shortest way that reads back exactly, so the
same score always gives byte-identical files.

### score.meta.json (`kabl-score-meta/1`)

For the patch compiler and the critics: `roster`, `cues` (`index`, `name`, `voices`),
`activity` (one list of sounding voices per bar, in roster order), `sections` (with their
DSL `line`), `hard_cuts` (`bar`, `reason`, `line`), `tempo_bpm`, which the patch
compiler checks its own tempo against, and `first_cue`, the index of the cue launched at
bar 0 (the last one in the file if several are), which sets the patch's startup banks.
A score with `fade` or `tone` ramps adds `automation`: one `{"voice", "lane", "rest",
"line"}` per voice and lane it ramps, where `rest` is the first ramp's `from`. The patch
compiler builds the voice's macro module from it. `meta` and `compile` write the same file.

### binding.json

Maps the DSL's morph names to patch ids. It comes from the patch compiler. A patch built
for a score with `fade` or `tone` ramps adds `automation` (each voice's macro module and
which output drives each lane) and `macro` (the patch's main macro module, or `null`).

```json
{"morph": {"pad": {"composite": "pad-1", "snapshots": {"bright": "pad-1/bright"}}},
 "automation": {"bass": {"module": "41", "fade": 1, "tone": 2}}, "macro": "38"}
```

Example: bass fades in under the kick while its filter opens, then a second kick voice
crossfades with the first.

```
roster kick kick2 bass
cue all: kick kick2 bass
at 0  cue all
at 4  fade bass 0->1 over 4 bars lin
at 4  tone bass 0.3->0.8 over 8 bars smooth
at 8  fade kick 1->0 over 4 bars lin
at 8  fade kick2 0->1 over 4 bars lin
```

## Example tracks

Both are checked in under `composer/cuescore/tests/data/valid/`, and a test checks that the
blocks below match those files and validate.

### Techno, 132 bpm

```cue
# example: techno_132.cue
# Techno, 132 bpm, 128 bars: intro, build, drop, break, second drop, outro.
tempo 132
meter 4/4
bars 128
seed 11
roster kick bass hat clap pad lead

cue intro:  kick hat
cue groove: kick bass hat
cue full:   kick bass hat clap
cue break:  pad
cue break2: pad lead
cue peak:   kick bass hat clap lead
cue outro:  kick hat

section intro  0   16
section build  16  16
section drop   32  32
section break  64  16
section drop2  80  32
section outro  112 16

at 0   cue intro
at 8   m1 0.1->0.5 over 8 bars exp      # filter opens into the build
at 16  cue groove                       # bass enters
at 24  m2 0.0->0.6 over 8 bars smooth   # riser into the drop
at 32  cue full                         # clap enters
at 48  m1 0.5->0.7 over 8 bars lin
at 56  m3 0.0->1.0 over 8 bars exp      # low-cut sweep: everything but the pad drops out at 64
at 64  cue break
at 64  morph pad wide over 16 beats
at 72  m1 0.7->0.2 over 4 bars log
at 76  cue break2                       # lead enters
at 76  m2 0.6->1.0 over 4 bars exp      # short riser back into the drop
at 80  cue peak
at 96  morph lead open over 16 beats
at 104 m1 0.2->0.0 over 8 bars lin      # filter closes into the outro
at 112 cue outro
```

### Ambient pulse, 80 bpm

```cue
# example: ambient_80.cue
# Ambient pulse, 80 bpm, 104 bars: one long swell, a staged thinning, a hard cut to the fade.
tempo 80
meter 4/4
bars 104
seed 3
roster drone pulse pad bell sub

cue A:  drone
cue B:  drone pulse
cue C:  drone pulse pad
cue C2: drone pulse pad bell
cue D:  drone pulse pad bell sub
cue E:  drone pad
cue F:  drone

section dawn   0  16
section swell  16 48
section hush   64 24
section fade   88 16

at 0  cue A
at 12 morph drone warm over 16 beats    # drone warms up over the last 4 bars of dawn
at 16 cue B                             # pulse enters
at 24 cue C                             # pad enters
at 32 m1 0.2->0.6 over 16 bars smooth   # swell is 48 bars, so every 16-bar window needs a cue or ramp
at 48 m2 0.0->0.3 over 8 bars lin
at 58 cue C2                            # bell enters
at 61 cue D                             # sub enters
at 64 cue E                             # pulse, bell and sub leave together: staged by 58 and 61
at 66 m1 0.6->0.3 over 12 bars log
at 88 cue F
at 88 hard_cut "the room empties at once"
```
