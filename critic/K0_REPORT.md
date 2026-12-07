# K0: cut detector, phase 0 slice 3

**Held-out verdict (bars: recall >= 70%, <= 1.0 false alarm/min):**

- **With the glitch cue: PASS (71.6%, 0.88/min). This relies on an injection
  artefact.**
- **Without the glitch cue (same tuned thresholds, not retuned): FAIL (67.0%,
  0.68/min).**

`inject_faults.py` draws every splice's cut and target positions uniformly in
0.25-0.75 of a bar, so every injected splice shifts the beat phase. The glitch
cue (the beat tracker stumbling) detects exactly that shift. A join at a bar
or beat boundary in real generated music would not cause it. The splice
result (45% held out, against 27% without the cue), and with it the PASS,
therefore rests on a property of the injector, not on something the ear needs.
Without the cue the method fails the bar.

The rest of the recall comes from the freeze and dropout detectors and from
novelty measured against each file's own peaks. The pre-boundary ramp, the method's central
idea, does **not** tell real boundaries from injected cuts on this corpus (see
"What didn't work"). Splices are the weak type: 45% held-out recall with the glitch cue, 27% without it.

## Command

```sh
V=/secondary/deaf-composition-data/critic-venv
OMP_NUM_THREADS=1 $V/bin/python critic/k0_detect.py --seed 0   # ~70 s with cached beats and features
OMP_NUM_THREADS=1 $V/bin/python critic/k0_detect.py --seed 0 --no-glitch   # same tuning, glitch flags dropped
$V/bin/python critic/k0_plots.py --seed 0
$V/bin/python -m unittest discover critic/tests
```

This writes `/secondary/deaf-composition-data/critic/k0/flags.json` (the flags
for all 121 files) and `summary.json` (split, tuned thresholds, train and
held-out metrics). The first run also tracks beats on each of the 96 faulted
files with madmom (~11 min on 10 processes) and caches them in `k0/beats/`.
Frame features are cached in `k0/frames/`. `--no-glitch` tunes exactly as
the default run (same thresholds), then drops the glitch detector's flags and
writes `flags_no_glitch.json` and `summary_no_glitch.json`.

## Method

- **Beat grid.** madmom (the same tracker as slice 2) is run on **each faulted
  file itself**. The detector never sees the manifest's `bars_s`, which would
  give splices away through their irregular bars. The manifest's bars are used
  only for scoring. Clean originals reuse slice 2's cached grids.
- **Features.** Mono at 22.05 kHz, 2048/512 STFT, 64-band log-mel, 20 MFCC,
  12-bin chroma, RMS, low-band (<150 Hz) energy, centroid (brightness),
  spectral flux and onset density (flux peaks per second). All are averaged per
  beat with fractional frame weights, so an exact repeat gives near-equal beat
  means even when its period is not a whole number of hops.
- **Cuts (splice/jump).** A cosine SSM over z-scored beat vectors (MFCC 1-19,
  chroma, RMS, flux) gives Foote checkerboard novelty with Gaussian-tapered
  kernels of 8, 16 and 32 beats. The combined novelty is their mean. A peak is
  flagged if it reaches `nov` **and** `nov_rel` times the file's own 95th
  percentile of novelty, **and** the ramp before it is below `ramp`.
- **Ramp.** For each bar line, the score is the largest trend of energy,
  brightness or onset density over the W = 2..8 bars before it. A line is
  fitted to the beats of those bars. The score is the fitted change in units
  of the feature's spread across the file's bars (IQR/1.35), times the fit's
  r².
- **Glitch (splice timing).** Flags a beat interval that differs from the local
  median by at least `irr`, relative. An off-bar cut makes the tracker stumble.
  This cue is not in the brief's feature list. I added it because splices
  between similar material have almost no timbral novelty. **It keys on an
  artefact of the injector** (every injected splice is off-bar, so the beat
  phase shifts). See the verdict at the top and the no-glitch numbers.
- **Loudness/flux jump.** These are part of the SSM vector (RMS and flux). The
  dropout detector uses the 1-bar level step directly.
- **Freeze.** For each beat, the loop distance is the minimum, over lags of
  3/4/6/8 beats, of the mean |log-mel difference| in dB to the beat one lag
  later. A run with distance under `fz_dist` lasting at least `fz_bars` bars is
  a freeze. The onset flag is at the first seam (run start plus the lag). The
  offset flag is at the end of the last copy.
