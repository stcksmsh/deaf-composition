# Composer first pass (Phase 1)

`composer/run.py` turns the four owner-approved style rows into tracks without ever hearing
them. The model sees only DSL errors, hard-gate failures and the compact critic report.

## Flow

Per brief (`composer/briefs/<id>.toml`, the owner's row verbatim): one `claude-opus-5-5` call
(`composer/prompts/brief.md`) writes `runs/phase1-first/<id>/brief.json`: tempo, key/mode,
sections with bar lengths, one motif, a roster of 4-6 voices with their composites. The
brief is checked (row tempo, 64-160 bars, sections a multiple of 4 in 8..64, roster size,
known composites, drum rows, an 8- or 16-step motif) and refused if it breaks a rule.

Per attempt (seeds 1-5): one `claude-sonnet-5-5` call (`compose.md`) writes a ```patch and a
```cue block. Then, in `.../data/<id>/<seed>/first/`:

1. `python -m composer.cuescore meta`
2. `python -m composer.patch compile --kabl $KABL_PIN --force`
3. `python -m composer.cuescore compile --binding`
4. `kabl-render` of the mix and of every voice's stem patch, in parallel, 5-minute timeout each
5. `composer.gate.check` (a crash or timeout is a `render_failure` with the stderr tail);
   stem WAVs are deleted once gated
6. `composer.report.run_critic` (critic venv) and `composer.report.build`

An answer that is not exactly one block of each, or any error in steps 1-5, goes with the
errors to one `claude-haiku-5-5` repair call (`repair.md`), and the pipeline runs once more
in `.../repair/`. If that fails too, the attempt is recorded as failed; there is no second
repair. Every call uses the same cached system block: `prompts/system.md`, then
`docs/patch-dsl.md`, then `docs/cue-score.md`.

## Commands

```sh
V=/secondary/deaf-composition-data/composer-venv/bin/python
export TMPDIR=/secondary/deaf-composition-data/scratch/tmp DC_BUDGET_USD=15
# kabl checkout at composer/patch's pinned commit, and the kabl-render binary
# (or export KABL_PIN and KABL_RENDER instead of passing the flags)
K="--kabl-pin <checkout> --kabl-render <binary>"
$V -m composer.run brief techno            # Opus brief only
$V -m composer.run $K attempt techno 1     # one attempt (refused if already recorded)
$V -m composer.run $K all                  # every unrecorded attempt, briefs in order
$V -m composer.run $K rerender techno 1    # render the committed DSL again, compare sha256
$V -m composer.run summary                 # runs/phase1-first/summary.md
$V -m composer.export                      # 10 blind-listen files + key.json
$V -m composer.export --single techno/1 --name early-techno.wav
```

`all` stops cleanly on `BudgetExceeded` or a failed API call (nothing is recorded for the
attempt in flight, so it can run again) and once the median cost of the recorded attempts
(at least 4) is over $0.50.

## What is kept

Committed, per attempt, under `runs/phase1-first/<brief>/<seed>/`: `track.patch` and
`track.cue` (final), `pre-repair/` (the first answer's DSL, or `answer.txt` if it had no
blocks), `brief.json`, `gate.json`, `report.json` and `report.txt` (when the gate passed),
and `record.json`: brief, seed, run id, outcome (`first_try`, `after_repair`, `failed`),
first and final stage and errors, gate failures, critic events and counts, the score's seed,
the mix path, its sha256 and kabl-render's stdout line. WAVs stay in
`/secondary/deaf-composition-data/runs/phase1-first/`.

Reproduce an attempt from git: the committed DSL, its seed and the pinned kabl commit give a
byte-identical mix (`rerender`). The LLM's answers are in the ledger's `responses/` by run id
`phase1-first/<brief>/<seed>` (Opus: `phase1-first/<brief>`).

## Cost and K3

`summary` reads only the run records and the ledger. An attempt's cost is the spend of the
ledger lines tagged with its run id plus a fifth of its brief's Opus call. K3 counts the
attempts that compiled, validated and passed the hard gate after at most one repair.

## Export

`composer/export.py` picks, from the attempts that passed the gate, the 5 with the lowest
badness (sum of critic dropout and jump strengths; freeze does not count) and 5 others drawn
with `random.Random(seed)`, shuffles them with the same generator, and writes them as
`01.wav`..`10.wav` (24-bit) plus `key.json` to `/secondary/deaf-composition-data/listen/phase1-first/`.
All files get one gain each to a common BS.1770-4 integrated loudness: -14 LUFS, or lower if
a file would otherwise peak above -1 dBTP. `key.json` holds the target, the measured loudness
of each written file and their spread.
