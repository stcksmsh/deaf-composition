import json
import os
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace as NS
from unittest import mock

from composer import llm, pricing

FAKE_KEY = "sk-fake-0123456789-NOT-A-REAL-KEY"


class FakeSdk:
    """Stands in for anthropic.Anthropic; records every request."""

    def __init__(self, usage=None, text="hello", exc=None):
        self.usage = usage or NS(input_tokens=1000, output_tokens=200,
                                 cache_creation_input_tokens=5000, cache_read_input_tokens=0)
        self.text, self.exc, self.requests = text, exc, []
        self.messages = self

    def create(self, **body):
        self.requests.append(body)
        if self.exc:
            raise self.exc
        return NS(content=[NS(type="text", text=self.text)], usage=self.usage, stop_reason="end_turn")


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.ledger = self.tmp / "ledger.jsonl"
        env = {"ANTHROPIC_API_KEY": FAKE_KEY, "DC_BUDGET_USD": "15"}
        p = mock.patch.dict(os.environ, env)
        p.start()
        self.addCleanup(p.stop)

    def call(self, sdk, model="claude-sonnet-5-5", max_tokens=1000, user="hi", **kw):
        c = llm.Client(ledger=self.ledger, sdk=sdk)
        return c.call(system="spec " * 100, user=user, model=model, max_tokens=max_tokens,
                      purpose="test", run_id="r1", seed=7, **kw)

    def rows(self):
        return [json.loads(line) for line in self.ledger.read_text().splitlines()]


class TestLedger(Base):
    def test_line_fields_and_usd(self):
        sdk = FakeSdk()
        self.assertEqual(self.call(sdk), "hello")
        (row,) = self.rows()
        for k in ("ts", "run_id", "seed", "purpose", "model", "input_tokens", "output_tokens",
                  "cache_creation_input_tokens", "cache_read_input_tokens", "usd",
                  "request_sha256", "response_path", "phase"):
            self.assertIn(k, row)
        self.assertEqual((row["run_id"], row["seed"], row["purpose"], row["phase"]),
                         ("r1", 7, "test", "phase1"))
        # sonnet 5.5: 1000*2 + 5000*2.5 + 200*10 = 16500 -> $0.0165
        self.assertAlmostEqual(row["usd"], 0.0165, places=9)
        saved = json.loads(Path(row["response_path"]).read_text())
        self.assertEqual(saved["text"], "hello")
        self.assertEqual(Path(row["response_path"]).name, row["request_sha256"] + ".json")
        self.assertEqual(Path(row["response_path"]).parent, self.tmp / "responses")

    def test_cache_read_priced_and_system_block_cached(self):
        usage = NS(input_tokens=100, output_tokens=50, cache_creation_input_tokens=0,
                   cache_read_input_tokens=10000)
        sdk = FakeSdk(usage=usage)
        self.call(sdk, model="claude-opus-5-5")
        # opus 5.5: 100*4 + 10000*0.20 + 50*20 = 3400 -> $0.0034
        self.assertAlmostEqual(self.rows()[0]["usd"], 0.0034, places=9)
        self.assertEqual(sdk.requests[0]["system"][0]["cache_control"], {"type": "ephemeral"})

    def test_haiku_long_prompt_tier(self):
        self.assertAlmostEqual(pricing.cost_usd("claude-haiku-5-5", 1000, 100, 0, 99_000),
                               (1000 * 0.10 + 99000 * 0.01 + 100 * 0.50) / 1e6)
        self.assertAlmostEqual(pricing.cost_usd("claude-haiku-5-5", 1000, 100, 0, 100_000),
                               (1000 * 0.50 + 100000 * 0.05 + 100 * 2.50) / 1e6)

    def test_api_error_still_logs_reported_usage(self):
        exc = RuntimeError("boom")
        exc.usage = NS(input_tokens=10, output_tokens=20)
        with self.assertRaises(llm.CallFailed):
            self.call(FakeSdk(exc=exc))
        (row,) = self.rows()
        self.assertEqual((row["input_tokens"], row["output_tokens"]), (10, 20))
        self.assertGreater(row["usd"], 0)
        self.assertIn("boom", row["error"])
        self.assertIsNone(row["response_path"])

    def test_phase_counts_only_its_own_lines(self):
        self.ledger.write_text(json.dumps({"phase": "phase0", "usd": 100}) + "\n")
        self.call(FakeSdk())  # phase1 budget is untouched by the phase0 line
        self.assertEqual(len(self.rows()), 2)