- **Dropout.** Either the 1-bar broadband level step falls by `drop_db`, or the
  low-band step falls by `drop_low_db`. The level must come back by as much
  within 1-8 bars. The spectrum must also keep its shape: a broadband drop must
  be even across mel bands, and a low-band drop must leave the bands above
  500 Hz alone, both within `drop_shape` dB. This is what separates an injected
  dropout from a real breakdown that takes instruments out.
- **Tuning.** All thresholds are tuned jointly by grid search on the training
  tracks only (`GRID` in `k0_detect.py`). The search maximises onset recall
  with false alarms on the training originals capped at **0.8/min**, a margin
  under the 1.0 bar. I set it when I wrote the tuning code, before the
  exploratory run that showed held-out numbers (see the process disclosure),
  and I never changed it. Ties go to fewer false
  alarms.

Tuned values (seed 0, also `PARAMS` in the code, which the tests use):
`nov 0.6, nov_rel 1.5, ramp 3.0, irr 0.2, irr_nov 0.0, fz_dist 0.5 dB, fz_bars 8,
drop_db 15, drop_low_db 60, drop_shape 5 dB`. `nov 0.6` is the lowest value on
the grid, so the binding novelty threshold is in practice the relative one.

## Split (seed 0, by source track)

`np.random.default_rng(0).permutation` over the 25 sorted track ids. The first
10 are held out, and every version of a track stays on its side.

- **Train (15):** actress-corner, actress-purple-splazsh, arca-now-you-know,
  boys-noize-lava-lava, data-duplex, data-triplex, emptyset-function, hubble,
  justice-genesis, justice-phantom, justice-stress, objekt-tinderbox,
  perc-wicker-steel, rotting-sound, ryoji-ikeda-data-matrix
- **Held out (10):** arca-held-apart, blawan-fram, boys-noize-shine-shine,
  gesaffelstein-pursuit, hate-or-glory, objekt-second-witness, rims, u-07,
  u-09-1-2, void-emptyset

Edges:
- No exclusions: every beat tracker succeeded, including on all 96 faulted
  files, and every negative has `beat_tracker_ok`.
- Single-fault versions and `arca-held-apart` (one version) are included as
  they are.
- No fault lies within 8 bars of the file start, so none had to be scored on
  novelty alone.

## Numbers

A hit is any flag within ±1 bar of the scoring point, with bars taken from the
manifest's true output grid. The scoring point is `first_repeat_s` for a
freeze and the cut for a splice or jump. Every flag on a clean original counts
as a false alarm.

| | train (15 tracks) | **held out (10 tracks)** |
|---|---|---|
| splice | 25/43 = 58% | **10/22 = 45%** |
| jump | 17/29 = 59% | **10/17 = 59%** |
| freeze (onset) | 28/33 = 85% | **23/26 = 88%** |
| dropout (onset) | 28/35 = 80% | **20/23 = 87%** |
| **overall recall** | 98/140 = 70.0% | **63/88 = 71.6%** |
| freeze offset | 28/33 = 85% | 21/26 = 81% |
| dropout offset | 25/35 = 71% | 19/23 = 83% |
| false alarms | 55 in 70.5 min = 0.78/min | **43 in 48.6 min = 0.88/min** |
| false alarms by type | cut 43, glitch 6, dropout 6 | cut 29, glitch 10, freeze 4 |

**Held out: recall 71.6% ≥ 70% and 0.88 false alarms/min ≤ 1.0, so PASS, but
the PASS relies on the glitch cue (see below).**

Without the glitch cue (`--no-glitch`, the same tuned thresholds, no
retuning):

| | train (15 tracks) | **held out (10 tracks)** |
|---|---|---|
| splice | 18/43 = 42% | **6/22 = 27%** |
| jump | 17/29 = 59% | **10/17 = 59%** |
| freeze (onset) | 28/33 = 85% | **23/26 = 88%** |
| dropout (onset) | 28/35 = 80% | **20/23 = 87%** |
| **overall recall** | 91/140 = 65.0% | **59/88 = 67.0%** |
| false alarms | 49 in 70.5 min = 0.70/min | **33 in 48.6 min = 0.68/min** |

**Without the glitch cue, held out: recall 67.0% < 70%, so FAIL** (false
alarms pass at 0.68/min).

On the held-out originals, false alarms cluster by track: boys-noize-shine 10,
u-07 8, hate-or-glory 7, rims 7, u-09 4, blawan 3, gesaffelstein 3, void 1,
arca-held-apart 0, objekt-second-witness 0. The 4 freeze false alarms are real
loops of 8 or more bars in hate-or-glory and rims that repeat to within
0.5 dB.

Caveats:
- The margin is small: 2 more misses or 6 more false alarms would fail it.
  With 10 held-out tracks and 88 faults, the uncertainty is a few points either
  way.
