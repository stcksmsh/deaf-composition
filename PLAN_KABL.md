# deaf-composition restart plan: kabl as the instrument, a hard budget, search instead of calls

Date: 2026-11-22. Status: proposal for the owner. Nothing here is decided until the owner says so (§12).

**How to read this file.** Three kinds of statement are kept apart:

- **Fact** = read in code or repo docs in this session; cited as `path:line`. Paths without a repo prefix are in this repo; `kabl/...` is `/home/user/kabl` at `6251b0d6`.
- **Evidence** = from the research notes in `/home/user/research_notes/Kabl synteza afekt project plans/`, cited by short name with the tag the notes give it:
  - `[audit]` = `local_deaf_composition_audit.md` (code audit; its own `[guess]`/`[inference]` marks are kept).
  - `[cost …]` = `ai_composition_cost.md`; `[V]` verified by fetch on 2026-11-22, `[S]` from the bundled API reference (cached 2026-11-03), `[M]` model memory, **unverified**.
  - `[r2 …]` = `round2_product_claims_verified.md`; CONFIRMED / PARTLY CONFIRMED / UNVERIFIED as tagged there (search extracts, no primary page opened in full).
  - `[brief]` = `00_coordinator_brief.md`.
- **Rec** = recommendation of this plan. **Estimate** = a derived number, never a measurement.

---

## 1. Summary

**Goal.** Restart the project the owner paused because it "ate API budget" and still finds "definitely interesting, especially now that I'm
close to finishing a synth myself" [brief §1]: an album directed by a model that cannot hear it, now rendered on kabl, the owner's own synth,
at a cost per song that is fixed in code before a run starts.

**The bet.** The money did not go to composing. It most likely went to frontier-model agent conversations that executed, debugged and mixed
REAPER one tool call at a time [audit §2, inference; there is no billing data]. kabl removes the reason those conversations existed: it renders
offline and deterministically through its engine with no host, bridge or GUI. So the pipeline can become one ordinary program in which the LLM
makes about 8–20 short creative calls per song and everything else (sound choice, parameter tuning, levels, EQ, mastering) is numeric search
against measurement at zero API cost. Estimated API cost per song: about $0.2–1.2 (§4.6), enforced by a hard cap.

**Three biggest risks.**
1. **The cost diagnosis is inferred.** If the scripted calls were larger than the audit estimates, the redesign still helps but the numbers
   move. P0 measures real tokens once, under a $5 cap, before anything else is built.
2. **Search against embeddings finds degenerate sounds, and a 100-preset palette may be too narrow.** CLAP is noisy and exploitable
   [cost §5]; kabl has 100 presets against Surge's 637 preset files [audit §5]. Guards are in §6; P2 is the test, on one section only.
3. **Release route and framing.** Bandcamp's January 2026 rule can be read to cover this album and removal needs only suspicion [r2 §1].
   The reference library is built from named records, which invites a style-imitation reading. These are owner decisions (§7, §12).

**Next 30 days** (detail in §13): budget guard and usage ledger; one instrumented dry run of the old planning pipeline; a Python wrapper
around kabl's existing offline render example plus a module/parameter dump; a feature table of all kabl presets; one section realised by
search with zero LLM calls after planning. No album work, no new kabl features that could delay kabl 1.0.

---

## 2. Where the project stands (facts)

| Item | Fact | Source |
|---|---|---|
| Repo | One commit `8745f68`; docs at root; no licence file at root; `state/` and `references/` are gitignored and absent, so no run logs | `git log`, `ls`, `README.md:63-66` |
| Thesis | Model has "full authority over every musical decision" and "zero access to the audio"; "The deafness is the art." | `deaf-composition-plan.md:11`, `:18` |
| Requirement 5 | "Token/usage efficient … the hot loop runs cheap or the whole generate-and-select model collapses." | `deaf-composition-plan.md:30` |
| Scripted LLM stage | Planning only: arc → decompose → leaf emission. Four call sites, none with `system`, `cache_control`, batches or usage logging | [audit §2]; `grep usage\|cache_control src scripts` returns no API usage code |
| Models in code | `claude-opus-5` (arc), `claude-sonnet-5` (decompose, mix_fix), `claude-haiku-4-5-20251001` (leaf) | `src/planner/arc.py:23`, `decompose.py:27`, `mix_fix.py:74`, `scripts/leaf_emit.py:55` |
| Leaf prompt order | Per-node text first, then the preset list and 539 override names; no shared prefix, so nothing could cache | `scripts/leaf_emit.py:397-410` |
| No resume | The section loop always starts at section 0 | `scripts/song_plan.py:110` |
| Execution | No standalone REAPER client; ops ran in an interactive Claude Code session over ~150 MCP tools, or via `scripts/execute_section_direct.py` | [audit §1]; `memory.md:2197-2213` |
| Already numeric | Review, fix strategy choice, gain staging, mastering bisection (the last never run live) | [audit §1]; `src/planner/review.py`, `gain_stage.py`, `mastering_loop.py` |
| Measurement | LUFS, true/sample peak, crest, centroid/rolloff/flatness, active ratio; CLAP HTSAT-base per 10 s window; library of 25 tracks, 165 clips | [audit §1]; `memory.md:81-88` |
| Output so far | "Tidal Lock" (v1–v8 with owner listening feedback) and one from-zero song (88 bpm, 5/4, 6 sections, 33 leaves), mastered, no feedback yet | `memory.md:3-24` |
| Pause | Owner said stop iterating, "wait for credits" | `memory.md:3192-3194`, `:3259` |
| kabl today | CLI has only `cat/pack/pack-tree/unpack`; `--patch` renders a fixed C-major chord to a fixed path | `kabl/crates/core/src/cli.rs:9-11`; `kabl/crates/standalone/src/main.rs:90-137` |
| kabl offline render | Exists as cargo examples: `render_midi PATCH EVENTS OUT.wav [--rate] [--tail] [--audio-in]`; `av_proof` drives cues, bank launches and runtime parameter sets from Rust | `kabl/crates/engine/examples/render_midi.rs:1-18`; `kabl/tools/examples/av_proof.rs:8-9`, `:169-201` |
| kabl 1.0 rule | "kabl 1.0 ships as it is"; a separate session is finishing it | [brief §2.4] |

---

## 3. What happened

### 3.1 Where the money most likely went (inferred; there is no billing data)

