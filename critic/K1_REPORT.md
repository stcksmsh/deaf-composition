# K1: the afekt listener as critic

**Verdict: FAIL.** The brain stays a narrator and visual layer only; it is not a critic.

Its readouts do move more around injected faults than at random bars (co-location p = 0.0009). But they move as much or more at
real, prepared section boundaries in the clean originals: the AUC is 0.448 against a threshold of 0.7. No fault type passes, and
no score or single lane comes close. Freeze faults score below chance: a frozen loop makes the brain's readouts *smoother*.

## Reproduce

```
/secondary/hyst-env/brain/bin/python critic/k1_run.py --seed 0              # adapter over 25 clean + 96 faulted files (~6 min)
/secondary/Programming/Github/ai-album/.venv/bin/python critic/k1_analyze.py --seed 0   # numbers + plots (~4 min)
/secondary/hyst-env/brain/bin/python -m pytest critic/tests/test_k1_adapter.py critic/tests/test_k1_scores.py
```

Inputs:
- the slice 2 manifest `/secondary/deaf-composition-data/critic/manifest.json` (sha256 `004da1f8e591ab6a…`, 96 versions, 25 negatives);
- `references/_boundaries/*.manifest.json`;
- the afekt B7 epoch 6 checkpoint.

Outputs: per-file readout JSON in `/secondary/deaf-composition-data/critic/k1/{clean,faulted}/`, the full numbers in
`/secondary/deaf-composition-data/critic/k1/summary.json`, and the plots in `critic/plots/k1_*.png`.

## Method

**Adapter** (`critic/afekt_adapter.py`): runs braindump's own pipeline on any WAV:
1. `fast_features`
2. corpus `feature_stats` standardisation and the beat-phase input (`b2.build_inputs`)
3. `braindump.run_song` (state carried over 60 s chunks)
4. `braindump.export_arrays`

It writes every lane with explicit timestamps, following braindump's timebases: 30 Hz `k/30`, coherence 10 Hz at the window end,
`layer_mean_re` at 100 Hz. The afekt modules are imported read-only, with bytecode writing off. It takes about 3 s per track on
CPU once beats are supplied; about 18 s when it has to track the beats itself.

**Beats:** the same rule for clean and faulted files. Each slice 2 bar (`bars_s`, madmom downbeats, every track 4/4) is split
into 4 equal beats on the file's own output timeline. This grid is the model's beat-phase input and the scoring grid.

**Fixed before any fault result was looked at** (in the docstring of `critic/k1_analyze.py`, first commit `bd083b7`):
- **Lanes (10):** surprisal L1–L4, arousal, selfsimilarity, coherence L1–L4. These were left out:
  - gain and exponent: 2 s block-held functions of arousal;
  - `layer_mean_re`: an oscillating trace with no level after beat averaging;
  - `input_rms`: an input, not a readout.
- **Per beat:** the mean of each lane over the beat, robust-z'd per file and lane (median, 1.4826·MAD). A beat is valid only when all 10 lanes are finite.
- **Three scores, all reported:**
  - `deriv` (**primary**): mean over lanes of |z[i] − z[i−1]|;
  - `cp`: mean over lanes of |mean of the next 4 beats − mean of the previous 4|;
  - `surp`: robust z of the per-beat max of mean(L1, L2) surprisal, the model's own short-horizon surprise.
- **Event score:** the maximum score over the beats of the event's bar and one bar either side (±1 bar).
- **Co-location:** the mean event score over the faults, against a null that draws the same number of bars per file, without
  replacement, from that file's eligible bars. 10,000 permutations with `--seed 0`, one-sided p.
- **AUC:** fault event scores against the event scores at the real section starts of the 25 clean originals (t = 0 dropped).
- **Pass:** for `deriv`, p < 0.05 and AUC ≥ 0.7.

**Changed after commit `bd083b7` and before any fault result existed, on the coordinator's instructions once the manifest shape was known:**
- the event window went from ±4 beats to ±1 bar on `bars_s`;
- the beat grid went from synteza `analyze_mix` to the madmom bars, for both sides;
- freeze onsets are scored at `params.first_repeat_s`, the first loop seam (`start_s` there is a seamless copy);
- freeze and dropout are also scored at `end_s` and reported separately (`@end`).

All "all faults" rows use onsets only.