- Recall is type-agnostic: a dropout caught by the cut flag counts.
- Flags on faulted files that match no fault are not scored (the metric has no
  precision term). `plots/k0_cuts.png` shows they exist: novelty peaks at
  regular phrase points.
- **Process disclosure.** During development, one exploratory run on a partial
  corpus (79 of 96 versions, an earlier detector without the dropout shape
  test or the relative novelty) printed held-out
  numbers once: recall 0.65, 0.64 false alarms/min. After that I looked only at
  training numbers, and I tuned nothing on the held-out set. The changes made
  after that run were motivated by training-side analysis: the per-track
  false-alarm list on training originals and per-fault feature values.
  Still, a reader should count this as a mild leak.

## Plots

- `plots/k0_cuts.png`: a held-out version with a jump, a splice and a dropout.
  It shows novelty for each kernel and combined, the ramp per bar line, fault
  markers and flags. The jump is caught. The splice (~91 s) shows no novelty
  peak and is missed.
- `plots/k0_freeze_dropout.png`: loop distance falls from ~2 dB to ~0.02 dB
  across a freeze. A high-pass dropout makes a −60 dB low-band step with no
  broadband step.
- `plots/k0_clean_boundaries.png`: a clean held-out track (u-07) with its real
  section boundaries. Several real "drop" boundaries reach the novelty
  threshold, and the ramp before them is no larger than anywhere else.

## What didn't work

- **The ramp does not separate prepared boundaries from faults here.** At the
  bar line of each event, the ramp score has these medians, with the share of
  events at ≥ 3:
  - real boundaries (135): 1.09, 13% ≥ 3
  - all bar lines: 0.98, 11%
  - injected splices: 1.04, 12%
  - injected jumps: 0.75, 9%

  Tuning settled on `ramp 3.0`, so the ramp vetoes only about one candidate in
  ten. Possible reasons:
  - The `_boundaries` annotations are coarse (0.5 s) and some are off by a bar
    or more.
  - Many boundaries in this corpus are hard cuts by design (Objekt, Ryoji
    Ikeda, Emptyset), with no build before them.
  - Energy, brightness and density trends over 2-8 bars are noisy in dense
    electronic music.

  An earlier ramp without the r² weighting and with a per-file bar-to-bar
  scale was worse: it scored noise in steady tracks as ramps.
- **What does reduce cut false alarms is file-relative novelty** (`nov_rel`).
  Tracks built from abrupt changes have a high 95th percentile, so only
  outliers in their own terms are flagged. Under an earlier parameter set without it,
  objekt-tinderbox and ryoji-ikeda alone produced 31 of the training false
  alarms.
- **Splices between similar material are mostly invisible** to timbre novelty.
  Two timing cues were tried:
  - Beat-interval irregularity from the tracker (kept as `glitch`): about half
    the splices exceed 0.15, at ~0.6 false alarms/min on the originals before
    merging.
  - The jump in onset-envelope phase at the local beat period, compared over
    2 bars before and after: it caught 31-40% of splices at 0.6-0.7 false
    alarms/min. With the glitch cue present it added nothing, the tuner
    switched it off, and I removed it.
- **The z-scored-feature loop distance** was fragile for freeze on synthetic
  audio, because near-constant dimensions blow up under z-scoring. Mean
  |log-mel difference| in dB, with a mel power floor and fractional
  beat-frame weighting, separates exact repeats (0.01-0.07 dB) from real loops
  (0.4+ dB on most tracks).
- **A broadband level drop alone is a bad dropout cue.** Real breakdowns drop
  by 15-18 dB too. The spectral-shape test lifted training dropout recall from
  45% to 80% at about the same false alarms (on the partial-corpus
  development runs).
- MERT/MuQ were not tried (optional per the brief, and they would need a
  licence/CPU check first).

## Tests

`critic/tests/test_k0_detect.py` builds synthetic 120 BPM tracks with per-bar
variation and gives the detector the nominal beat grid, with the tuned
`PARAMS`. The exception is the glitch test, which gets the true, stumbling
grid of the spliced output. The tests check that:
- a hard off-bar splice between two sections is flagged within ±1 bar
- an off-bar splice within one section, on its true beat grid, is flagged
  by the glitch cue, and with glitch skipped no glitch flag remains
- a 4-bar −18 dB drop has its onset and offset flagged as `dropout`
- a 1-bar loop repeated 20 times is flagged as `freeze` at the first seam
- an A→B switch at a bar line prepared by an 8-bar riser is **not** flagged,
  while the same switch without the riser **is** flagged as a cut
