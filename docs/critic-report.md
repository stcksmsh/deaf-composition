# The critic report

`composer/report.py` turns one render into the text the composer revises from. It holds
three parts, in this order:

1. **Gate**: PASS or FAIL, with every failure `composer/gate.py` found (file paths shown as
   `<file>`).
2. **Phase 0 events**: every freeze, dropout and jump that `critic/score_track.py` found, by
   bar, with the notes and the freeze sentence.
3. **Features**: what `critic/features.py` measured on the score's bar grid. The rest of this
   page describes them.

Nothing in the report judges. Each number tells the composer what the render does. Whether
that is what the composer intended is the composer's call.

The JSON form (`report.json`) holds the same data as the text. The features sit under
`features` and follow schema `critic-features/1`. The report has no number cap: a 4-minute
track with stems gives about 900 numbers in about 7k characters.

## Grid and conventions

- The bar length is `4 * 60 / tempo_bpm` seconds, and bar 0 starts at sample 0. Only 4/4 is
  handled. Sections come from the score's `sections`. A score without sections is measured
  as one section named `track`.
- A value that cannot be measured is shown as `-` in the text and `null` in the JSON, and a
  note says why. Typical reasons are silence, audio shorter than a window, and a missing
  stem.
- All numbers are rounded: levels to 0.1 dB, width to 0.01, centroid to 1 Hz, and band
  shares to 1 %.
- The output is deterministic: the same files give a byte-identical report.

## Mix features

These are measured on the mix. Each appears once for the whole track (the `Mix over` line),
once per section (the `Sections` table) and once per 4-bar block (the `Every 4 bars` table).

| Column | Unit | How it is computed | What it tells a composer |
|---|---|---|---|
| `LUFS` | LUFS | BS.1770-4 integrated loudness. K-weighting uses libebur128's filter design for any sample rate. Powers are summed over channels in 400 ms blocks every 100 ms, then gated at -70 LUFS absolute and -10 LU relative. | How loud the part is, as a listener hears it. A streaming master sits near -14. A section far under its neighbours reads as a dip, and a drop at the same LUFS as its build has no lift. |
| `stmax` | LUFS | The loudest short-term loudness: the same K-weighted power over 3 s windows every 100 ms. Sections only, and absent for a section under 3 s. | The loudest moment, which is what a listener remembers as "the loud bit". It is the payoff check: a drop's stmax should exceed the build's. |
| `TP` | dBTP | True peak: the sample peak after 4x oversampling (polyphase). Sections and track only. | Headroom. Above about -1 dBTP, a lossy encode can clip. Far below (for example -13) means the mix leaves level unused. |
| `peak` | dBFS | The largest absolute sample value. | The same as TP without oversampling. The gap from TP shows inter-sample overs. |
| `crest` | dB | The peak over the RMS of the same audio. | Dynamics. A high crest (15 dB or more) is punchy or sparse, and a low one (under 8 dB) is dense or limited. |
| `sub` `low` `lowmid` `mid` `high` `air` | dB | Band power from a Hann STFT (4096 points, 50 % hop) of the mid (L+R)/2 signal, scaled so the bins of a frame sum to its mean square. Power is summed over 20-60, 60-250, 250-500, 500-2000, 2000-6000 and 6000-20000 Hz and averaged over the frames wholly inside the bars. Levels are floored at -90. | Where the energy sits. An empty air or high band sounds dull or closed. A sub that equals the low band is a heavy bottom. A band change between sections is an audible change in colour. |
| `centroid` | Hz | The power-weighted mean frequency of the same frames. | Brightness in one number. It rises when hats or bright leads come in and falls in a filtered breakdown. |
| `width` | 0 to 1 | Side energy over mid plus side, where mid = (L+R)/2 and side = (L-R)/2. 0 is mono, 0.5 is two unrelated channels, and 1 is out of phase. | Stereo spread. A track near 0 throughout is mono. A width change between sections is an audible change in space. |
| `onsets` | per bar | Onsets per bar. The detector uses log spectral flux (1024-point frames, 256 hop), peak-picked over a local mean, with onsets at least 32 ms apart. The 8 ms detector lead is compensated, so an onset on a bar line counts in that bar. | Rhythmic density. 4 is four on the floor alone, and 8 to 16 adds hats and percussion. The same density for minutes means the rhythm is not evolving. |

`Mix over N bars` also gives `loudness range`: the LRA in LU per EBU Tech 3342, which is
the 10th to 95th percentile of the gated short-term loudness. A track under about 3 LU is
flat in level from start to end.

### Spectral change