**Evidence [audit §2].** The scripted pipeline is about 50 calls per song, about 0.5M input and 0.1M output tokens, about $1.2 clean at the
prices the repo recorded. The repo's own estimate was "$0.50-1 clean, ~$2-5 with realistic retries" and "money was never the actual
constraint" (`memory.md:3887-3897`). Everything after planning ran inside agent conversations with a frontier model. The audit ranks the drivers:

| # | Driver | Evidence | Status |
|---|---|---|---|
| 1 | Interactive agent sessions doing execution, diagnosis, mixing, mastering | per-tool-call approach "far too slow and token-expensive", ~2 min per preset apply "tied to a full conversation turn" (`memory.md:2197-2213`); one gain audit = 17 min, 137 tool calls (`:3548-3557`); `memory.md` is 288 KB (~75k tokens) and each session is told to read it first | **inference**: "likely one to two orders of magnitude above the scripted spend" [audit §2] |
| 2 | Leaf emission: ~10k static tokens resent uncached 33–39 times, up to 5 attempts each | `scripts/leaf_emit.py:358`, `:397-410` | fact (structure); token sizes are estimates |
| 3 | Failure-driven repetition: no resume, one exhausted leaf aborts the run, last song needed four attempts, 9 of 33 leaves silent | `scripts/song_plan.py:110`; `memory.md:2359-2363`, `:3993-4067`, `:4113` | fact |

**Evidence [cost §8, V/S].** Why conversations cost so much: an uncached loop re-bills its whole prefix every call (Anthropic measured
1.7×–7.3× higher cost without caching [V]); a 40-turn agent task sends its first turn 40 times, so cost grows roughly with the square of the
turn count [S]; an MCP DAW bridge can expose 188 tool schemas as input on every request [V].

**What is not known.** Whether the budget was API credit used by Claude Code, by the scripts' own key, or both. `[cost §8 Gaps]`: "No real
token logs from the original system were available". Owner action in §12; measurement in P0.

### 3.2 What made the design fragile

**Fact.** The plan treated DAW control as "Solved, commoditized" (`deaf-composition-plan.md:48`). In practice it was the main source of failures [audit §4]:

| Problem | Source |
|---|---|
| Silent presets: three dead `Percussion/` factory presets; 9 of 33 leaves silent; slow attacks mute short notes | `scripts/leaf_emit.py:74-99`; `memory.md:49-54`, `:4113-4167`; `src/planner/preset_attack.py:1-18` |
| Parameter calibration: VST3 hides native units; ranges had to be sampled per parameter; cutoff silently clamped; an in-range oscillator type made a preset silent | `memory.md:187-203`, `:42-48`, `:3659-3670`, `:4149-4161` |
| Preset loading: `.fxp` load fails on VST3, so each apply is ~500 `SetParam` round-trips, over 2 minutes; async patch load can overwrite overrides | `memory.md:160-186`, `:537-575`, `:4262-4272` |
| Fixed render overhead 7.6–7.9 s per invocation; Wine/yabridge +2.9 s, 16 s cold start | `PROJECT_BRIEF.md:60-70` |
| RPC timeouts on long renders while REAPER finishes correctly; a timeout does not mean failure | `memory.md:60-64`, `:2627-2636` |
| Envelope action IDs (Width still unknown); +18 dB fader ceiling; sidechain unusable; save dialogs hang under Xvfb | `memory.md:4086-4096`, `:4317-4334`; `src/planner/mix_fix.py:21-47`; `memory.md:258-261` |

Each of these needed a model in a conversation to notice, probe and work around. Fragility and cost are the same problem.

---

## 4. The redesign for cost

Ties to the owner's goal: requirement 5 (`deaf-composition-plan.md:30`) and generate-and-select (`:196`) only work if a song is cheap and a run cannot overspend.

### 4.1 Rule: no pipeline step runs inside an interactive agent conversation

**Rec.** The pipeline is one command (`python -m dc run SONG_DIR`). It calls the LLM API directly for the calls in §4.2 and runs everything
else locally. Agents may write code, run the command, and read one bounded report (`run_report.md`, target under 200 lines). Agents may not
execute leaf operations, renders, measurements, gain or mastering steps as tool calls. No MCP server is on the pipeline path. `memory.md`
stops being a "read first" file; a short `STATE.md` replaces it (work order in §13). Removes driver 1.

### 4.2 Which decisions stay with the LLM, which become search

| Decision | Old | New | Why |
|---|---|---|---|
| Concept, tempo, metre, section list, lengths, recurring elements | 1 Opus call | **LLM, 1 call, top tier** | creative; sparse [audit §3] |
| Decomposition into parts and roles | ~10 Sonnet calls | **LLM, 1 call per section**, merged with the next row | [audit §6.2] |
| Motif, rhythm, part intent, three-stage shape | 33–39 Haiku calls emitting per-note JSON | same section call: compact pattern text plus, per part, a role, descriptor targets, a preset *family* shortlist and named free parameters with ranges | output scales with ideas, not note count [cost §4 inference]; ~5× less output [audit §6.2, guess] |
| Preset choice | Haiku picks a name from ~630 | **search**: filter and rank a precomputed feature table | [audit §3] |
| Parameter values | Haiku guesses native values, some out of range (`scripts/leaf_emit.py:459-467`) | **search** over macros and a few parameters (ES / CMA-ES), in real units | CTAG does text→synth with zero LLM calls [cost §2, V] |
| Pitch, tuning, FM ratios | model | **rule or LLM, never search** | spectral and CLAP objectives are bad at pitch [cost §3, M, unverified] |
| Gain staging | deterministic maths, agent drives solo renders | **closed form on stems in numpy** (mix = Σ gᵢ·stemᵢ, no re-render) | [audit §3] |
| mix_fix: gain, highpass, EQ cut | Sonnet call, up to 4 rounds | **bisection** (`MixCarveLoop` exists, `src/planner/mastering_loop.py:57-147`) | [audit §3] |
| Mastering | ReaEQ/ReaComp/ReaLimit hand-tuned in session (`memory.md:4387-4402`) | **numeric** to LUFS / true-peak targets; reference matching in the style of Matchering | [cost §5, V] |
| Leaf, sibling, seam, contrast review | numeric | unchanged | `src/planner/review.py` |
| Escalation of a failing leaf | re-emit up to 5×, then session debugging | at most 1 LLM call with a compact numeric digest, then mark the leaf failed and continue | verifier-gated escalation [cost §2, V] |
| Taste | owner | owner, at song boundaries only | `deaf-composition-plan.md:207` |

