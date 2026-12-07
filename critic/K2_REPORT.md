# K2: the surprise sensor

Phase 0, slice 4. Question: does a musical-surprise signal (information content,
IC, per beat) separate the faults a listener hears from clean music? A `freeze`
should make IC go flat; a hard `splice` or unprepared `jump` should make it spike.

## Result

**Verdict grid: self-tracked beats** (`--grid tracked`, the default): every file,
clean or faulted, is beat-synced on madmom beats tracked on that file itself, so
the features cannot know where a fault is. The manifest grid (`--grid bars`) is
shown next to it as a leak check. Primary run: `--seed 0`, 5-fold by source track,
every track tested once by a model that never saw it, pooled over the 5 folds.
Thresholds from the brief.

| fault | test | n | tracked grid (verdict) | bars grid (leak check) | bar | verdict |
|---|---|---|---|---|---|---|
| freeze | IC-variance flatness AUC vs length-matched clean windows | 59 (vs 382 / 369 clean windows) | **AUC 0.750** | 0.766 | >= 0.8 | **FAIL** |
| splice | spike within +-1 bar, within-file permutation test | 63 | **p = 0.029** | p = 0.067 | < 0.05 | **PASS (marginal)** |
| jump | same | 45 | **p = 0.0035** | p = 0.019 | < 0.05 | **PASS** |
| dropout | onset spike / offset spike / flatness AUC | 53 / 58 / 58 | p = 0.022 / p = 0.11 / AUC 0.36 | p = 0.0099 / p = 0.081 / AUC 0.26 | none | reported only |

Second split, `--seed 1` (new fold assignment and init), same models protocol:

| fault | tracked grid | bars grid |
|---|---|---|
| freeze AUC | 0.753 (FAIL) | 0.777 (FAIL) |
| splice p | 0.053 (FAIL) | 0.039 |
| jump p | 0.027 (PASS) | 0.030 |
| dropout on / off p, flat AUC | 0.052 / 0.082, 0.49 | 0.051 / 0.067, 0.34 |

K2 as built is a **partial pass**: it hears jumps on both grids and both seeds;
freeze fails its bar everywhere (AUC 0.75-0.78); splice is a coin toss around the
threshold (p 0.029-0.067 over the four runs, passing in 2 of 4, and significant in
only 1 of 5 folds on its own), so the splice pass is marginal and should not be
relied on.

**Grid leak check.** The manifest `bars_s` is the true output grid, so the bar
holding a splice is irregular (the cut is at 0.25-0.75 of a bar and re-enters at an
independent fraction) and a beat grid built from it could put a feature edge
exactly at the fault. On the self-tracked grid the splice and jump results are no
weaker (splice p 0.029 vs 0.067, jump p 0.0035 vs 0.019 at seed 0; mixed at seed
1), so the bars grid did not create the detections. Note also that splices are
injected **off-bar**, which shifts the beat phase at the cut; a beat tracker sees
that phase jump and so does a beat-synced feature. Real joins in generated music
made at bar lines would not do this, so the splice numbers here may overstate
what K2 would catch on joins that keep the beat phase.

**Determinism.** `eval --seed 0` (tracked grid) run twice gave the same metrics
JSON, sha256
`efb7feae23dc752b651b7208018f55add27e90ceff52e973609d0ef8f81a0575` both times;
training `--seed 0` twice gave bit-identical weights for all 5 folds.

## Step 1: is the Bjare, Lattner & Widmer model usable here?

Checked on 2026-12-07; nothing was installed or run.

| | ICASSP 2025, "Estimating Musical Surprisal in Audio" | follow-up (arXiv 2508.05306, ISMIR 2025; and the NeurIPS AI4Music 2025 / EUSIPCO 2026 paper) |
|---|---|---|
| Code | [SonyCSLParis/audioic](https://github.com/SonyCSLParis/audioic) (`pip install audioic`) | [CPJKU/pa-audioic](https://github.com/CPJKU/pa-audioic); the audioic README points here for the newer models |
| Model | GIVT-style autoregressive transformer over Music2Latent latents, GMM output | rectified-flow (diffusion) model over a perceptually aligned Music2Latent ("pa-music2latent") |
| Weights | public, in the repo: `audioic/gmm.pt` (54.7 MB), "retrained on open data" | public on Hugging Face, `CPJKU/pa-audioic`, file `pa_rectflow.pt`, fetched on first use |
| Licence | **CC BY-NC 4.0** (non-commercial; commercial licence via Sony CSL) | **CC BY-NC 4.0** |
| CPU | yes: `--device "cpu"` is a documented CLI option (default `cuda`) | yes: `--device "cpu"` documented; but IC is an ODE likelihood (default 100 Euler steps x 4 Hutchinson runs), so expect it to be slow on CPU; not measured |
| Deps | torch >= 2.3, torchaudio, librosa, music2latent, x-transformers==1.42, einops, jsonargparse | same, with music2latent from git |
| Output | CSV of IC per Music2Latent frame (~93 ms), in nats | same, optionally at several noise levels |

Finding: both are public and CPU-runnable, with weights. The licence is
non-commercial, which matters if the album is ever sold. The ICASSP model is the
cheap one to try (one forward pass per file); the diffusion follow-up is the
better-motivated one but costs an ODE solve per frame. Integration needs the
owner's yes; it would replace only the "model" box below, and the scoring in
`k2_surprise.py` could take its IC CSV as input after resampling to beats.

## Method (fixed before any fault result was looked at)

**Beat grid.** Training: each clean original's bar grid `bars_s` (madmom
downbeats from the manifest; the last bar ends at the file end), each bar split
into 4 equal beats. All 25 tracks are 4/4 (the script checks this against the
madmom grids in `beats/`). Evaluation, `--grid tracked` (verdict): madmom beats
tracked on each file itself, `beats/<track>.json` for clean originals and
`k0/beats/<track>-v<k>.json` (tracked by the K0 builder on the faulted file) for
versions. `--grid bars`: the training rule applied to every file's own manifest
`bars_s`. The same trained models are used for both; `bars_s` is used only to place
scoring windows. The tracked grid was added after review (see Result); the models
were not retrained or tuned for it. Tracked beats are real madmom beats rather than
equal quarters of a madmom bar, a small shift from the training grid that applies
equally to clean and faulted files.

