# Patch DSL

A `.patch` file describes one track's kabl patch in musical terms: voices built from kabl's
factory composites, their step patterns, snapshots for the cue score to morph between, macros
and the mix bus. The compiler turns it into a kabl patch directory, one stem patch per voice,
and the `binding.json` that `composer.cuescore` needs.

```
python3 -m composer.patch compile <track.patch> --score-meta <score.meta.json> --kabl <kabl dir> --out <dir> [--force]
```

- `--score-meta` is the cue score's `score.meta.json`, from `composer.cuescore meta` (which
  needs no binding) or `compile`. The patch's tempo must equal the score's `tempo_bpm`, its
  voices must equal the score's roster, and its `bank` statements name the score's cues.
  A meta that is not JSON or lacks `roster`, `cues` or `first_cue` is refused with exit 2.
  Every voice starts on the bank the meta's `first_cue` (the cue launched at bar 0) gives it,
  or the rest bank D if that cue leaves it out, so the patch's state at sample 0 matches the
  first cue.
- `--kabl` is a kabl checkout at the commit pinned in `composer/patch/data/modules.json`; the
  compiler reads `composites/<name>/v1.json` from it and refuses another commit.
- `--out` receives `patch/`, `stems/<voice>/` (the full patch with every other voice's mixer
  level at 0), `binding.json` and `patch.meta.json` (the ids of every voice's modules,
  sequencer, mixer slot and macro cable). Output is byte-identical for the same inputs.
  `--out` must not exist or be empty (exit 2 otherwise); with `--force` an existing `--out`
  is deleted once the patch compiles without errors, so stems of removed voices do not linger.

A track is built in this order:

1. `python3 -m composer.cuescore meta track.cue --out track.score.meta.json`
2. `python3 -m composer.patch compile track.patch --score-meta track.score.meta.json --kabl <kabl dir> --out <dir>`
3. `python3 -m composer.cuescore compile track.cue --binding <dir>/binding.json --out track.score.json`

Errors read `<file>: line N, field 'x': reason`. The compiler reports every error it finds,
sorted by line, writes nothing and exits 1. A value outside its parameter's range is an
error; nothing is clamped.

Examples: `composer/patch/examples/techno_132.patch` and `ambient_80.patch`, which compile
against the scores of `composer/cuescore`'s `techno_132.cue` and `ambient_80.cue`.

## Syntax

`#` starts a comment. Top-level statements start in column 0; an indented line belongs to the
`voice` above it. Names are lowercase: `[a-z][a-z0-9_-]*`.

| Statement | Meaning |
|---|---|
| `track <name>` | Track name. Required, once. |
| `tempo <bpm>` | Must equal the cue score's `tempo_bpm`. |
| `motif <name> <steps...>` | A melodic pattern voices can reuse. At most one. |
| `voice <name> <composite> [level <dB>] [row <row>]` | A voice: one of `analog-voice`, `drum-kit`, `sequenced-part`, `sequenced-part-sub`, or `raw`. 1 to 8 voices. `level` is its mixer level, -60dB..0dB (default 0dB). A `drum-kit` voice needs `row` (`kick snare clap chat ohat tom`) and plays only that row. Rows `perc1` and `perc2` are an error: the pinned kit has no drum voice on them and they render silence (QUESTIONS.md). |
| `macro m<1-8> <target> <lo>..<hi> [<target> <lo>..<hi>]...` | A macro knob driving 1 to 16 params. A target is `<voice>.<control>`, `<voice>.<n>.<param>` for a raw voice, or `<bus>.<control>`. The param rests at `lo`; the knob's full turn reaches `hi`, following the param's taper. `hi` below `lo` sweeps down. |
| `bank <cue> <voice> <A\|B\|C>` | The pattern bank `voice` plays in `cue` (name or index). A voice plays bank A in every cue that lists it unless told otherwise, and the all-rest bank D in every cue that does not. |
| `bus <glue\|space\|sum> <control> <value>` | Sets a mix bus control. |

Voice lines (indented):

| Line | Meaning |
|---|---|
| `A <steps...>` / `B ...` / `C ...` | Step pattern for bank A, B or C. Bank A is required. D is reserved for rests. |
| `A motif <name> [<shift>]` | The motif, transposed by `shift` semitones. |
| `set <control> <value>` | Sets a composite control (catalogue below). Raw voices: `set <n>.<param> <value>`. |
| `rate <1/16\|1/8\|1/4\|1/2>` | Step length (default 1/16). |
| `gate <1%..100%>` | Gate length of melodic voices. |
| `snapshot <name> <control> <value> [<control> <value>]...` | A named snapshot of the composite for the score to morph to. Controls not named keep their `set` values. Up to 16 per voice. Not for raw voices. |
| `module <n> <kind>` | Raw voice: a kabl module, numbered within the voice. |
| `cable <n.port> <n.port>` | Raw voice: a cable from an output to an input. |
| `in <pitch\|gate> <n.port>` | Raw voice: where the voice's sequencer pitch and gate go. |
| `out <n.port>` | Raw voice: the voice's audio out to the mixer. |