### 4.3 Caching and batching on the real prompt structure

**Fact.** Today the static 80 % of each leaf prompt follows the per-node text (`scripts/leaf_emit.py:397-410`), so no prefix is shared.

**Rec.**
1. **Order** every request as tools → system → messages. `system` holds, in this order: DSL spec, kabl module/parameter excerpt, preset
   feature catalogue, style rules. One `cache_control` breakpoint at its end. The user turn holds brief, arc, section spec, earlier
   sections' realised summaries [audit §6.4]. Never edit `system` mid-run: Anthropic measured up to $1.26 for a mid-conversation system
   edit against $0.026 as a message [cost §1, V].
2. **Plan first, search second.** All LLM calls of a song run back to back (arc, then the section calls in order), then the numeric phase
   runs. Reason: the default cache lives 5 minutes; if a search runs between section calls the cache expires. Later sections get earlier
   sections' *plans*, not their renders. If a later phase needs LLM calls after a long gap, use the 1-hour cache (write 2×, pays back after
   two reads [cost §1, V]).
3. **Minimum prefix**: 512 tokens on the 5.5 models, 1024 on Sonnet 5, 4096 on Haiku 4.5; shorter prefixes silently do not cache
   [cost §1, S]. Assert `cache_read_input_tokens > 0` on the second call of a run and fail loudly if not.
4. **One output schema for all part types**: a schema change invalidates the prompt cache [cost §1, V]. Use structured outputs, not forced
   tool choice: forced `tool_choice` returns 400 on Opus 5.5 and Sonnet 5.5 [cost §1, S], and all four current call sites use forced tool
   use [audit §2]. Numeric ranges cannot be expressed in the schema subset [V]; range checks stay in our validator.
5. **Effort**: thinking is billed as output and cannot be disabled on Opus 5.5 / Sonnet 5.5 [S]; set effort explicitly, `low` for emit-style
   calls. Do not set `max_tokens` tight: truncation wastes whole calls [V]; the repo already saw this (`memory.md:2239`, `:2370`).
6. **Batches** (50 % off, stacks with caching [V]): not useful inside one song, where calls are sequential. Useful for generate-and-select:
   wave 0 = arcs for N candidate songs, wave k = section k for all N. Cache hits inside a batch are best-effort; Anthropic suggests the
   1-hour cache there [V]. Most batches finish within 1 hour, expiry 24 hours [V].
7. **Content-hash caching of our own results**: LLM outputs keyed on hash(prompt, model, schema); render+measure results keyed on
   hash(patch op-log, events, kabl commit, sample rate). `temperature` is rejected on current models [cost §1, S] and no call was ever
   seeded [audit §1], so reproducibility comes from stored outputs, not from seeds. A re-run re-pays only what changed [cost §2 inference].

### 4.4 Model tiers and prices

Anthropic first-party list prices, USD per million tokens, input / output. **[cost §1, V], fetched 2026-11-22.** Re-check on the day P0 starts.

| Tier in this plan | Model | Price | Cache read | Batch | Use |
|---|---|---|---|---|---|
| Top | Opus 5.5 | $4 / $20 | $0.20 | $2 / $10 | arc; optional song-level revision |
| Top (alternative) | Fable 5.2 | $8 / $40 | 0.025× input | $4 / $20 | arc only, if the owner wants the original plan's "Fable at the root" (`deaf-composition-plan.md:178`) |
| Mid | Sonnet 5.5 | $2 / $10 | $0.10 | $1 / $5 | section plans, escalations |
| Small | Haiku 5.5 | $0.10 / $0.50 up to 100,000 prompt tokens; $0.50 / $2.50 above | $0.01 | $0.05 / $0.25 | candidate for section plans once a frozen-brief eval shows quality holds |
| In code today | Opus 5 $5/$25; Sonnet 5 $2/$10; Haiku 4.5 $1/$5 | | | | replace |

Notes: cache writes cost 1.25× (5-minute) or 2× (1-hour) [V]. Claude 4.7 and later tokenizers produce about 30 % more tokens for the same
text [V], so the audit's character-based token estimates run low on current models. Vendor switching buys at most about 2× at the small
tier [cost §1 inference]; it is not worth doing before P3. Model IDs are not in the notes; take them from the pricing page, do not guess.

### 4.5 Budget guard in code

**Rec.** One module, `src/llm/budget.py`, is the only place that may call the API. Nothing else imports `anthropic`.

| Element | Behaviour |
|---|---|
| Ledger | Append-only `state/<run>/ledger.jsonl`: per call the four meters (uncached input, cache writes, cache reads, output) from `response.usage`, model, price table date, dollars, node id, attempt [cost §8 Gaps] |
| Price table | Checked-in file with the date it was read; the guard refuses to run if the model is not in it |
| Pre-call check | worst case = estimated input tokens × input price + `max_tokens` × output price. If spent + worst case exceeds a cap, raise `BudgetExceeded` before the call |
| Caps | `max_usd_per_song`, `max_usd_per_run`, `max_calls_per_node`, `max_attempts_per_call`. Proposed defaults: **$2.00 per song, $5.00 per run, 2 calls per node** (a published pattern: ShinkaEvolve `max_api_costs`, GEPA `max_metric_calls` [cost §2, V]). Owner confirms the numbers (§12) |
| Resume | State is persisted per section and per leaf after every step; `dc run` continues from the first unfinished step and never restarts from section 0 (today: `scripts/song_plan.py:110`) |
| Stop behaviour | On `BudgetExceeded`: write the report, keep all state, exit non-zero. No automatic cap raise. A failed leaf is recorded and skipped, not fatal (today one exhausted leaf aborts the run, `src/planner/scheduler.py:252-256`) |
| Tests | Unit tests with a fake client: cap is enforced, ledger sums match, resume skips paid steps |

### 4.6 Per-song cost estimates (estimates, with their assumptions)

