# critic

Phase 0 tooling for testing whether a critic can detect what the ear hears.
CPU only, no GPU, no API calls.

## Venv

The critic has its own venv outside the repo, shared by every worktree. Do not
install into the repo's `.venv`.

```sh
V=/secondary/deaf-composition-data/critic-venv
uv venv -p 3.12 $V
VIRTUAL_ENV=$V uv pip install -r critic/requirements.txt

# madmom: the PyPI release does not work on Python 3.12, and a source archive
# lacks the models submodule, so fetch both at pinned commits.
cd "$(mktemp -d)"
curl -sSLo m.zip https://github.com/CPJKU/madmom/archive/27f032e8947204902c675e5e341a3faf5dc86dae.zip
curl -sSLo mm.zip https://github.com/CPJKU/madmom_models/archive/7e3dc1b0cad499792767074d03c38b194b9b0a79.zip
unzip -q m.zip && unzip -q mm.zip
rmdir madmom-27f0*/madmom/models && mv madmom_models-7e3d* madmom-27f0*/madmom/models
VIRTUAL_ENV=$V uv pip install --no-build-isolation ./madmom-27f032e8947204902c675e5e341a3faf5dc86dae
```

## Fault corpus

```sh
$V/bin/python critic/inject_faults.py --seed 0        # --data-root, --source-dir, --jobs
$V/bin/python -m unittest discover critic/tests
```

Reads the 25 tracks in `references/_raw/` of the main checkout (read-only) and
writes under `--data-root` (default `/secondary/deaf-composition-data/critic/`):

- `beats/<track>.json`: cached beat/downbeat grid per track
- `faulted/<track>__v<k>.wav`: 4 faulted versions per track, 2-3 faults each
- `manifest.json`: also committed as `critic/data/manifest.json`

Fault types: `splice` (off-bar cut to a point >= 32 bars away, no crossfade),
`jump` (at a bar line, to a bar >= 16 bars away whose 2-bar RMS differs by
>= 6 dB from the 2 bars before), `freeze` (1-2 bars repeated to fill 30-60 s),
`dropout` (4 bars at -18 dB or high-passed at 250 Hz, instant on and off).
Faults are >= 16 output bars apart. Every fault has `type`, `start_s`, `end_s`,
`start_sample`, `end_sample`, `bar_index`, `end_bar_index` and `params`, all in
the output file's timeline; each version carries its own output bar grid
`bars_s`. Clean originals are listed under `negatives` by path. Skips,
substitutions and reduced fault counts are listed in the manifest's `log`.
Same seed gives a byte-identical manifest.

Beat tracker: madmom (RNN downbeat activations + DBN tracker, 3/4 or 4/4).
All-in-one (`allin1` 1.1.0) was tried first, but it needs the old natten
`natten1dav` API (natten < 0.17.4); there is no CPU wheel of it for current
torch and the natten 0.17.3 source build fails, so allin1 does not run here.

## K0 cut detector

```sh
$V/bin/python critic/k0_detect.py --seed 0   # --data-root, --jobs, --n-test, --no-glitch
$V/bin/python critic/k0_plots.py --seed 0    # critic/plots/k0_*.png
```

Flags splices and unprepared jumps (Foote novelty with no ramp before it, plus
a beat-timing stumble), freezes (runs of beats matching the beat one loop
later) and dropouts (a level drop that comes back). It tracks beats on each
faulted file itself (cached in `<data-root>/k0/beats/`), splits the source
tracks by seed, tunes thresholds on the training tracks and scores the
held-out ones. Writes `<data-root>/k0/flags.json` and `summary.json`; features
are cached in `<data-root>/k0/frames/`. Results: `critic/K0_REPORT.md`.

## K2: surprise sensor

```sh
$V/bin/python critic/k2_surprise.py train --seed 0
$V/bin/python critic/k2_surprise.py eval --seed 0 --plots critic/plots   # --grid tracked (default) or bars
$V/bin/python -m unittest critic/tests/test_k2_surprise.py
```

A small GRU predicts the next beat's features (log-mel, RMS, flux) from the last
32 beats; a beat's information content is the Gaussian NLL of what it heard.
5-fold by source track, trained on clean originals only. Eval beat-syncs on madmom
beats tracked on each file itself (`k0/beats/`) by default. Features, models, IC
curves and `metrics_seed<k>_<grid>.json` go under `/secondary/deaf-composition-data/critic/k2/`.
Needs torch (CPU wheel, see `requirements.txt`). Results: `critic/K2_REPORT.md`.
