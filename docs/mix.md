# Mix and master (composer/mix)

kabl renders each voice of a patch as its own stem. `composer/mix` turns those stems and a
mix spec into one mastered stereo WAV by writing a REAPER project and rendering it headless.
`composer.run` does this for every attempt with the default spec, and the critic loop
(docs/composer.md) with the composer's own spec merged over it (`run.mix_spec`: objects
merged key by key, anything else, lists included, replaced). The hard gate and the critic
then judge the mastered mix. The gate reads the raw stems for `silent_stem`; the critic
measures its per-voice features on each voice's post-FX track output (below), so it hears
what the spec's EQ, compression, ducking, fader and pan did. Both sets of WAVs are deleted
after the critic.

## Rendering

```sh
V=/secondary/deaf-composition-data/composer-venv/bin/python
$V -m composer.mix --default-spec <build>/patch.meta.json > spec.json   # the default spec
$V -m composer.mix <stems dir> --spec spec.json --out mix.wav           # prints the report
$V -m composer.mix <stems dir> --spec spec.json --out mix.wav --voices <dir>  # and the post-FX voices
```

- `<stems dir>` holds one `<voice>.wav` per voice, 48 kHz stereo (kabl-render's stems are
  32-bit float). Every WAV in it is mixed, a silent one included.
- The output is a 48 kHz stereo 32-bit float WAV with only `fmt ` and `data` chunks, no
  dither, exactly as long as the longest stem. The REAPER project that made it is written
  next to it as `<out>.rpp`.
- With `--voices <dir>` (`render(..., voices=dir)`), the first pass also writes each voice's
  track output as `<dir>/<voice>.wav`, same format: the stem after `dc_eq`, `dc_dyn` (so
  ducked by the key), its fader and pan, before the master and without bus returns; a bus
  gets no file. The pass renders "master mix + stems (selected tracks)" (`RENDER_STEMS 1`,
  `RENDER_PATTERN "$track"`, the voice tracks `SEL 1`). Its master output is the same
  samples as without stems, so the mastered mix has the same bytes with or without
  `--voices`. A voice whose output is silent gives a silent file, not an error. Writing the
  voices costs little: on a 5-voice, 189 s track the pass took 8.6 s against 7.1 s without.
- REAPER runs as `xvfb-run -a reaper -cfgfile <slot>/reaper.ini -renderproject <rpp>`,
  never on a real display and without the MCP bridge. REAPER rewrites its config and caches
  in its resource folder, so each render takes a slot folder of its own,
  `/secondary/deaf-composition-data/reaper-mix/slot-<n>/` (n from 0 to 7; a render waits
  when all 8 are busy), locked with `flock` for the whole render. REAPER fills a new slot
  with its config on first use (about 100 MB), and the two JSFX are copied in from
  `composer/mix/jsfx/`. Renders can therefore run at the same time. `TMPDIR` points under
  `/secondary`. Xvfb still takes its display lock in `/tmp/.X*-lock`
  for the length of a render and removes it after.
- A REAPER exit status other than 0, no output file, or a run over 5 minutes raises
  `MixFailed` with the end of REAPER's output; `composer.run` records it as the hard-gate
  failure `render_failure` with the detail `mix: ...`.
- The same stems and spec give the same bytes: every gain is computed from measurements of
  earlier renders of the same project, and nothing time-dependent is kept in the file. Every
  track is written with `PERF 3` (no media buffering, no anticipative FX): with those on,
  renders of the same project differed by up to 0.1 in sample value from run to run (on a
  4-minute mix, in 2 of 2 renders, from a few seconds in); with them off, 9 renders of it
  were identical.

## Signal flow

Each voice is a track: its stem, then `dc_eq` (high-pass, low-pass, up to 4 EQ bands), then
`dc_dyn` (compressor, then the duck), then its fader and pan. The key voice (normally the
kick) is sent before its own FX and fader to channels 3/4 of every track that ducks; `dc_dyn`
lowers the track by the duck amount while the key is above the key threshold. A voice can
also send, after its fader, to buses, which have the same strip and go to the master.

The master chain is: input trim, `dc_eq` (high-pass, low-pass, EQ), `dc_dyn` (bus
compressor), drive, ReaLimit (threshold and ceiling 0 dB), output trim. The stage renders
in passes:

1. the voices alone, to measure the raw loudness (and, when asked, to write the post-FX voices);
2. with the trim that sets the raw mix to `input_lufs` and the master EQ and compressor, to
   measure the loudness and true peak going into the limiter;
3. up to 4 limited passes, each correcting the drive by the loudness error and the output
   trim by any true-peak overshoot, until the mix is within 0.2 LU of `target_lufs` with its
   true peak at or under `ceiling_dbtp`. The mix is the last pass rendered, and the gains
   reported and written to `<out>.rpp` are that pass's gains. When the 4th pass still
   overshoots the ceiling, the overshoot is reported as `true_peak_overshoot_db`.

The drive is capped so the limiter's gain reduction (estimated as the pre-limiter true peak
plus the drive) never exceeds `max_gr_db`. When the cap stops the drive short of the target,
the mix stays quieter: the report says `limited_by_max_gr: true` and gives the
`shortfall_lu`.