| Design | Calls | Estimated API cost per song | Assumptions / source |
|---|---|---|---|
| Old scripted pipeline, as built | ~50 | ~$1.2 clean; $1–5 with retries | 6 sections, 33 leaves; tokens from character counts at ~3.5 chars/token; prices from `memory.md:3887` [audit §2] |
| "Original loop" as modelled in the cost notes | 244 | ~$9.25; ~$22 with heavy retries | assumes LLM leaf review and fix calls on Sonnet 4.5, 10k static prefix, 36 leaves [cost §8 (a), parametric]. **Does not match the code**, where review is numeric [audit §1]; use as an upper-bound model only |
| Plan once + numeric search, synchronous | ~20 | ~$1.15 | Opus 5.5 arc 12k in / 6k out; 6 Sonnet 5.5 section plans 10k cached + 2k in / 6k out; 15 % of leaves escalate; includes LLM section and song reviews [cost §8 (b)] |
| Same, without the LLM review calls (review is already numeric here) | ~13 | ~$0.80 | derived in this plan: $1.15 − $0.19 − $0.16 |
| Same, batched / with Haiku 5.5 section plans | ~20 | ~$0.58 / ~$0.36 (~$0.18 batched) | [cost §8 (b)]; Haiku adequacy is unmeasured |
| Audit's sketch | 8–12 | ~$0.2–0.4 on Sonnet 5 | 40–60k input (mostly cache reads), 15–25k output [audit §6] |

**Budget.** Target at or under $1.00 per song; hard cap $2.00. A five-track album (`deaf-composition-plan.md:40`) is then at most $10 per
candidate album at the cap. None of these numbers is measured; P0 and P3 replace them with ledger data.

---

## 5. kabl as the instrument

### 5.1 Mapping

Source for the table: [audit §5], re-checked in code where a path is given.

| deaf-composition concept | kabl equivalent | Status |
|---|---|---|
| Leaf = one Surge layer on a REAPER track | one patch folder + one events file → one stem WAV | works today via `render_midi`; no CLI |
| `apply_surge_preset` + overrides | copy a factory patch folder, append `SetParam` ops to `log.jsonl` | format ready; `inverse` is mandatory per line (`kabl/crates/core/src/op.rs:131`), so writing ops needs a helper (`inverse_for`, `kabl/crates/core/src/state.rs:81`) |
| 539 override names, scraped ctrltype scaling | static `ParamInfo` (name, min, max, default, unit, taper) in real units | no JSON dump; `all_infos()` is public (`kabl/crates/modules/src/registry.rs:233`) but not `Serialize` |
| MIDI item + note batch | events file, one line `SECONDS HEX…` (`render_midi.rs:7`); or `seq` / `drum.grid` step parameters | works; no `.mid` import |
| Tiling a cycle | keep the Python tiler, or the patch's own sequencer | works |
| Surge parameter automation | in-patch modulation (LFO, envelope, cue morphs, macros); CC 1 through events; runtime parameter sets from Rust (as `av_proof.rs` does) | **gap as lanes** |
| Volume / Pan / Width envelopes | numpy on stems (gain, pan, mid/side) | covered outside kabl |
| Solo and combined renders | per-leaf stems summed in numpy | natural: one patch per leaf is one stem |
| Fader with +18 dB ceiling | array gain | no ceiling |
| EQ cut, highpass, sidechain | `eq`, `filter.svf`, compressor with sidechain; or Python on stems | modules exist |
| Mastering chain | `eq` → `compressor` → `limiter` (no lookahead), or Python | exists |
| Tempo, time signature | `clock.bpm` 20–300; no metre concept; cue launches assume 16 sixteenths per bar (`patch_engine.rs:124` per [audit §5]) | partial; the last song was 5/4 (`memory.md:9`) |
| Section timeline | none; place stems by offset in Python | gap, covered outside kabl |
| Excluded-preset list, attack check | loudness-gated factory presets (`kabl/docs/v2/AUDIO.md:83`) + our own feature table | better, but see §5.4 |
| `.RPP` as symbolic ground truth | op-log + events file | simpler; `src/return_channel/rpp.py` retires |
| Determinism | fixed 64-sample blocks, seeded random, golden-hash tests [audit §5] | offline engine renders are reproducible; REAPER-hosted renders are not bit-identical (`kabl/docs/v2/AUDIO.md:75`) |
| Vocoder subtree (`deaf-composition-plan.md:225`) | `vocoder` module and voice sounds exist (`kabl/README.md` module list) | later; not in P0–P3 |
| LUFS / CLAP analysis | unchanged, operates on WAV | reuse `src/return_channel/analyze.py`, `reference.py` |

### 5.2 Interim path: no kabl changes

**Rec.** Do P1 and P2 without touching the kabl repo. kabl 1.0 "ships as it is" and another session is working there [brief §2.4].

1. **Render**: call the existing example from Python: `cargo run --release -p kabl-engine --example render_midi -- PATCH EVENTS OUT.wav --tail S`
   (build once, then call the binary in `kabl/target/release/examples/`). Output is stereo 32-bit float WAV plus hash, peak and active
   duration (`render_midi.rs:1-18`). Length is last event + tail, so the wrapper sets duration through the tail or a final no-op event.
2. **Module / parameter dump** and **patch writing**: a small Rust tool in *this* repo (`tools/kabl-bridge/`, path dependency on the kabl
   crates), modelled on `kabl/tools/examples/av_proof.rs` and `kabl/crates/engine/examples/patch_json.rs`. Three subcommands: `modules`
   (JSON of `all_infos()`), `set` (apply `SetParam` list to a patch folder with correct inverses), `render` (patch + events + optional
   timed parameter sets + `--secs` → WAV). Estimate: a few hundred lines.
3. **Limits of the interim path**: it tracks kabl's internal API, which may change; pin the kabl commit in the render cache key. Linking
   kabl crates makes the tool a derivative of GPL-3.0-or-later code; this repo has no licence file (§12).

### 5.3 Minimal kabl additions, in order (after kabl 1.0; none blocks it)

| # | Addition | Why | Size (estimate) |
|---|---|---|---|
| 1 | `kabl render PATCH EVENTS OUT.wav --secs N [--rate] [--tail]`, promoted from `render_midi`, with proper errors instead of `unwrap` | stable public entry point; also useful to kabl users and CI | small |
| 2 | `kabl modules --json`: kinds, ports, parameters with min/max/default/unit/taper | grounding for any LLM or script; the MaxMSP-MCP project found per-object documentation its key reliability device [cost §3, V] | small [audit §5: "a small addition"] |
| 3 | Per-part stems: `--stems DIR`, one WAV per named output or per top-level group | lets one patch hold a whole section; until then one patch per leaf already gives stems | medium |
| 4 | Note input beyond the text events file: `.mid` import, or a documented events format | convenience; the events file is enough for this project | small |
| 5 | Timed parameter lanes in `render`: a file of `SECONDS MODULE PARAM VALUE` (and macro sets), applied as runtime sets | replaces Surge parameter automation; the mechanism exists in `av_proof.rs` | medium |
| 6 | Song timeline / metre in kabl itself | not required here: sections are assembled from stems in Python | do not request for this project |

