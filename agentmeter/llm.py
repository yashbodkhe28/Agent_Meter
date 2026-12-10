"""Model clients. Both return the same LLMResult so the meter does not care
which one ran.

- MockLLM replays a scripted conversation from a task's mock_replies.txt.
  It costs nothing, and token counts are estimated (about 4 characters per
  token) and priced like a real model, so the whole pipeline can be shown
  end to end. Mock numbers are SIMULATED, never present them as real.
- LiteLLMClient calls any real model through LiteLLM (OpenAI, Anthropic,
  Gemini, a local LiteLLM proxy ...) and reads real usage and cost.
"""
import os
import time
from dataclasses import dataclass
from pathlib import Path

from .config import PRICES


@dataclass
class LLMResult:
    text: str
    model: str
    prompt_tokens: int
    completion_tokens: int
    cost_usd: float
    latency_ms: int


def estimate_tokens(text: str) -> int:
    return max(1, len(text) // 4)


def table_price(model: str, prompt_tokens: int, completion_tokens: int) -> float:
    pin, pout = PRICES.get(model, (0.0, 0.0))
    return (prompt_tokens * pin + completion_tokens * pout) / 1_000_000


def load_mock_script(path: Path):
    """mock_replies.txt format: replies separated by a line '=== reply ==='.
    Everything after a line '=== cycle ===' is repeated forever (used by loop traps)."""
    text = path.read_text(encoding="utf-8")
    head, _, cycle = text.partition("=== cycle ===")

    def split(block):
        return [r.strip("\n") for r in block.split("=== reply ===") if r.strip()]

    return split(head), split(cycle)


class MockLLM:
    def __init__(self, script_path: Path, model: str = "mock-strong"):
        self.replies, self.cycle = load_mock_script(script_path)
        self.model = model
        self.i = 0

    def complete(self, messages, metadata=None) -> LLMResult:
        t0 = time.perf_counter()
        if self.i < len(self.replies):
            text = self.replies[self.i]
        elif self.cycle:
            text = self.cycle[(self.i - len(self.replies)) % len(self.cycle)]
        else:
            text = "THOUGHT: nothing left to do.\n```done\n```"
        self.i += 1
        pt = estimate_tokens("\n".join(m["content"] for m in messages))
        ct = estimate_tokens(text)
        return LLMResult(text, self.model, pt, ct, table_price(self.model, pt, ct),
                         int((time.perf_counter() - t0) * 1000))


class ModelView:
    """The same scripted mock conversation, priced as another model.
    Lets the router switch between mock-strong and mock-cheap in mock mode."""

    def __init__(self, base, model: str):
        self.base, self.model = base, model

    def complete(self, messages, metadata=None) -> LLMResult:
        r = self.base.complete(messages, metadata)
        return LLMResult(r.text, self.model, r.prompt_tokens, r.completion_tokens,
                         table_price(self.model, r.prompt_tokens, r.completion_tokens), r.latency_ms)


class LiteLLMClient:
    """Needs `pip install litellm` and an API key in the environment
    (GEMINI_API_KEY for gemini/..., ANTHROPIC_API_KEY, OPENAI_API_KEY ...).

    Free tiers allow only a few requests per minute, so we retry rate-limit
    errors and can wait AGENTMETER_MIN_CALL_SECONDS between calls.
    Cost is what LiteLLM says the call costs at PAID API rates, even if your
    key is on a free tier, so A/B savings stay comparable."""

    _last_call = 0.0

    def __init__(self, model: str, base_url: str | None = None, temperature: float | None = None):
        self.model = model
        self.base_url = base_url
        self.temperature = temperature

    def complete(self, messages, metadata=None) -> LLMResult:
        import litellm  # imported here so mock runs need no install

        gap = float(os.environ.get("AGENTMETER_MIN_CALL_SECONDS", "0"))
        wait = LiteLLMClient._last_call + gap - time.time()
        if wait > 0:
            time.sleep(wait)
        LiteLLMClient._last_call = time.time()
        t0 = time.perf_counter()
        litellm.suppress_debug_info = True
        litellm.drop_params = True  # newer models reject some params (e.g. temperature); drop them
        kwargs = dict(model=self.model, messages=messages, max_tokens=4096, num_retries=4)
        if self.temperature is not None:
            kwargs["temperature"] = self.temperature
        if self.base_url:
            kwargs["base_url"] = self.base_url
        if metadata:  # run_id / step_no tags, visible in a LiteLLM proxy's spend logs
            kwargs["metadata"] = metadata
        r = litellm.completion(**kwargs)
        latency = int((time.perf_counter() - t0) * 1000)
        pt = r.usage.prompt_tokens
        ct = r.usage.completion_tokens
        try:
            cost = float(litellm.completion_cost(completion_response=r))
        except Exception:
            cost = table_price(self.model, pt, ct)
        return LLMResult(r.choices[0].message.content or "", self.model, pt, ct, cost, latency)
