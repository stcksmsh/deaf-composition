# Phase 0 report: can a critic hear what the ear hears?

Date 2026-12-07. For the owner and the planning agent deciding what Phase 1 may rely on.
Every number is from `critic/K0_REPORT.md`, `K1_REPORT.md`, `K2_REPORT.md`, `critic/data/manifest.json`
or the metrics JSON in `/secondary/deaf-composition-data/critic/{k0,k1,k2}/`. No new experiments were run.

**Question.** Before any generator is built, can a critic detect what the ear hears and steady-state review
missed: abrupt walls (splice), unprepared jumps, static loops (freeze) and abrupt density drops (dropout)?
The composer stays deaf.

**Corpus** (`critic/data/manifest.json`): 25 tracks, 96 faulted versions (4 skipped, short tracks),
228 faults (splice 65, freeze 59, jump 46, dropout 58), 25 clean negatives. Beats from madmom
(allin1 does not run on CPU here: natten).

## Headline

| critic | bar | result | verdict |
|---|---|---|---|
| K0 cut detector, no glitch cue | recall >= 70%, <= 1 FA/min | 67.0%, 0.68 FA/min | **FAIL** |
| K0 with glitch cue | same | 71.6%, 0.88 FA/min | PASS, but rests on an injection artefact |
| K1 afekt brain readouts | p < 0.05 and AUC >= 0.7 vs real boundaries | p 0.0009, AUC 0.448 | **FAIL** |
| K2 surprise: freeze | AUC >= 0.8 | 0.750 | **FAIL** |
| K2 surprise: jump | permutation p < 0.05 | 0.0035 | **PASS** |
| K2 surprise: splice | permutation p < 0.05 | 0.029 | marginal, not reliable |

No critic detects all four faults. Freeze and dropout are caught by K0 (88% and 87%), jump by K2
and partly by K0 (59%), splice by nothing dependable.

## K0: cut detector (`K0_REPORT.md`, `k0/summary*.json`)

Method: madmom beats tracked on each faulted file (never the manifest grid). Beat-synced features, Foote
checkerboard novelty (kernels 8/16/32 beats) with file-relative thresholds, a pre-boundary ramp veto,
a loop-distance freeze detector, a level-step dropout detector with a spectral-shape test, and a "glitch"
cue (beat-interval irregularity). Thresholds tuned on 15 training tracks (FA capped at 0.8/min), scored once
on 10 held-out tracks (88 faults, 48.6 min of clean audio). A hit is a flag within +-1 bar.

| held out (10 tracks) | with glitch | **no glitch (verdict)** |
|---|---|---|
| splice | 10/22 = 45% | **6/22 = 27%** |
| jump | 10/17 = 59% | **10/17 = 59%** |
| freeze (onset) | 23/26 = 88% | **23/26 = 88%** |
| dropout (onset) | 20/23 = 87% | **20/23 = 87%** |
| overall recall | 63/88 = 71.6% | **59/88 = 67.0%** |
| false alarms | 43 = 0.88/min | **33 = 0.68/min** |
| verdict | PASS | **FAIL (recall < 70%)** |

Honest headline: the PASS with the glitch cue is an injection artefact. `inject_faults.py` cuts and re-enters
splices at 0.25-0.75 of a bar, so every splice shifts the beat phase and the tracker stumbles; the glitch cue
detects exactly that. Real joins at bar lines would not do this. The no-glitch run (same thresholds, no
retuning) is the verdict that counts: FAIL.

What did not work:
- The pre-boundary ramp (the method's central idea) does not discriminate: median ramp score 1.09 at real
  boundaries vs 1.04 at injected splices vs 0.98 at all bar lines; 13% / 12% / 11% are >= 3.
- Splices between similar material show no timbral novelty (27% without the glitch cue).
- A broadband level drop alone is a bad dropout cue (real breakdowns drop 15-18 dB too).
- Disclosed: one exploratory run on a partial corpus printed held-out numbers (recall 0.65, 0.64 FA/min); a mild leak.
- Margin is thin: with the glitch cue, 2 more misses or 6 more false alarms would fail.

![K0 freeze and dropout](plots/k0_freeze_dropout.png)

Loop distance falls from ~2 dB to ~0.02 dB across a freeze (`plots/k0_freeze_dropout.png`).

## K1: afekt brain as critic (`K1_REPORT.md`, `k1/summary.json`)

Method: braindump's own pipeline on each WAV; 10 readout lanes (surprisal L1-4, arousal, selfsimilarity,
coherence L1-4) averaged per beat and robust-z'd per file. Primary score `deriv` = mean |z[i] - z[i-1]| over lanes;
event score = max over +-1 bar. Co-location against random bars (10,000 permutations) and AUC against the 136 real
section starts in the clean originals. Fixed before any fault result was seen (commit `bd083b7`).

| `deriv`, faults vs real boundaries | n | co-location p | AUC |
|---|---|---|---|
| **all onsets** | 223 | **0.0009** | **0.448** |
| splice | 64 | 0.0438 | 0.428 |
| jump | 45 | 0.0011 | 0.625 |
| dropout | 55 | 0.0531 | 0.587 |
| freeze (first seam) | 59 | 0.9998 | 0.205 |

K0's 135 real boundaries (ramp analysis, K0 report) and K1's 136 scored boundaries are different sets: K1 scores the real section starts of the 25 clean originals (140, minus 4 excluded in the warm-up), K0 counts the annotated boundaries for its ramp statistic. The K0 report does not say why it has 135.