## Spec

JSON. Every field is optional; unknown keys, values out of range and booleans where a
number is wanted are errors. A voice the spec leaves out gets a neutral strip (0 dB,
centre, no filters, no dynamics); a voice in the spec without a stem is an error.

```json
{
  "key": "kick",
  "key_threshold_db": -18,
  "voices": {
    "bass": {"level_db": -2, "pan": 0, "hp_hz": 30, "lp_hz": 0,
             "eq": [{"type": "peak", "freq_hz": 250, "gain_db": -2, "q": 1}],
             "comp": {"threshold_db": -20, "ratio": 3, "attack_ms": 10, "release_ms": 100,
                      "knee_db": 6, "makeup_db": 0},
             "duck": {"amount_db": 6, "attack_ms": 3, "release_ms": 120},
             "sends": {"verb": -12}, "main": true}
  },
  "buses": {"verb": {"level_db": 0, "hp_hz": 200}},
  "master": {"hp_hz": 25, "lp_hz": 0, "eq": [],
             "comp": {"threshold_db": -14, "ratio": 2, "attack_ms": 30, "release_ms": 150, "knee_db": 6},
             "input_lufs": -20, "target_lufs": -14, "ceiling_dbtp": -1, "max_gr_db": 6}
}
```

Top level:

| field | range | default | meaning |
|---|---|---|---|
| `key` | voice name or `null` | `"kick"` | the voice that drives every duck; a key with no stem, or `null`, turns ducking off without an error |
| `key_threshold_db` | -60..0 | -18 | the duck engages while the key is above its own peak plus this |

Strip (voices and buses):

| field | range | default | meaning |
|---|---|---|---|
| `level_db` | -60..12 | 0 | fader |
| `pan` | -1..1 | 0 | -1 left, 1 right |
| `hp_hz` | 0..20000 | 0 (off) | 24 dB/oct Butterworth high-pass |
| `lp_hz` | 0..20000 | 0 (off) | 12 dB/oct low-pass |
| `eq` | up to 4 bands | `[]` | `type` `peak`, `low_shelf` or `high_shelf`; `freq_hz` 20..20000 and `gain_db` -24..24 required; `q` 0.1..10, default 1 |
| `comp` | object or `null` | `null` | `threshold_db` -60..0 (-18), `ratio` 1..20 (2), `attack_ms` 0.1..500 (10), `release_ms` 1..5000 (100), `knee_db` 0..24 (6), `makeup_db` -24..24 (0) |
| `duck` | object or `null` | `null` | `amount_db` 0..24 (6), `attack_ms` 0.1..500 (5), `release_ms` 1..5000 (150) |

Voices only:

| field | range | default | meaning |
|---|---|---|---|
| `sends` | `{bus: level_db}` | `{}` | post-fader sends, -60..12 dB, to buses named in `buses` |
| `main` | bool | `true` | whether the voice goes to the master; `false` with a send makes it bus-only, and the key can still key with `false` |

Buses are named like voices (lowercase, not a voice name) and always go to the master.

Master: `hp_hz`, `lp_hz`, `eq` and `comp` as in a strip, and

| field | range | default | meaning |
|---|---|---|---|
| `input_lufs` | -40..-6 | -20 | the level the raw mix is trimmed to before the master EQ and compressor, so their thresholds mean the same for every track |
| `target_lufs` | -30..-6 | -14 | integrated loudness of the output (BS.1770-4, `composer/export.py`) |
| `ceiling_dbtp` | -6..0 | -1 | true-peak ceiling (`composer/gate.py`) |
| `max_gr_db` | 0..24 | 6 | the most the limiter may reduce the gain |

## The default spec

`default_spec` (`--default-spec`) reads each voice's kabl package from `patch.meta.json`:

| voice | strip |
|---|---|
| `kick` (else the first voice with "kick" in its name) | the key; high-pass 30 Hz, -2 dB at 250 Hz |
| other `drum-kit` voices | high-pass 120 Hz |
| bass: `sequenced-part-sub`, or "bass" or "sub" in the name | high-pass 30 Hz, -2 dB at 250 Hz, duck 6 dB (attack 3 ms, release 120 ms) |
| every other voice | high-pass 150 Hz, -2 dB at 400 Hz (Q 0.8), duck 4 dB (attack 5 ms, release 160 ms) |

Master: high-pass 25 Hz, compressor -14 dB threshold at 2:1 (attack 30 ms, release 150 ms,
6 dB knee), input -20 LUFS, target -14 LUFS, ceiling -1 dBTP, at most 6 dB of limiting.
With no kick there is no key and nothing ducks.

## Report

`render` returns, and the CLI prints, `lufs` and `true_peak_dbtp` of the output, the
`target_lufs` and `ceiling_dbtp`, `raw_lufs`, the `trim_db`, `drive_db` and `out_db` gains,
`limiter_gr_db` (estimate) and `max_gr_db`, `limited_by_max_gr`, `shortfall_lu`, `true_peak_overshoot_db` (how far the
true peak is over the ceiling, 0 when at or under it), the number
of REAPER `passes` and the `key` used. `composer.run` stores it as `master` in the run record
and the spec it used as `mix.spec.json` in the work directory.