A raw voice must be silent on the rest bank D, as every composite voice is. Its `out` is a
`vca`'s `out`; the compiler holds that vca's `gain` at 0, so a `set` or macro on it is an
error. The vca opens only through its `cv`, fed only by `env.*` outputs whose `gate` comes
from the voice's `in gate` and nothing else. Release and reverb tails after a voice leaves
are expected. The tests check the same property of each composite above from its
`v1.json`, so a kabl package that would sound on bank D fails them.

A control or param is set in one place only: a second `set`, a macro on a param a `set` or a
snapshot already sets, or a pattern that writes a sequencer param a `set` wrote, is an error
naming the first line. So is a cue score `tone` ramp on a voice whose tone control a `set`,
snapshot or macro already drives: the error names the patch line and the score line.

### Steps

A pattern has 8 or 16 steps.

| Step | Melodic voice | Drum voice |
|---|---|---|
| `.` | rest | rest |
| `<n>` | note `n` semitones from the voice's root, -24..24 | error |
| `x` | error | hit |
| `<step>?<p>` | plays with `p`% probability, 1..100 | hit with `p` one of 100, 75, 50, 25 |

A motif shift that moves a note outside -24..24 is an error.

### Mix

Voices feed one `mixer` (up to 4 voices; more go through sub-mixers into a top mixer), then
the `glue-bus`, `space` and `stereo-sum` composites in series, then `out`. The clock drives
every sequencer (through a `clock.div` per rate), the `space` delay's sync, and the `cues`
module, whose cues follow the score: one cue per score cue, labelled with its name.

The glue bus's `tone` is a 4-pole lowpass on the whole mix. Its factory value, 1600 Hz,
dulls everything above it, so the compiler opens it to 20kHz unless a `bus glue tone`
line or a macro sets it. Every stem passes through the same glue bus, so stems get the
same default. Example: `bus glue tone 8kHz` darkens the mix on purpose.