Bar: p < 0.05 AND AUC >= 0.7. **FAIL.** The readouts move at faults more than at random bars but not more than at
real, prepared boundaries (AUC 0.448). No fault type reaches 0.7, nor do the other scores (`cp` all-onset AUC 0.458,
`surp` 0.462). Per lane, all-onset AUC lies in 0.434-0.545 (post-hoc diagnostic).

What did not work:
- The readouts react to change, not to faults, so they cannot tell a broken transition from a prepared one.
- Freeze scores below chance: a loop is predictable and the per-beat lanes go flat.
- K1 beat-synced the faulted files on manifest `bars_s`, the grid that leaks splice positions. That could only
  inflate scores, so the FAIL stands.
- Two tracks have long tail bars where madmom stopped tracking. Found in the PR #3 code review (boys-noize-shine-shine 75.5 s tail bar, objekt-second-witness 23.7 s; `k1_run`/`k1_analyze` `bar_beats`), not stated in a K report.
- Untested observation: during a freeze the brain shows an arousal plateau and periodic coherence
  (`plots/k1_1_fault.png`). A regime readout might catch freezes; this is not a result.

![K1 faults, actress-corner v1](plots/k1_1_fault.png)

## K2: surprise sensor (`K2_REPORT.md`, `k2/metrics_seed*_*.json`)

Method: a GRU (64 units) predicts the next beat's 42 spectral features as a diagonal Gaussian; IC = NLL in nats,
normalised per track by the clean original. 5-fold by source track, each track tested by a model that never saw it.
The verdict grid is madmom beats tracked on each file itself (`--grid tracked`); the manifest grid is a leak check.
Splice/jump: max IC over a 9-beat window vs a within-file permutation null (10,000 draws). Freeze: IC-variance
flatness AUC vs length-matched clean windows.

| fault | n | seed 0 tracked (verdict) | seed 0 bars | seed 1 tracked | seed 1 bars | bar | verdict |
|---|---|---|---|---|---|---|---|
| freeze AUC | 59 | **0.750** | 0.766 | 0.753 | 0.777 | >= 0.8 | **FAIL** |
| jump p | 45 | **0.0035** | 0.019 | 0.027 | 0.030 | < 0.05 | **PASS** |
| splice p | 63 | **0.029** | 0.067 | 0.053 | 0.039 | < 0.05 | marginal |
| dropout onset p | 53 | 0.022 | 0.0099 | 0.052 | 0.051 | none | reported only |

Jump is robust: the cuts land on bar lines, it passes on both grids and both seeds, and it is significant in 5 of 5
folds at seed 1. Splice passes (p < 0.05) in 2 of 4 seed x grid runs (seed 0 tracked, seed 1 bars) and is significant in 1 of 5 folds (seed 0); its median spike
(4.5) is below the null mean (6.4), so the pass comes from a minority of large spikes. It may partly ride on the
off-bar injection artefact (the tracker can stumble).

What did not work:
- Freeze makes IC oscillate at the loop period instead of going flat, so the variance test (median 0.69 vs 5.00 clean)
  only separates partly. A periodicity measure (IC autocorrelation at the loop lag) was not tried as a pass test.
- Splices are mostly invisible in beat-averaged log-mel.
- Dropout is not flat either (flatness AUC 0.36): IC inside a dropout varies more than in clean music.

Licence: the published Bjare/Lattner/Widmer audio-surprisal code and weights (`SonyCSLParis/audioic`,
`CPJKU/pa-audioic`) are public and CPU-documented, but CC BY-NC 4.0 (non-commercial). Not integrated.

![K2 IC around freezes and splices](plots/k2_ic_freeze_splice.png)

## What Phase 1 can use

Detectable now (injected faults, held-out or out-of-fold):
- **Freeze:** K0 loop-distance detector, 88% held-out recall (23/26); offset 81% (21/26).
- **Dropout:** K0 level-step plus spectral-shape detector, 87% held-out recall (20/23).
- **Jump:** K2 IC spike, p 0.0035 (passes on every grid and seed). K0 also catches 59% (10/17). The two together were not tested.
- K0 false alarms are 0.68/min on clean originals, clustered by track (up to 10 on one track). Genuine loops of
  8+ bars in real music trigger the freeze detector (4 false alarms held out).

Not detectable (no critic passes):
- **Splice:** 27% with K0 no-glitch, K2 marginal, K1: co-location p 0.044 but AUC 0.43 vs real boundaries. Do not rely on any critic for splices.
- Telling a broken transition from a prepared one: the K0 ramp and all K1 readouts fail this.

Untested but promising:
- A **periodicity** statistic on K2's IC (autocorrelation at the loop lag) for freeze, since IC oscillates at the loop period.
- A **K1 regime readout** (arousal plateau, periodic coherence) for freeze.

## Open questions

1. **Injection method.** Splices cut at 0.25-0.75 of a bar make a beat-phase artefact that real music would not have;
   it inflates K0's glitch cue and possibly K2's splice result. A fairer splice corpus would cut on beat lines.
   Until then the splice numbers are not trustworthy in either direction.
2. **Licence.** Whether to license the CC BY-NC 4.0 audio-surprisal model if the album may be sold.
3. **kabl render access** for Phase 1: how the critic gets rendered audio is undecided.
4. **K1 grid.** K1 used manifest `bars_s` for faulted files; a rerun on self-tracked beats would remove the doubt
   (it could only lower scores).
5. **Stale command.** `K1_REPORT.md` still shows `python -m pytest ...` for the K1 tests; they are now unittest:
   `cd critic/tests && /secondary/hyst-env/brain/bin/python -m unittest test_k1_adapter test_k1_scores`.
6. **Report/JSON mismatches:** none found for the numbers quoted here (K0, K1, K2 and manifest JSON checked).