**Features, 42 per beat.** Mono mix, STFT with a 40 ms Hann window and 5 ms hop,
40 HTK-mel bands 30 Hz - 16 kHz. Per beat: log of the mean mel power per band (40),
log RMS (1), mean positive log-mel flux (1). Standardised with the mean and
std of the fold's training tracks.

**Model.** GRU (1 layer, 64 units) + linear head giving the mean and log-variance
of a diagonal Gaussian over the next beat's 42 features. log-variance is clamped to
[-4.6, 8] (sigma >= 0.1 standardised units). Trained with Adam (lr 2e-3, batch 256)
on every 33-beat window of the clean originals of the training tracks; loss is the
Gaussian NLL at positions with >= 8 beats of context.

**IC.** For beat t: the model reads beats t-32..t-1 from a fresh state and IC(t) is
the Gaussian NLL of beat t's features, in nats (summed over the 42 dims). The first
32 beats of each file have no IC (warm-up). For scoring, IC of every version of a
track is normalised by the median and MAD of the IC of that track's clean original
(same model), so tracks can be pooled.

**Budget.** 40 epochs per fold, fixed; no wall-clock cap. Training all 5 folds took
242 s on the laptop CPU (438 s while other jobs shared the CPU). Torch is seeded,
`torch.use_deterministic_algorithms(True)`, 4 threads. Training twice with
`--seed 0` gave bit-identical weights for all 5 folds; `eval --seed 0` twice gave a
byte-identical metrics JSON.

**Splits.** The 25 source tracks are shuffled with `--seed` and dealt into 5 folds
of 5 (20 train / 5 test each). Train: clean originals of the 20 train tracks only.
Test: the clean original and all 4 faulted versions of each of the 5 test tracks.
The verdict uses the pooled out-of-fold result; per-fold numbers and a second
seed are below so it does not hang on one split.

**Freeze test.** Window = `params.first_repeat_s` .. `end_s` (where the listener
starts hearing the repeat). Score = variance of the normalised IC of the beats in
the window. Clean comparison: for each freeze of L beats, the clean original of
the same track (after warm-up) is tiled into non-overlapping windows of exactly L
beats, so every comparison window has the freeze's own length (lengths are
matched by construction, never by padding or cropping the freeze). AUC =
P(freeze variance < clean variance), all freeze/clean pairs pooled.

**Splice/jump test.** Scoring point t0 = `start_s` (= `end_s`). Spike score = max
normalised IC over a fixed 9-beat window: the beat containing t0 +- 4 beats (1 bar).
Statistic = mean spike score over all faults of the type. Null: each fault's
centre beat replaced by a beat drawn uniformly from the same file's valid centres
(window past warm-up and inside the file), 10,000 draws, seeded; p = (1 + #null >=
observed) / 10,001, one-sided. Observed and null windows have the same beat count.
A file with no valid centre is skipped and counted (`excluded_no_candidates`; none
here). Other faults in the file stay in the null pool, which makes the test
conservative. (After review the window changed from "+-1 bar in seconds" to this
fixed beat count; the bars-grid numbers above are re-run with it.)

**Dropout.** Onset spike at `start_s` and offset spike at `end_s` (same test), and
the flatness AUC over `start_s`..`end_s`. No pass bar.

**Exclusions (warm-up).** A scoring point is excluded if its 9-beat window starts
before beat 33 (index 32) or runs past the last beat; a freeze/dropout window is
excluded if it starts before beat 33. Tracked grid: 2 splices, 1 jump, 5 dropout
onsets excluded (bars grid: 2, 1, 4); no freeze. The clean-window tiling also
skips the warm-up.

## Numbers per fold (seed 0, tracked grid)