The `space` bus (echo then room) sits in series after the mixer, so every voice goes through
it, drums included. The compiler leaves it dry: `echo` and `room` are 0% unless a `bus space`
line or a macro sets them (a macro's `lo` is its rest value). The echo follows the clock:
`sync` is 3 unless the patch sets `sync` or `time`. The pinned kabl delay's `sync` values are
0 free (plays `time`), 1 a 1/16, 2 a 1/8, 3 a dotted 1/8, 4 a 1/4. A `bus space time` line
without a `sync` line leaves sync at 0, so the echo plays that time. The delay needs three
16th-note clock pulses after the start to lock; until then it plays `time` (factory 310ms).
Feedback, tone, decay, damp, width and predelay keep kabl's factory values. Examples:
`bus space echo 20%` gives a dotted-1/8 echo; `bus space echo 20%` with `bus space time
375ms` a free 375ms echo; `macro m3 space.echo 0%..35%` rests dry and the score ramps
`m3` to throw an echo, e.g. `at 31 m3 0->1 over 1 bars lin`.

Level fades and tone moves are written in the cue score (`fade` and `tone`), not here, and
spend none of `m1`..`m8`. For each voice the score ramps, the compiler adds a `macro`
module after every other module: its `m1` drives the voice's mixer level, which then rests
at 0 and reaches the voice's `level` at a full turn, and its `m2` drives the voice's tone
control (`cutoff`, `tone` or `bus-tone`) from a floor at 0 to the top at 1. The floor is
the bottom of the range, except a `drum-kit`'s `bus-tone`, which stops at 4kHz: it is a
lowpass over the clap, hats and snare, and at 20Hz a closed hat rendered at -96.7 dBFS peak
(-28.7 at 20kHz); at 4kHz it renders at -40.3 dBFS. Each knob
rests at the score's first `from` for it. A stem silences the other voices' fade routes as
well as their mixer levels. Two `drum-kit` voices may both play `row kick`, so a score can
crossfade them:

```
voice kick drum-kit level -6dB row kick
  A x . . . x . . . x . . . x . . .
voice kick2 drum-kit level -6dB row kick
  set kick-tune 90Hz
  A x . . . x . . . x . . . x . . .
```

with `at 8 fade kick 1->0 over 4 bars lin` and `at 8 fade kick2 0->1 over 4 bars lin` in
the score.

## Units

Values are written in musical units and converted to the raw value of the param they reach.

| kabl unit | Accepted |
|---|---|
| Hz | `440Hz`, `2.5kHz`, or a note name `A4`, `C#3`, `Bb1` (A4 = 440 Hz) |
| ms | `40ms`, `1.2s` |
| s | `3s`, `800ms` |
| dB | `-6dB`, `+3dB` |
| st, ct | `7st`, `25ct` |
| % | `35%` |
| unitless in -1..1 or 0..1 | `0.35` or `35%` |
| stepped | a whole number, or a name where kabl has one: waveform `sine triangle saw square` |
| bpm, steps, `:1`, x | a plain number |

A value with the wrong unit, a fraction for a stepped param, or a value outside the param's
range is an error. A mixer `level` in dB becomes the linear gain `10^(dB/20)`. Controls that
kabl maps through a display scale, marked "(scaled)" in the catalogue below, take their display
units, and each target moves along its own scale as kabl's knob would. A macro's depth is
`norm(hi) - norm(lo)` in the param's taper (linear, exponential or cubic), so `200Hz..2kHz` on
an exponential 20Hz..20kHz param is a third of the knob.

## Composite catalogue

Controls by `set`/`snapshot`/`macro` name and range, generated from kabl's `v1.json` packages
at the pinned commit by `python3 -m composer.patch.catalogue <kabl dir>`. "(+1 more)" marks a
control that moves more than one target; "(scaled)" one that kabl maps through a display scale.

**analog-voice** (9 modules): `wave-1` sine / triangle / saw / square, `octave-1` 20Hz..20kHz, `unison` 1..16, `detune` 0ct..100ct, `wave-2` sine / triangle / saw / square, `octave-2` 20Hz..20kHz, `mix-2` 0..1, `drive` 0dB..36dB, `cutoff` 20Hz..20kHz, `resonance` 0..1, `filter-attack` 0.1ms..10000ms, `filter-decay` 0.1ms..10000ms, `filter-sustain` 0..1, `filter-release` 0.1ms..10000ms, `amp-attack` 0.1ms..10000ms, `amp-decay` 0.1ms..10000ms, `amp-sustain` 0..1, `amp-release` 0.1ms..10000ms, `level` -60dB..24dB, `env-depth` -1..1

**drum-kit** (10 modules): `kick-tune` 30Hz..120Hz, `kick-decay` 60ms..2000ms, `kick-drive` 0dB..30dB, `snare-decay` 60ms..1200ms, `snare-level` -24dB..6dB, `clap-level` -24dB..6dB, `hat-level` -24dB..6dB, `tom-tune` 60Hz..500Hz, `tom-level` -24dB..6dB, `bus-tone` 20Hz..20kHz

**sequenced-part** (6 modules): `steps` 1..32, `gate` 1%..100%, `transpose` -24st..24st, `wave` sine / triangle / saw / square, `unison` 1..16, `detune` 0ct..100ct, `attack` 0.1ms..10000ms, `decay` 0.1ms..10000ms, `sustain` 0..1, `release` 0.1ms..10000ms, `level` -60dB..24dB, `tone` 20Hz..20kHz

**sequenced-part-sub** (8 modules): `steps` 1..32, `gate` 1%..100%, `transpose` -24st..24st, `wave` sine / triangle / saw / square, `unison` 1..16, `detune` 0ct..100ct, `attack` 0.1ms..10000ms, `decay` 0.1ms..10000ms, `sustain` 0..1, `release` 0.1ms..10000ms, `level` -60dB..24dB, `tone` 20Hz..20kHz

**glue-bus (bus `glue`)** (6 modules): `drive` 0dB..36dB, `tone` 20Hz..20kHz, `resonance` 0..1, `trim` -60dB..24dB, `threshold` -60dB..0dB, `ratio` 1..20, `attack` 0.1ms..200ms, `release` 5ms..2000ms, `duck` -60dB..0dB

**space (bus `space`)** (3 modules): `echo` 0%..100%, `time` 20ms..4000ms, `sync` 0..4, `feedback` 0%..95%, `tone` 500Hz..16kHz, `room` 0%..100%, `decay` 0.3s..30s, `damp` 500Hz..16kHz, `width` 0%..100%, `predelay` 0ms..250ms

**stereo-sum (bus `sum`)** (4 modules): `return-level` 0..1 (scaled) (+1 more), `dry-level` 0..1 (scaled) (+1 more)

The compiler writes the sequencer's step count and step params from the patterns, so
`set steps` on a sequenced part is an error. Its `gate` control and the voice's `gate` line
write the same param: use one. kabl's seq reads gate length and gate mode per bank, so the
compiler copies bank A's (from `gate`, `set gate` or the composite) to banks B, C and D. A
macro or snapshot moves bank A's gate only, so one on `gate` is an error when the voice also
plays bank B or C.

## Updating the kabl pin

`composer/patch/data/modules.json` holds every module kind's ports and param ranges at the
pinned kabl commit. To move the pin, copy `composer/patch/tools/dump_module_info.rs` into a
throwaway kabl worktree at the new commit as `crates/engine/examples/dump_module_info.rs`, run
it, and import its output:

```
cargo run -p kabl-engine --example dump_module_info > modules.jsonl
python3 -m composer.patch.tools.import_module_info modules.jsonl <kabl commit>
```

Then refresh the test copies under `composer/patch/tests/data/kabl/composites/` and the
catalogue above.
