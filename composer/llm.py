"""Claude client with a cost ledger and a hard budget stop.

    from composer.llm import Client
    text = Client().call(system="...static spec...", user="...", model="claude-haiku-5-5",
                         max_tokens=1000, purpose="patch", run_id="r1", seed=0)

Every call appends one JSON line to the ledger (env DC_LEDGER) and saves the
response text under <ledger dir>/responses/<request_sha256>.json. A call is
refused with BudgetExceeded, before any network traffic, when the ledger spend
of this phase plus the worst-case cost of the call exceeds DC_BUDGET_USD.
The call streams, so a large max_tokens is allowed. The models think before they answer
and the thinking counts against max_tokens: a response with no answer text is a failed
attempt, logged with its stop_reason, and retried once at effort "low" (less thinking).
That is the only retry; each attempt is its own ledger line and budget check.
"""
import fcntl
import hashlib
import json
import math
import os
import time
from pathlib import Path

from composer.pricing import cost_usd, worst_case_usd

MODELS = ("claude-opus-5-5", "claude-sonnet-5-5", "claude-haiku-5-5")
DEFAULT_LEDGER = "/secondary/deaf-composition-data/ledger.jsonl"
# The 5.5 models refuse a thinking budget_tokens; effort is their one control of thinking
# depth. Their default is "high" (Sonnet) or "medium" (Opus, Haiku).
RETRY_EFFORT = "low"
ENV_FILE = Path(__file__).resolve().parent.parent / ".env"


class BudgetExceeded(Exception):
    pass


class CallFailed(Exception):
    """An API call failed; the message is the original error with the key redacted."""


def api_key():
    key = os.environ.get("ANTHROPIC_API_KEY")
    if not key and ENV_FILE.exists():
        for line in ENV_FILE.read_text().splitlines():
            name, _, value = line.partition("=")
            if name.strip() == "ANTHROPIC_API_KEY":
                key = value.strip().strip("'\"")
    if not key:
        raise RuntimeError("ANTHROPIC_API_KEY is not set and not in .env")
    return key


def budget_usd():
    raw = os.environ.get("DC_BUDGET_USD")
    if not raw:
        raise BudgetExceeded("DC_BUDGET_USD is not set: refusing to call without a budget")
    try:
        value = float(raw)
    except ValueError:
        value = float("nan")
    if not math.isfinite(value) or value <= 0:
        raise BudgetExceeded(f"DC_BUDGET_USD={raw!r} is not a positive finite number")
    return value


def ledger_spend(path, phase):
    """Sum of usd over ledger lines of this phase. Raises on a malformed line."""
    total = 0.0
    if not Path(path).exists():
        return total
    with open(path) as f:
        fcntl.flock(f, fcntl.LOCK_SH)
        for n, line in enumerate(f, 1):
            try:
                row = json.loads(line)
                usd = float(row["usd"])
                row_phase = row["phase"]
            except (ValueError, KeyError, TypeError) as e:
                raise ValueError(f"{path}: malformed ledger line {n}: {e!r}") from e
            if row_phase == phase:
                total += usd
    return total


def _append(path, row):
    line = json.dumps(row, sort_keys=True) + "\n"
    with open(path, "a") as f:
        fcntl.flock(f, fcntl.LOCK_EX)
        f.write(line)
        f.flush()
        fcntl.flock(f, fcntl.LOCK_UN)


def _redact(s):
    try:
        return s.replace(api_key(), "[redacted]")
    except RuntimeError:
        return s


class Client:
    def __init__(self, phase="phase1", ledger=None, sdk=None):
        self.phase = phase
        self.ledger = Path(ledger or os.environ.get("DC_LEDGER") or DEFAULT_LEDGER)
        self._sdk = sdk

    @property
    def sdk(self):
        if self._sdk is None:
            import anthropic
            self._sdk = anthropic.Anthropic(api_key=api_key())
        return self._sdk

    def call(self, *, system, user, model, max_tokens, purpose, run_id, seed=None):
        if model not in MODELS:
            raise ValueError(f"model {model!r} not in {MODELS}")
        body = {
            "model": model,
            "max_tokens": max_tokens,
            "system": [{"type": "text", "text": system, "cache_control": {"type": "ephemeral"}}],
            "messages": [{"role": "user", "content": user}],
        }
        text, reason = self._attempt(body, purpose, run_id, seed)
        if not text:  # thinking used up the answer: once more, thinking less
            text, reason = self._attempt(dict(body, output_config={"effort": RETRY_EFFORT}), purpose, run_id, seed)
        if not text:
            raise CallFailed(reason)
        return text

    def _attempt(self, body, purpose, run_id, seed):
        """One API call and its ledger line: (text, None), or ("", why there was no answer text)."""
        model = body["model"]
        budget = budget_usd()
        canon = json.dumps(body, sort_keys=True, ensure_ascii=False)
        sha = hashlib.sha256(canon.encode()).hexdigest()
        # Over-estimate: one token per 2 characters (real text averages 3-4).
        est_in = len(canon) // 2 + 1
        spent = ledger_spend(self.ledger, self.phase)
        worst = worst_case_usd(model, est_in, body["max_tokens"])
        if spent + worst > budget:
            raise BudgetExceeded(
                f"spent ${spent:.4f} + worst case ${worst:.4f} > budget ${budget:.4f} ({self.phase})")

        self.ledger.parent.mkdir(parents=True, exist_ok=True)
        row = {"ts": time.strftime("%Y-%m-%dT%H:%M:%S%z"), "phase": self.phase, "run_id": run_id,
               "seed": seed, "purpose": purpose, "model": model, "request_sha256": sha}
        text = error = None
        try:
            # An interrupted stream raises here, so no partial text is ever used.
            with self.sdk.messages.stream(**body) as stream:
                resp = stream.get_final_message()
            usage = resp.usage
            text = "".join(b.text for b in resp.content if b.type == "text")
            row["stop_reason"] = resp.stop_reason
            if not text.strip():
                text = None
                row["error"] = f"no answer text (stop_reason {resp.stop_reason})"
        except Exception as e:
            usage = getattr(e, "usage", None)  # usage the API reported, if any
            error = e
            row["error"] = _redact(f"{type(e).__name__}: {e}")
        u = {k: int(getattr(usage, k, 0) or 0) for k in (
            "input_tokens", "output_tokens", "cache_creation_input_tokens", "cache_read_input_tokens")}
        row.update(u)
        # Thinking is billed inside output_tokens; recorded only to show where the output went.
        details = getattr(usage, "output_tokens_details", None)
        row["thinking_tokens"] = int(getattr(details, "thinking_tokens", 0) or 0)
        row["usd"] = cost_usd(model, u["input_tokens"], u["output_tokens"],
                              u["cache_creation_input_tokens"], u["cache_read_input_tokens"])
        row["response_path"] = None
        path = self.ledger.parent / "responses" / f"{sha}.json"
        if text is not None:
            row["response_path"] = str(path)
        _append(self.ledger, row)  # ledger first: a billed call is never left off it
        if text is not None:
            path.parent.mkdir(exist_ok=True)
            path.write_text(json.dumps({"text": text, "stop_reason": resp.stop_reason}))
        if error:
            raise CallFailed(row["error"]) from None
        return text or "", row.get("error")
