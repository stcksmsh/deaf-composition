"""USD per million tokens, Claude API (first party, global, 5-minute cache).

Source: https://platform.claude.com/docs/en/about-claude/pricing (model pricing
table), read 2026-12-07. Cache write is the 5-minute rate (cache_control
ephemeral default); cache read is the "cache hits and refreshes" column.
Haiku 5.5 is priced by prompt length: a request whose prompt (input + cache
write + cache read tokens) is over 100,000 tokens pays the second row.
"""

# model -> [(max prompt tokens or None, input, cache_write, cache_read, output)]
PRICES = {
    "claude-opus-5-5": [(None, 4.0, 5.0, 0.20, 20.0)],
    "claude-sonnet-5-5": [(None, 2.0, 2.50, 0.10, 10.0)],
    "claude-haiku-5-5": [
        (100_000, 0.10, 0.125, 0.01, 0.50),
        (None, 0.50, 0.625, 0.05, 2.50),
    ],
}


def rates(model, prompt_tokens):
    """(input, cache_write, cache_read, output) USD/MTok for one request."""
    if model not in PRICES:
        raise KeyError(f"no price for model {model!r}; known: {sorted(PRICES)}")
    for limit, *r in PRICES[model]:
        if limit is None or prompt_tokens <= limit:
            return tuple(r)


def cost_usd(model, input_tokens, output_tokens, cache_write=0, cache_read=0):
    i, w, r, o = rates(model, input_tokens + cache_write + cache_read)
    return (input_tokens * i + cache_write * w + cache_read * r + output_tokens * o) / 1e6


def worst_case_usd(model, est_input_tokens, max_tokens):
    """Upper bound: every input token billed at the dearer of input and cache-write rate."""
    i, w, _, o = rates(model, est_input_tokens)
    return (est_input_tokens * max(i, w) + max_tokens * o) / 1e6
