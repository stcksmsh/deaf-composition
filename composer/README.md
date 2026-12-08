# composer

Phase 1 tooling for composing with Claude. `composer/llm.py` is the only way to
call the API: prompt-cached system block, one ledger line per call, hard budget.

## Venv

Outside the repo, shared by every worktree. Do not install into the repo's `.venv`.

```sh
V=/secondary/deaf-composition-data/composer-venv
uv venv -p 3.12 $V
VIRTUAL_ENV=$V uv pip install -r composer/requirements.txt
$V/bin/python -m unittest discover composer/tests    # no network
```

## Use

```python
from composer.llm import Client
text = Client().call(system=SPEC, user="...", model="claude-sonnet-5-5",
                     max_tokens=2000, purpose="patch", run_id="r1", seed=0)
```

Models: `claude-opus-5-5`, `claude-sonnet-5-5`, `claude-haiku-5-5`. Prices and their
source are in `composer/pricing.py`.

- Key: `ANTHROPIC_API_KEY` from the environment, else from the repo's `.env`. It is never
  printed or written; it is redacted from error text before the ledger.
- `DC_BUDGET_USD` (required; Phase 1 value 15): a call is refused with `BudgetExceeded`,
  with no network traffic, if spend of the same `phase` plus the call's worst case
  (input over-estimated at 2 characters per token, billed at the dearer of input and
  cache-write rate, plus `max_tokens` of output) would exceed it.
- `DC_LEDGER`: ledger path, default `/secondary/deaf-composition-data/ledger.jsonl`.
  Append-only, locked with `flock`. Full responses are saved as
  `responses/<request_sha256>.json` next to it. A malformed ledger line raises, naming
  the line.
- The system block is marked `cache_control: ephemeral` (5-minute cache); it must be at
  least 512 tokens on these models to be cached. A failed call still writes a line
  (with the usage the error reported, if any) and re-raises, with no retry. An
  interrupted stream is a failed call; its partial text is never used.
- Calls stream, so `max_tokens` may be large. The models think before they answer and
  thinking counts against `max_tokens`. A response with no answer text writes a line
  with `error: no answer text (stop_reason ...)` and is retried once with
  `output_config: {"effort": "low"}` (the 5.5 models refuse a thinking `budget_tokens`).
  The retry gets its own line and budget check; a second empty answer raises
  `CallFailed` with that stop reason. Each line records `thinking_tokens`, which are
  billed inside `output_tokens`.

## Mix and master

`composer.run` renders each voice as a stem, then `composer/mix` mixes and masters the
stems in headless REAPER (`xvfb-run -a reaper -renderproject`) to -14 LUFS under a
-1 dBTP ceiling; the gate and the critic judge that mastered mix. The spec format, the
default spec and how to render by hand are in [docs/mix.md](../docs/mix.md). The mix tests
render with the real REAPER, so `reaper` and `xvfb-run` must be on `PATH`.

## Known limits

- The budget check and the ledger append are not atomic across processes: concurrent callers can overshoot by their in-flight calls.
- If an API call fails, usage is recovered only from `exc.usage`, which the SDK normally does not set, so a failed call that was billed may be logged at $0.