**Exclusions** (any beat in the ±1-bar window inside the warm-up, where surprisal L4 and selfsimilarity are NaN for the first
16–17 s, or the window leaves the bar grid):
- `deriv`: 4 of 140 boundaries and 5 of 228 fault onsets;
- `cp`: 7 boundaries and 8 onsets;
- `surp`: 4 boundaries and 4 onsets.

The per-type counts are in the tables below.

## Results

Boundaries: 136 scored (`deriv`), mean event score 1.611.

**deriv (primary)**

| faults | n | excluded | mean score | co-location p | AUC vs boundaries | pass |
|---|---|---|---|---|---|---|
| **all onsets** | 223 | 5 | 1.879 | **0.0009** | **0.448** | **no** |
| splice | 64 | 1 | 1.568 | 0.0438 | 0.428 | no |
| jump | 45 | 1 | 3.811 | 0.0011 | 0.625 | no |
| dropout | 55 | 3 | 1.899 | 0.0531 | 0.587 | no |
| freeze (first seam) | 59 | 0 | 0.724 | 0.9998 | 0.205 | no |
| dropout@end | 57 | 1 | 1.525 | 0.1572 | 0.489 | no |
| freeze@end | 59 | 0 | 0.781 | 0.9911 | 0.209 | no |

**cp**: 133 boundaries, mean 1.574.

| faults | n | p | AUC |
|---|---|---|---|
| all onsets | 220 | 0.0001 | 0.458 |
| splice | 62 | 0.0035 | 0.457 |
| jump | 45 | 0.0001 | 0.662 |
| dropout | 55 | 0.0010 | 0.612 |
| freeze | 58 | 0.9984 | 0.156 |
| dropout@end | 57 | 0.0076 | 0.567 |
| freeze@end | 59 | 0.9996 | 0.145 |

**surp**: 136 boundaries, mean 5.701.

| faults | n | p | AUC |
|---|---|---|---|
| all onsets | 224 | 0.0055 | 0.462 |
| splice | 65 | 0.0420 | 0.466 |
| jump | 45 | 0.0078 | 0.547 |
| dropout | 55 | 0.0580 | 0.587 |
| freeze | 59 | 0.9984 | 0.277 |
| dropout@end | 57 | 0.3280 | 0.445 |
| freeze@end | 59 | 0.8891 | 0.310 |

Every score fails the AUC threshold for every fault type. Jumps come closest (AUC 0.625 on `deriv`, 0.662 on `cp`).

**Post-hoc diagnostic, not part of the test:** `deriv` on each lane alone. The all-onset AUC lies between 0.434 and 0.545 across
the 10 lanes, and the jump AUC between 0.525 and 0.664. No single lane separates faults from boundaries either.

## Plots

- `critic/plots/k1_0_fault.png`: actress-corner v0 (dropout, splice). Nothing stands out at either fault.
- `critic/plots/k1_1_fault.png`: actress-corner v1 (splice, jump, freeze). There is a small arousal step at the jump. Over the
  freeze, arousal rises to a plateau and coherence becomes strictly periodic, yet the per-beat scores fall.
- `critic/plots/k1_2_clean.png`: actress-corner, clean, with the real section boundaries. The score traces look the same as in the faulted files.

## What didn't work, and what was seen

- **The readouts react to change, not to faults.** They move at splices, jumps and dropouts above chance, but no more than at
  composed section changes. A critic built on them cannot tell a broken transition from a prepared one, which is the whole job.
- **Freeze is invisible to jump scores, or worse.** A loop is perfectly predictable, so surprisal drops and the per-beat lanes go
  flat. In the plots the brain does enter a distinct *state* during a freeze: a raised arousal plateau and periodic coherence. A
  level or regime readout might catch freezes. That is an untested observation, not a result.
- **End-of-file artefact:** L3/L4 surprisal spikes in the last ~5 s of every file (visible in all three plots). It does not touch
  the scoring, because slice 2 keeps faults ≥ 4 bars from the tail and every ±1-bar window ends at least 7.6 s before the file end.
- **Selfsimilarity** decays to near zero after warm-up and then carries little information. Robust z over a nearly flat lane
  mostly amplifies noise.
- **Not tried:** tuning lanes, weights or windows to pass. The brief forbids it, and the per-lane diagnostic suggests it would not help.

## afekt repo

`git -C /secondary/Programming/Github/afekt status --porcelain` was empty before and after this run. Nothing was written there.