| fold | test tracks | freeze AUC | splice p (n) | jump p (n) | dropout on p | dropout off p | dropout flat AUC |
|---|---|---|---|---|---|---|---|
| 0 | arca-held-apart, arca-now-you-know, hubble, objekt-tinderbox, rims | 0.557 | 0.612 (12) | 0.0006 (9) | 0.008 | 0.590 | 0.357 |
| 1 | blawan-fram, justice-phantom, perc-wicker-steel, ryoji-ikeda-data-matrix, u-09 | 0.819 | 0.188 (15) | 0.034 (9) | 0.033 | 0.106 | 0.309 |
| 2 | boys-noize-shine, data-triplex, emptyset-function, gesaffelstein-pursuit, justice-genesis | 0.818 | 0.361 (11) | 0.0011 (10) | 0.040 | 0.085 | 0.271 |
| 3 | actress-corner, actress-purple-splazsh, data-duplex, hate-or-glory, objekt-second-witness | 0.675 | 0.491 (12) | 0.070 (10) | 0.198 | 0.013 | 0.425 |
| 4 | boys-noize-lava, justice-stress, rotting-sound, u-07, void-emptyset | 0.864 | 0.016 (13) | 0.065 (7) | 0.153 | 0.241 | 0.408 |
| pooled | all 25 | **0.750** (59) | **0.029** (63) | **0.0035** (45) | 0.022 | 0.110 | 0.356 |

Pooled detail (seed 0, tracked): freeze median IC variance 0.69 vs clean 5.00.
Splice mean spike 12.6 vs null mean 6.4 (null 95th pct 10.7), but the **median**
splice spike is 4.5, below the null mean: the pass comes from a minority of splices
with large spikes, not from a typical splice. Jump mean spike 20.3 (median 7.2) vs
null mean 6.5 (95th pct 11.6).

Seed 1, tracked grid, per fold: freeze AUC 0.70-0.87; splice significant in 1 of 5
folds, jump in 5 of 5. All four runs' full metrics are in
`/secondary/deaf-composition-data/critic/k2/metrics_seed{0,1}_{tracked,bars}.json`.

## Plots

- `critic/plots/k2_ic_freeze_splice.png` (seed 0, tracked grid): raw IC (nats) for three test versions
  with freeze windows (blue), splices (red) and a jump (purple). In
  `actress-corner__v1` the freeze is easy to see by eye, but as a **regular
  oscillation** at the loop period, not a flat line.
- `critic/plots/k2_ic_jump_dropout.png`: three versions with jumps and dropouts.

## What didn't work, and why

- **Freeze is periodic, not flat.** A 1-2 bar loop gives the model the same
  32-beat context shifted by one loop, so IC repeats with the loop period. Within
  the loop, beats differ (kick vs hat beats), so the IC still swings between beat
  positions, and on busy tracks the swing is as large as clean IC variation. The
  variance test only sees the amplitude. A periodicity statistic (IC autocorrelation
  at the loop lag, or variance of IC differences one bar apart) would very likely
  separate freezes much better; it is a different metric from the brief's, so it is
  not used here and not reported as a pass.
- **Splices are mostly invisible at beat level.** Splice targets are >= 32 bars away,
  usually inside the same groove, and the cut is off-bar, so one beat gets a mix of
  two beats with similar spectra. Beat-averaged log-mel barely moves; a human hears
  the broken rhythm, which these features do not encode. Jumps, chosen for a >= 6 dB
  RMS change, are seen.
- **Dropouts are not flat either** (AUC 0.36 tracked, 0.26 bars: IC inside a dropout varies *more*
  than clean IC): the model never saw -18 dB or high-passed material, so every beat
  in it is surprising by a different amount.
- **Synthetic tests caught two feature problems before any real run was scored.**
  With a 21 ms hop, beat/frame alignment drifted with a 16-beat cycle, so an exact
  loop did not give identical features; and an unclamped variance made the model
  overconfident, turning that jitter into huge IC. The hop went to 5 ms and the
  log-variance got its floor. A first real training run with the old features was
  stopped before any evaluation; no fault metric was seen before these were fixed.
- The synthetic loop test also needed music-like training data (bars repeated 1-4
  times): a model trained on never-repeating material does not learn that
  repetition is predictable, and the loop is then not flatter.

## Reproduce

```sh
V=/secondary/deaf-composition-data/critic-venv
$V/bin/python critic/k2_surprise.py train --seed 0              # ~4 min CPU
$V/bin/python critic/k2_surprise.py eval --seed 0 --plots critic/plots   # --grid tracked (default)
$V/bin/python critic/k2_surprise.py eval --seed 0 --grid bars
$V/bin/python critic/k2_surprise.py train --seed 1              # second split
$V/bin/python critic/k2_surprise.py eval --seed 1
$V/bin/python critic/k2_surprise.py eval --seed 1 --grid bars
$V/bin/python -m unittest critic/tests/test_k2_surprise.py      # synthetic, ~15 s
```

Outputs: `/secondary/deaf-composition-data/critic/k2/` holds `features/*.npz`
and `features_tracked/*.npz` (cached per file, computed on first run),
`model_seed<k>_fold<f>.pt`, `ic_seed<k>_<grid>.npz` (IC per beat per file),
`metrics_seed<k>_<grid>.json`, and the run logs
`train_seed<k>.log` / `eval_seed<k>.log`, which record the seed and budget.