class TestBudget(Base):
    def test_refused_before_network(self):
        self.ledger.write_text(json.dumps({"phase": "phase1", "usd": 14.99}) + "\n")
        sdk = FakeSdk()
        with self.assertRaises(llm.BudgetExceeded):
            self.call(sdk, max_tokens=4000)  # worst case ~ $0.04 > $0.01 left
        self.assertEqual(sdk.requests, [])
        self.assertEqual(len(self.rows()), 1)

    def test_worst_case_includes_max_tokens(self):
        sdk = FakeSdk()
        with mock.patch.dict(os.environ, {"DC_BUDGET_USD": "0.5"}):
            with self.assertRaises(llm.BudgetExceeded):
                self.call(sdk, model="claude-opus-5-5", max_tokens=100_000)  # $2 of output
            self.call(sdk, model="claude-opus-5-5", max_tokens=1000)
        self.assertEqual(len(sdk.requests), 1)

    def test_unset_budget_refuses(self):
        sdk = FakeSdk()
        with mock.patch.dict(os.environ):
            del os.environ["DC_BUDGET_USD"]
            with self.assertRaisesRegex(llm.BudgetExceeded, "DC_BUDGET_USD"):
                self.call(sdk)
        self.assertEqual(sdk.requests, [])
        self.assertFalse(self.ledger.exists())

    def test_bad_budget_refuses(self):
        for bad in ("nan", "-1", "0", "inf", "abc"):
            sdk = FakeSdk()
            with mock.patch.dict(os.environ, {"DC_BUDGET_USD": bad}):
                with self.assertRaises(llm.BudgetExceeded, msg=bad):
                    self.call(sdk)
            self.assertEqual(sdk.requests, [])

    def test_malformed_ledger_line_names_line_number(self):
        good = json.dumps({"phase": "phase1", "usd": 0.1})
        self.ledger.write_text(good + "\n" + good + "\nnot json\n")
        sdk = FakeSdk()
        with self.assertRaisesRegex(ValueError, "line 3"):
            self.call(sdk)
        self.assertEqual(sdk.requests, [])

    def test_missing_ledger_is_created(self):
        self.assertFalse(self.ledger.exists())
        self.call(FakeSdk())
        self.assertEqual(len(self.rows()), 1)


class TestKey(Base):
    def test_reraised_error_has_no_key(self):
        with self.assertRaises(llm.CallFailed) as cm:
            self.call(FakeSdk(exc=RuntimeError(f"bad key {FAKE_KEY}")))
        self.assertNotIn(FAKE_KEY, str(cm.exception))
        self.assertIsNone(cm.exception.__cause__)
        self.assertTrue(cm.exception.__suppress_context__)

    def test_response_write_failure_keeps_ledger_line(self):
        (self.tmp / "responses").write_text("a file, not a directory")
        with self.assertRaises(OSError):
            self.call(FakeSdk())
        self.assertEqual(len(self.rows()), 1)

    def test_key_never_written(self):
        # The key appears in an SDK exception message; it must not reach the ledger.
        self.call(FakeSdk(), user="hello")
        with self.assertRaises(llm.CallFailed):
            self.call(FakeSdk(exc=RuntimeError(f"auth failed for {FAKE_KEY}")), user="again")
        files = [self.ledger, *(self.tmp / "responses").iterdir()]
        self.assertEqual(len(files), 2)
        for f in files:
            self.assertNotIn(FAKE_KEY, f.read_text())
        self.assertIn("[redacted]", self.rows()[1]["error"])


if __name__ == "__main__":
    unittest.main()
