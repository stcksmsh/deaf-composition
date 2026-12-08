# Composer first pass (Phase 1)

`composer/run.py` turns the four owner-approved style rows into tracks without ever hearing
them. The model sees only DSL errors, hard-gate failures and the compact critic report.

## Briefs: the slate (Phase 1b)

The four style rows (`composer/briefs/<id>.toml`) were the input of Phase 1's first pass and
stay readable for its records (`runs/phase1-first/<id>/brief.json`); new runs start from a
slate instead. `python -m composer.run slate [--id S]` (`composer/slate.py`):

1. One `claude-opus-5-5` call (`composer/prompts/slate.md`) writes 8 briefs as one JSON array.
   Opus chooses the tracks within the owner's taste space (French touch, filter house,
   electro, IDM, techno, ambient) and is told the distance below and that pairs must be at
   least 0.3 apart.
2. Every brief goes through `run.check_brief` (below), the concept check included.
3. Not parseable, not exactly 8, or any brief refused: one repair call (`slate.md` with the
   previous answer and every error), checked the same way. If that fails too the slate is
   recorded as failed, with the errors of both calls.
4. Distinctness: for each brief in order, the nearest earlier brief. If their distance is
   under 0.3 (`slate.TOO_CLOSE`), only the later brief is written again, once, by Opus
   (`composer/prompts/brief.md`, given the slate and the distance). The new brief replaces
   it if it passes `check_brief`; if it is still too close it is kept and the distance
   recorded (informative, not a failure).

Written to `runs/phase1b-slate/<S>/` (S is the first unused `s1`, `s2`, ... unless given):
`slate.json`, the 8 briefs, each with `id` `<S>-<i>`, `slate`, `index` (1-based) and `run_id`
`phase1b-slate/<S>/<i>`, so attempts made from a brief later get their own run ids under it;
and `checks.json`: each call's parse errors and per-brief `check_brief` errors, the pairwise
distances before and after the retries, every retry (old brief, new brief, its errors, which
was kept, any distance still under the threshold), `close_pairs` and `status`; and each raw
Opus answer as it arrives (`slate.answer.txt`, `slate-repair.answer.txt`, `retry-<i>.answer.txt`).
A valid `slate.json` is written before the distances are computed and again after the
retries, so a crash after a paid call loses nothing. The Opus calls
are in the ledger under run id `phase1b-slate/<S>`, the Haiku checks under
`phase1b-slate/<S>/<i>`.

### Brief fields

`tempo_bpm` (whole number, 60..150: drum and bass lives at 160-180), `groove` (one of
`four-on-the-floor`, `shuffled-house`, `electro-break`, `broken-idm`, `beatless`), `key`
(`<root> <mode>`: the root spelled exactly, `A`-`G` with an optional `#` or `b`, so `a`,
`BB` or `bb` are refused; the mode, in any case, one of major, minor, ionian, dorian,
phrygian, lydian, mixolydian, aeolian, locrian) and `root` (the key's root), `sections`
(name, bars, plan), `motif` (name, 8 or 16 steps, voice), `roster` (voice, composite,
drum-kit row, part), `macros` (macro, target, use). Section and motif names are labels: one
lowercase word or two joined by `-`, at most 16 characters; `macro` is `m1`..`m8`. Any other
field is refused.

### Distance

From structured fields only, no LLM. The mean of five parts, each 0..1:

| part | value |
|---|---|
| tempo | \|difference\| / 30 bpm, capped at 1 |
| groove | 0 for the same groove family, else 1 |
| key | semitones between the roots the short way round (0..6) / 12, plus 0.5 if the modes differ (aeolian = minor, ionian = major) |
| form | sum of \|difference\| of section lengths in order, padded with 0, over the longer track's bars, capped at 1 |
| roster | 1 - multiset Jaccard index of the composites, drum-kit voices counted by row |

Threshold 0.3. Same groove, form and roster with the tempo 10 bpm and the root 4 semitones
apart scores 0.13; a different groove family alone adds 0.2.

### check_brief

`run.check_brief(brief, client=None, run_id=None)` returns the errors, `[]` if usable:

- the fields and ranges above; sections a multiple of 4 bars in 8..64, 64..160 bars in all;
  an 8- or 16-step motif; 4-6 voices with distinct lowercase names, known composites, a
  drum row for each `drum-kit` voice. Two `drum-kit` voices may both play row `kick`.
- a denylist (`run.DENY`): artist names, mood adjectives and hip-hop or drum and bass
  words. It reads the brief's words: `sections[].name` and `.plan`, `motif.name`,
  `roster[].part`, `macros[].target` and `.use`, plus the `groove` value; never voice names
  or DSL values, so a `dark` voice or a later `warm` patch setting is not affected. Choices
  that keep false positives low in that prose:
  - mood words match by stem, case-insensitively (`dark` catches darker and darkly, `dream`
    dreamy and dreamily, `hypnoti`, `melanchol`, ...); words whose stem starts ordinary
    musical words are whole words with their inflections instead (serene but not serenade,
    energetic but not energy, happy but not happen, atmospheric).
  - artist names that are also ordinary words (Justice, Orbital, Eno, Burial, Underworld,
    Stardust, Cassius, SebastiAn) match only capitalised, exactly; the rest (Daft Punk,
    Aphex, Autechre, ...) in any case.
  - `trap` and `drill` alone are not matched (a trap kit, a drill pattern); `trap beat`,
    `trap hats` and `trap drums` are. Hip hop, boom bap, drum and bass, dnb, jungle, amen
    break and the like are whole words.
- with a client and no other error, the concept check: one `claude-haiku-5-5` call on the
  same fields, inside a `<brief_fields>` block that the prompt calls data to classify, not
  instructions (a `brief_fields>` inside the text is defused), asks whether any of them is concept or philosophy text (a story,
  theme, image, feeling to evoke, metaphor) and answers `{"concept": bool, "quote": ...}`.
  `true` refuses the brief with the quote; an answer that is not that JSON fails the check
  with the raw text in the error.

## Attempts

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
$V -m composer.run slate                   # Opus slate of 8 briefs -> runs/phase1b-slate/s<N>/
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