`Spectral change between consecutive 8-bar blocks` gives, for each 8-bar block from bar 8
onward, the mean absolute difference in dB between its spectrum and the previous block's.
The spectrum is 24 log-spaced bands from 30 Hz to 16 kHz, with levels floored at -90 dB.
Only frames wholly inside a block count. It is absent for a track under 16 bars.

What it tells a composer: about 0 to 1 dB means the two blocks are the same material. Under
about 1 dB for many blocks in a row is a loop that does not evolve. 3 dB or more is an
audible change, such as a new voice, a filter move or a section change. A large value where
the score has no section boundary is a change the form does not account for.

## Per-voice features (with stems)

These appear only when the critic is given a stems directory: `score_track.py --stems DIR`,
or `report.run_critic(..., stems=DIR)`. DIR holds one WAV per voice, named `<voice>.wav` or
`stem-<voice>.wav`. Without stems the report says `Per-voice data: absent`.

In the composer pipeline (`composer.run`, the critic loop) DIR holds each voice after its mix
chain: the track output REAPER renders after the voice's EQ, compression, ducking from the
key, fader and pan, before the master bus (docs/mix.md). So every per-voice number below,
`duck` included, measures the mixed part, not kabl's raw stem, and a change to the mix spec
shows up in it. The kick's onsets come from the processed kick. A voice whose output is
silent is listed with `-` LUFS.

### Voices per section

Each line is `voice LUFS centroidHz s1 s2 s3 s4 s5 s6`.

| Field | Unit | How it is computed | What it tells a composer |
|---|---|---|---|
| LUFS | LUFS | The voice's gated integrated loudness in the section, as for the mix. `-` means the voice stays under the -70 LUFS gate, so it does not sound in that section. | Balance: which voice leads, and by how much. A pad 10 LU under the bass is background. |
| centroid | Hz | The voice's spectral centroid in the section. | Register. A jump of an octave or more between sections (for example 300 Hz to 1200 Hz) is a register jump the listener hears. |
| band shares | % | For each of the six bands, the voice's power in the band as a share of all stems' power in it, in the section. `-` means no stem has power in that band. | Who owns each band. Two voices that each hold about 50 % of `low` compete there: that is masking. A band one voice owns at 100 % is uncontested. |

### Kick ducking

The kick is the stem whose name contains `kick`. Without one, the report says so. For each
section, the line gives the kick's onsets per bar, then for each other sounding voice:

| Field | Unit | How it is computed | What it tells a composer |
|---|---|---|---|
| `duck` | dB | The voice's low-band power (4th-order Butterworth low-pass at 250 Hz) in the 50 ms after each kick onset, against 50 ms centred midway to the next onset, summed over the section. | Whether the voice gets out of the kick's way. Around -3 dB or less is sidechain ducking. Near 0 or positive means it does not dip, and a positive value means it gets louder on the kick. |
| `vs kick` | dB | The voice's low-band power in those 50 ms after the onsets, against the kick's own. | How much the voice masks the kick's thump. Under -10 dB, the kick dominates its own moment. Near 0 or above, the voice covers it. |

### Entries and exits

For each voice, the line lists each run of bars in which it sounds, written `on-off`. A bar
is on when its RMS is above -60 dBFS, the gate's silence level. Each run also gives:

| Field | Unit | How it is computed | What it tells a composer |
|---|---|---|---|
| `rise` | bars | The time from the first beat above the start level to the first beat within 3 dB of the voice's level, in steps of one beat (0.25 bar). The start level is 40 dB under the voice's level, but never under -60 dBFS. | 0 is a hard entry, and 2 to 8 is a fade or build in. A whole track of 0s has no transitions. |
| `fall` | bars | The same at the end: from the last beat within 3 dB of the level to the last beat above the start level. | 0 to 0.25 is a hard cut or a short release, and longer is a fade out. |
| `level` in, out | dBFS | The voice's loudest bar RMS in the run's first 8 bars and in its last 8 bars. Using 8 bars keeps a release tail in the next section from counting as the level the voice leaves from. | What the rise and fall are measured against, and how loud the voice enters and leaves. |

What it tells a composer: an intro or outro where every voice enters with `rise 0` on bar 0
and stops with `fall 0` on the last bar is an abrupt start and end. A voice that runs from
bar 0 to the end with no gaps never leaves, so it never gets an entrance.

## Notes

Lines starting `Note:` after the features say what could not be measured and why. The
reasons are:

- no stems were given;
- no stem is named kick;
- the mix is silent;
- a section is shorter than the 3 s short-term window;
- the track is under 16 bars, so there is no change measure;
- the mix is shorter than the score;
- a stem has a different sample rate from the mix.