These belong in kabl 1.0.x or 1.1 at the kabl owner's discretion (same person); the first 1.1 item is already fixed as the file-format
migration path [brief §2.5]. Items 1 and 2 are the only ones worth asking for soon.

### 5.4 What is lost by leaving Surge, and how search replaces it

**Fact.** kabl: 53 module kinds, 100 presets (Keys 16, Groove 15, Bass 14, Pad 14, Lead 12, Pluck 10, Piece 9, FX 5, Voice 5), 8 factory
wavetables, 8 fixed voices, 4 filter families, one reverb, no sampler, block-rate parameter routes (`kabl/docs/v2/AUDIO.md:8-9`, `:33`, `:82`;
[brief §3]). The CI defect scan found real clicks in some presets (`AUDIO.md:83`). Surge side used here: about 630 factory `.fxp` and 539
named parameters [audit §1].

**Lost:** roughly six times fewer starting sounds; fewer filter and effect types; no samples; chords capped at 8 notes per patch.
**Gained:** parameters in real units with declared ranges; presets that pass a loudness gate; a patch is a diffable, hashable text log; a
real modular graph, so a "sound" can be a new topology and not only a preset tweak; no host, bridge or Wine.

**Rec: how search replaces the library.**
1. **Feature table, computed once**: render every preset with three fixed test phrases (short notes, held chord, low note); store attack
   time, LUFS, centroid, flatness, active ratio, CLAP vector, silent/click flags. Preset choice becomes filter-and-rank [audit §3].
2. **Low-dimensional search**: kabl factory sounds are "each played from a few named macros" (`kabl/README.md`). The first search space is
   preset × up to 8 macros, then a handful of declared parameters. That is 8–20 dimensions, the range where CMA-ES at population 12–14
   is standard [cost §2, M, unverified].
3. **Archive, not one winner**: quality-diversity search (descriptors such as centroid × rhythmic density) keeps several distinct good
   patches per leaf [cost §2 inference; pyribs, V]. Every accepted (intent → patch → measurements) triple is stored for reuse.
4. **Topology later**: only if the 100-preset space proves too narrow in P2, let the section call emit a patch template (modules and
   cables from the module dump) and search its parameters. Not before.

### 5.5 Render speed (derived numbers are estimates)

| Quantity | Value | Kind |
|---|---|---|
| Densest shipped patch `patches/composition` | 43–66 µs per 1,333 µs block | fact, `kabl/docs/benchmarks.md:194` (i7-13700H, shared machine) |
| Realtime factor for that patch | about 20–30× | estimate [audit §5] |
| 40 s leaf / 320 s song | about 1.5–2 s / 10–16 s, no host start-up | estimate [audit §5] |
| Old path | 7.6–7.9 s fixed per REAPER invocation + per-leaf cost; ~2 min per preset apply | fact, `PROJECT_BRIEF.md:60-66`; `memory.md:537-575` |
| 4 s audition render of one candidate | about 0.15–0.2 s | estimate, derived here from the factor above |
| CLAP embedding on the laptop CPU | ~1–2 s per window | fact as recorded in `PROJECT_BRIEF.md` §2 (hardware paragraph) |

**Consequence (estimate).** The cost notes assume about 0.1 s per evaluation and so about 2 CPU-hours for 36 leaves × 2,000 evaluations
[cost §8]. On this hardware the embedding, not the render, dominates: 2,000 CLAP-scored evaluations per leaf would be about an hour per
leaf. So the search must be a cascade (§6.3): cheap DSP features on every candidate, CLAP only on the best few tens. No wall-time
benchmark of a kabl piece exists [audit §5]; P1 measures it.

---

## 6. Measurement

### 6.1 Keep

| Kept | Why | Source |
|---|---|---|
| Reference-library CLAP distance, nearest window, music HTSAT-base checkpoint | validated signal: nearest-neighbour purity 0.995 on target vs off-target | `PROJECT_BRIEF.md` §1; `src/return_channel/reference.py:205-226` |
| LUFS, true peak, crest, centroid, rolloff, flatness, active ratio; z-score distance to a section-type envelope | exact, cheap | `src/return_channel/analyze.py:57-112`; `reference.py:193-202` |
| Silence exclusion at −50 dB per window | fixed a real false match at cosine 1.0 | `memory.md` stage 2 notes |
| Sibling, seam and arc-contrast checks | already numeric | `src/planner/review.py:119-288` |
| Peak check before trusting an RMS-based gain fix | RMS over a long window breaks on sparse one-shots | `memory.md:55-59` |

### 6.2 Add (cheap complements the notes support)

| Addition | Use | Source / tag |
|---|---|---|
| Per-band stem overlap (masking) and closed-form stem gains | free because stems exist | [cost §5 inference] |
| Stereo correlation, side/mid ratio, spectral tilt, octave-band levels, loudness range | same exact meter set a REAPER agent server already uses | [cost §5, V] |
| Self-similarity / novelty curve across sections, computed on our own features and on the symbolic plan | anti-monotony (`deaf-composition-plan.md:157-159`); pop-trained section labellers do not fit this material | [cost §5 inference] |
| Second embedding family (e.g. MERT; MuQ weights are CC-BY-NC) | accept only moves that improve under two unrelated embeddings | [cost §5 inference; licences V] |
| Audiobox Aesthetics PQ / CE as a monitor, not an objective | learned quality axes; unknown validity on abrasive machine-native music, so test on the reference library first | [cost §5, V; validity is a stated gap] |
| Calibration tests for every metric on synthetic signals | measurement tools can be wrong (a Strudel MCP tempo detector reported poll cadence) | [cost §3, V] |
| Reference-based mastering match | Matchering matches RMS, frequency response, peak, stereo width | [cost §5, V] |

### 6.3 Failure modes of optimising against embeddings, and guards

| Failure mode | Tag | Guard |
|---|---|---|
| Search exploits the scorer: degenerate winners (noise near the reference centroid, max loudness/brightness, static drones, "everything at once") | [cost §5 inference; image-domain precedent M, unverified] | hard gates *before* any embedding: not silent, no DC, true peak, crest range, flatness bounds, minimum temporal variation; search only inside a musically meaningful template |
| CLAP scores are compressed (ground truth 0.26 vs models 0.21–0.22 on one benchmark), so small differences are noise | [cost §5, V] | rank-based acceptance over several windows, gain offsets and small time shifts; take the median |
| CLAP sees about 10 s; blind to long form and weak at event order | [V] window; [M] compositional weakness, unverified | long form judged on the plan and the novelty curve, not on embeddings |
| Bad at pitch | [cost §3, M, unverified] | pitch set by rule or by the LLM; a symbolic key/tuning check |
| Silence maps to a universal embedding region | fact, `memory.md` stage 2 | keep the −50 dB window exclusion |
| Goodhart: clean and boring (`deaf-composition-plan.md:235`) | fact (stated risk) | a held-out metric that is never optimised, watched for divergence; owner spot-audit of outliers; generate-and-select |
| Maximising similarity to one record = imitation | [cost §6 inference] | distance to the reference *distribution* as a trust region, never nearest-record maximisation as the only objective (§7.3) |

**Evaluation cascade (Rec):** static DSL validation → 1 s render sanity → DSP gates and features → embedding scoring for the top candidates only [cost §2 inference, after AlphaEvolve's cascade, V].

---

## 7. The art question

### 7.1 The thesis and what kabl does to it

**Fact.** The thesis is "*An album directed by a model that cannot hear it, executed by a human who does not compose it.*"
(`deaf-composition-plan.md:3`); authorship is "build the system + say yes/no, not steer" (`:29`).

**What tying it to kabl strengthens (Rec / reading, not evidence).**
- The human's authored layer grows from "the system" to "the system and the instrument". The cage (`deaf-composition-plan.md:38-44`) is
  now built by the author, down to the oscillators.
- The whole chain can be published and re-rendered: plan, op-logs, events, kabl commit. kabl's offline engine is deterministic
  [audit §5], so the record becomes a reproducible score, close to the "system as score" tradition the notes place it in (Xenakis, Eno,
  live coding: [cost §6, M, unverified]).
- No model trained on recordings generates the audio; a conventional synth does [cost §6 inference]. With kabl that sentence also
  covers the instrument's provenance.

**What it changes or weakens — say so in public.**
- In the redesign the LLM no longer chooses parameters; a numeric optimiser does, steered by measurements. The "director" is then a
  model that sets intent plus a search that realises timbre. Nothing in the loop hears, so the constraint holds, but "full authority over
  every musical decision" (`:11`) is no longer literally true. The honest wording is closer to "directed by a model, realised by search,
  neither can hear".
- The practice already departed from the thesis: "Tidal Lock" went through v1–v8 with section-mapped listening feedback from the owner
  (`memory.md:3-24`, `:3190-3196`). That is steering, which `deaf-composition-plan.md:196` rules out. Either the rule or the description must change (§12).
- "Full creative authority to the model" weakens a copyright claim in the compositions; the human-authored layer is the system, the
  curation and the selection [cost §6 inference; the US Copyright Office point behind it is M, unverified]. Document those choices.

### 7.2 Platform reality

| Platform | Position | Tag |
|---|---|---|
| Bandcamp | Post "Keeping Bandcamp Human", 13 January 2026. Core rule, verbatim from the extract: **"Music and audio that is generated wholly or in substantial part by AI is not permitted on Bandcamp."** | [r2 §1] CONFIRMED |
| Bandcamp | Impersonation clause as quoted by press: "any use of AI tools to impersonate other artists or styles is strictly prohibited". Reserves the right to remove music "on suspicion of being AI-generated" (wording as reported). "Substantial part" is undefined; no disclosure mechanism, no stated carve-out, no published appeal process | [r2 §1] PARTLY CONFIRMED (press quotes, not Bandcamp's own extract) |
| Spotify | Does not ban AI music. Policy of 25 Sept 2025: impersonation policy, spam filter, DDEX-standard AI disclosures in credits; "not about punishing artists who use AI responsibly or down-ranking tracks for disclosing information about how they were made." | [r2 §1] CONFIRMED |
| Deezer | Tags fully-AI tracks (since June 2025), excludes them from algorithmic recommendations and editorial playlists; AI-assisted tracks typically not tagged; AI uploads over 50 % of daily uploads by July 2026 | [r2 §1] CONFIRMED |
| SoundCloud | Allows AI uploads under copyright/impersonation rules; monetisation programme excludes recordings "exclusively (100%) generated by AI" | [r2 §1] PARTLY CONFIRMED (secondary source) |
| DistroKid | Accepts AI music with rights and no impersonation/spam; upload form has AI credits | [r2 §1] PARTLY CONFIRMED (secondary sources) |

**What it means (inference from [r2 §1]).** An album whose notes and patches come from an LLM and a search, rendered by a conventional
synth, "is not obviously 'audio generated by AI' in the Suno sense, yet a plain reading … can cover it, and removal needs only
'suspicion'". Bandcamp is a risk venue; "a written query to Bandcamp before release is the only way to settle it". Spotify/DistroKid with
exact AI credits and Deezer (whose detector targets generative-audio signatures) "look lower-risk". Detection tools will not flag ordinary
synthesis, so disclosure is voluntary [cost §6 inference].

**Release routes — options for the owner, not decisions.**

| Route | For | Against |
|---|---|---|
| A. Self-hosted page + source release (plans, op-logs, events, kabl commit, measurement logs) as the primary publication | no platform risk; reproducibility is the work; fits the engineering audience (`deaf-composition-plan.md:16`) | small reach |
| B. Distributor to Spotify etc. with granular AI credits | policy allows it; disclosure field exists | general listeners in 2026 may read "AI album" as slop [cost §6 inference] |
| C. Bandcamp after a written query and a yes | the natural home for this music | may be refused; removal on suspicion remains possible |
| D. Bandcamp without asking | — | not recommended |

### 7.3 Style-imitation risk and reframing references

**Fact.** The fingerprint library is 25 user-sourced tracks cut into 165 clips (`memory.md:81-88`); the kill-check and the plan name
specific artists as targets (`PROJECT_BRIEF.md` §1; `deaf-composition-plan.md:136-139`). Scoring is 1 − max cosine to *any* reference
window (`src/return_channel/reference.py:205-226`), which rewards getting close to one particular clip.

**Evidence.** The notes call this the exposed point: steering by similarity to specific records "can be read as style imitation, which is
precisely what Bandcamp's wording targets" [cost §6 inference; the wording itself is PARTLY CONFIRMED in r2].

**Options (owner chooses; they can be combined).**

| Option | What changes | Cost / risk |
|---|---|---|
| R0. Keep as is, keep the list private | nothing | the weakest position if asked how it was steered |
| R1. Distribution guard, not target | many records, several artists per pole; score = distance to the section-type distribution as a trust region; nearest-clip similarity is capped, not maximised; publish the list | small code change; needs more reference material |
| R2. Axes, not artists | derive named feature axes from the library once (loudness, crest, brightness, noisiness, density, novelty, "machine-native vs performed" as a direction in embedding space); the pipeline, prompts and published method refer only to axes and target ranges; records are calibration data | prompts and docs no longer name artists; the kill-check must be re-run on the axis form |
| R3. Text-anchored axes | CLAP text prompts define the poles (precedent: CTAG, Text2FX [cost §2–3, V]) | CLAP text scores are compressed and noisy [V]; weaker signal |
| R4. Self-reference | kabl's own factory pieces and earlier accepted songs form part of the reference set | ties the record to the instrument; risks converging on kabl's house sound |

In all options: prompts sent to the LLM should not name artists as targets.

### 7.4 Disclosure

**Rec.** Granular, not binary, matching the DDEX-style credit fields Spotify supports [r2 §1 CONFIRMED]; wording after [cost §6 inference]:
composition = LLM-generated under a human-designed system; sound = conventional synthesis on kabl, no generative audio model; mixing and
mastering = algorithmic by measurement; selection = human; references = method and (if R1/R2) list published. Lead with the constraint and
the instrument, not with "AI". EU AI Act Article 50 transparency duties are [M], unverified; check before release.

---

## 8. Phases

Estimates are agent-weeks, labelled as estimates. No calendar promises. P0–P2 are deliberately small.

| Phase | Work | Done when | Estimate |
|---|---|---|---|
| **P0** Cost guard + instrumented dry run | `src/llm/budget.py` (§4.5); route the four call sites through it; resume state for `scripts/song_plan.py`; one planning-only run of the *old* pipeline on one brief under a $5 run cap; owner exports API console usage if available | ledger shows four meters for every call; a table compares measured tokens and dollars with [audit §2]; a test proves the cap stops a run before the over-budget call; the run can be killed and resumed without re-paying | 0.5–1 |
| **P1** kabl render path | Python wrapper around `render_midi` (§5.2); `tools/kabl-bridge` (`modules`, `set`, `render`); preset feature table for all 100 presets; stem placement and mixdown in numpy; calibration tests for metrics; wall-time benchmark | one hand-written section (3–5 parts) goes plan JSON → patches + events → stems → mix → `state.json` with one command, no LLM, no REAPER; same inputs give the same WAV hash twice; measured seconds per rendered minute and per CLAP window are written down | 1–2 |
| **P2** Search-based leaf realisation, one section | preset shortlist from the feature table; ES/CMA-ES over macros with the cascade and gates (§6.3); closed-form gains; bisection EQ; numeric mastering to target | one section from the last song's plan is realised with **zero LLM calls after planning**; all leaves pass the hard gates; section score is no worse than the old REAPER render of that section on the kept metrics; the owner listens once and answers one question: is this at least as good as before? | 1–2 |
| **P3** One full song under budget | merged section-plan call with cached system prefix and structured output; plan-first ordering; escalation path; `dc run` end to end | one new song, 4–6 sections, from brief to mastered WAV in one command; ledger total at or under the per-song cap; cache reads are non-zero from the second call; a killed run resumes; no agent conversation executed any step | 1–2 |
| **P4** Album decision | owner listens to the P3 song and 2–4 batched candidates; chooses release route, reference framing, thesis wording (§12) | a written go / no-go; if go: number of tracks, candidate count per track, budget for the album, disclosure text | owner time |

Gate: if P0 shows scripted spend was far above the audit estimate, revise §4.6 before P3. If P2 fails the owner's ear, stop and decide
between topology search (§5.4 item 4), asking kabl for more palette, or closing the project.

---

## 9. What NOT to do

- Do not run any render, measurement, mix or mastering step as agent tool calls. Do not reconnect an MCP server to the pipeline.
- Do not call the API from anywhere but the budget module. Do not raise a cap inside a run.
- Do not keep REAPER/Surge as a parallel path "for comparison" beyond the one P2 check. Do not port the Surge calibration tables.
- Do not ask kabl for a timeline, metre or DAW features for this project. Do not block or delay kabl 1.0. Audio work in kabl never waits for this.
- Do not let search set pitch. Do not optimise a single embedding score. Do not maximise similarity to one record.
- Do not put an LLM back into leaf review or mix fixing "to be safe"; it was the largest line in the modelled loop [cost §8].
- Do not switch vendors or try local models before P3 is measured.
- Do not start album-scale generation, the vocoder subtree or batch candidate runs before P4.
- Do not publish to Bandcamp without a written answer from Bandcamp.
- Do not automate acquisition of reference audio (existing rule, `memory.md:81-83`).

---

## 10. Risks

| Risk | Likelihood / effect | Mitigation |
|---|---|---|
| Cost diagnosis wrong (it is inferred) | medium / plan numbers shift | P0 before anything else; caps hold regardless |
| Search results sound worse than LLM-picked Surge presets | medium / project stalls at P2 | P2 is one section; owner's ear decides; fallback options listed at the gate |
| Degenerate optima | high without guards | §6.3 gates, two embeddings, held-out metric, spot audits |
| CLAP on CPU makes search slow | high / hours per song | cascade; cache embeddings by render hash; the GPU machine exists for batch jobs (`PROJECT_BRIEF.md` §2) |
| kabl palette too narrow (100 presets, 8 voices, one reverb, no sampler) | medium | macro and parameter search first; topology templates later; kabl's own A2/A3 batches will widen it [brief §3] |
| kabl internal API changes break the bridge tool | medium | pin the commit; move to `kabl render` / `kabl modules --json` when they exist |
| Clicks in some kabl presets | known (`AUDIO.md:83`) | defect flags in the feature table; exclude flagged presets |
| Python 3.11 / laion-clap pin set is fragile (`PROJECT_BRIEF.md` §2) | medium | do not touch the pins in P0–P2; new metrics go in a separate environment if they conflict |
| Platform removal or hostile reception | medium | §7.2 routes; exact disclosure; self-hosted source release |
| "More fun to build than to hear" (`deaf-composition-plan.md:236`) | high, by the plan's own admission | P2 and P3 each end with the owner listening; P4 is an explicit stop/go |
| Thinking tokens and tokenizer inflation raise real cost above estimates | medium | effort set explicitly; ledger; cap |

---

## 11. Contradictions found while writing this plan

| # | Contradiction | Handling |
|---|---|---|
| 1 | [cost §8 (a)] models the original loop at 244 calls and $9.25–22 per song, with LLM leaf review; [audit] reads ~50 calls, numeric review, $1–5 | brief rule: local code facts win; the cost-note table is an upper-bound model of a different architecture |
| 2 | Plan §6 routes the root to "Fable 5 ($10/$50)"; the code uses `claude-opus-5`; current list is Fable 5.2 $8/$40 [cost §1, V] | §4.4; owner picks the top tier |
| 3 | `memory.md:3887` says Sonnet 5 $2/$10 is intro pricing through 2026-08-31; the rise was cancelled [cost §1, V] | use the note |
| 4 | Plan §6: "Caching is the main lever"; the code has no `cache_control` and a prompt order that cannot cache | §4.3 |
| 5 | Plan §7.3 requires seeded calls; no call is seeded and current models reject sampling parameters [cost §1, S] | reproducibility by stored outputs (§4.3 item 7) |
| 6 | [cost §8] assumes ~0.1 s per evaluation; `PROJECT_BRIEF.md` records CLAP at ~1–2 s per window on the laptop | cascade; measure in P1 |
| 7 | Thesis: the human never steers; practice: eight rounds of listening feedback on one song | §7.1, §12 |
| 8 | Thesis: the model has full authority over sound design; redesign: search chooses parameters | §7.1, §12 |
| 9 | Round-1 note recalled Bandcamp wording and Deezer's share ("roughly a third") from memory; round 2 confirms the Bandcamp core sentence and gives Deezer at 44 % (April 2026) and over 50 % (July 2026) | round 2 used |
| 10 | `memory.md:3897` "money was never the actual constraint" vs the owner pausing for credits | consistent only if the spend was in sessions; this is the inference P0 tests |

---

## 12. Decisions needed from the owner

1. **Billing data.** Can you export usage from the API console (and say whether Claude Code sessions drew on the same credit)? This is the only real cost evidence.
2. **Caps.** Confirm or change: $2.00 per song, $5.00 per run, $5 for the P0 dry run.
3. **Top-tier model for the arc.** Opus 5.5 ($4/$20) or Fable 5.2 ($8/$40). One call per song either way.
4. **Thesis wording.** Keep "full authority" and keep the LLM choosing parameters (costlier, more fragile), or accept "directed by a model, realised by search" (this plan's recommendation).
5. **Your role.** Strict generate-and-select (accept/reject whole songs), or allow listening feedback rounds and say so publicly.
6. **Reference framing.** R0–R4 in §7.3. Recommendation: R1 + R2. Should the reference list be published?
7. **Release route.** A–C in §7.2. Should a query go to Bandcamp, and when?
8. **kabl additions.** May `kabl render` and `kabl modules --json` go into kabl 1.0.x / 1.1, after the migration path? Until then the interim tool is enough.
9. **Licence for this repo.** It has none. The bridge tool links GPL-3.0-or-later kabl crates.
10. **Old path.** Archive REAPER/Surge code and `memory.md` after P2 (keep in git history), or keep them in tree?

---

## 13. First 30 days: work orders

Each item is sized for one agent work order. Every order ends with tests passing and a report under 100 lines. None may spend more than
the cap named in it. Orders 1–4 are P0, 5–9 are P1, 10–12 start P2.

| # | Work order | Output | API spend |
|---|---|---|---|
| 1 | Write `src/llm/budget.py`: price table file (dated 2026-11-22, from §4.4), ledger, pre-call worst-case check, caps, `BudgetExceeded`; unit tests with a fake client | module + tests | $0 |
| 2 | Route `src/planner/arc.py`, `decompose.py`, `mix_fix.py`, `scripts/leaf_emit.py` through the budget module; no prompt changes; log the four usage meters | diff + ledger schema doc | $0 |
| 3 | Add per-section and per-leaf persistence and resume to `scripts/song_plan.py`; a failed leaf is recorded, not fatal; tests with the fake client | diff + tests | $0 |
| 4 | Instrumented dry run: one planning-only song on the old pipeline, run cap $5; write `P0_COST_REPORT.md` comparing measured tokens/dollars per call site with [audit §2] | report + ledger | ≤ $5 |
| 5 | Python wrapper `src/kabl/render.py` around the built `render_midi` example: patch folder + note list → events file → WAV; duration control; hash returned; test that two runs give the same hash | module + tests | $0 |
| 6 | `tools/kabl-bridge` (Rust, path dependency on kabl at a pinned commit): `modules` JSON dump, `set` (SetParam with inverses), `render` with `--secs` and timed parameter sets; modelled on `av_proof.rs` | tool + README section | $0 |
| 7 | Preset feature table: render all 100 kabl presets with three test phrases; store features, CLAP vectors, silent/click flags; report any silent or clipping preset | `kabl_presets.json` + report | $0 |
| 8 | Stem assembly in numpy: place stems on a section timeline, closed-form gains from prominence bands (reuse `src/planner/gain_stage.py` maths), pan and mid/side width, mixdown, `state.json`; metric calibration tests on synthetic signals | module + tests | $0 |
| 9 | Benchmark and report: seconds per rendered minute for three kabl patches, seconds per CLAP window, projected search time per leaf under the §6.3 cascade | `P1_SPEED_REPORT.md` | $0 |
| 10 | Hard gates and cascade (§6.3) as one function `evaluate(candidate) → score or reject`; render and embedding caches keyed by content hash | module + tests | $0 |
| 11 | Leaf search: shortlist from the feature table, then ES/CMA-ES over macros for one leaf intent taken from the last song's plan; log evaluations and wall time | module + one worked example | $0 |
| 12 | One section end to end by search (P2 "done when"); numeric EQ and mastering to target; A/B file pair against the old REAPER render for the owner | WAVs + `P2_REPORT.md` | $0 |
| 13 | Replace the "read `memory.md` first" instruction with a `STATE.md` under 200 lines; move `memory.md` to `docs/archive/` (only after decision 10) | doc change | $0 |
| 14 | Owner: decisions 1–3 before order 4; decisions 4–7 before P3 | answers in this file | — |

Total planned API spend for the first 30 days: at most $5.
