"""Thin wrapper over the Anthropic SDK.

Keeps every call measurable (model, latency, tokens, cost) so the pipeline can
log an audit record per call and the evals can report cost per document.
Swappable for a fake in tests via ``set_client``.
"""

from __future__ import annotations

import time
from dataclasses import dataclass
from typing import Any, Protocol, TypeVar

import anthropic
from pydantic import BaseModel

T = TypeVar("T", bound=BaseModel)

# USD per million tokens (input, output). Used for reporting only.
PRICES = {
    "claude-haiku-5-5": (0.10, 0.50),
    "claude-sonnet-5-5": (2.00, 10.00),
    "claude-opus-5-5": (4.00, 20.00),
}


class LLMError(RuntimeError):
    pass


class TransientLLMError(LLMError):
    """Worth trying again: a timeout, a dropped connection, a rate limit, an overloaded or failing server."""


class ModelOutputError(LLMError):
    """The call worked but the answer is unusable: cut off, unparsable or declined. Not worth repeating as is."""


MAX_ATTEMPTS = 3
BACKOFF_SECONDS = 1.5  # doubled each attempt, plus jitter
_sleep = time.sleep  # replaced in tests


def is_transient(e: Exception) -> bool:
    if isinstance(e, TransientLLMError):
        return True
    if isinstance(e, (anthropic.APIConnectionError, anthropic.RateLimitError, anthropic.InternalServerError)):
        return True  # APITimeoutError is an APIConnectionError
    return isinstance(e, anthropic.APIStatusError) and (e.status_code in (408, 409, 429) or e.status_code >= 500)


def _call(kind: str, model: str, fn):
    """One model call with bounded retries. Every attempt, successful or not, lands in the run trace.

    Transient failures back off and retry; anything else (bad request, bad key, a refusal, output that
    does not parse) fails at once, because repeating it would only repeat the answer.
    """
    import random

    from . import trace

    t = trace.current()
    for attempt in range(1, MAX_ATTEMPTS + 1):
        t0 = time.perf_counter()
        try:
            out, stats = fn()
        except Exception as e:
            ms = int((time.perf_counter() - t0) * 1000)
            err = f"{type(e).__name__}: {e}"[:300]
            if is_transient(e) and attempt < MAX_ATTEMPTS:
                wait = BACKOFF_SECONDS * 2 ** (attempt - 1) * (1 + random.random() / 4)
                t.event(f"llm.{kind}", "retry", ms, model=model, attempt=attempt, error=err, retry_in_s=round(wait, 1))
                _sleep(wait)
                continue
            t.event(f"llm.{kind}", "error", ms, model=model, attempt=attempt, error=err, transient=is_transient(e))
            if isinstance(e, LLMError) and not is_transient(e):
                raise
            raise (TransientLLMError if is_transient(e) else LLMError)(
                f"{model} failed after {attempt} attempt{'s' if attempt > 1 else ''}: {err}") from e
        t.event(f"llm.{kind}", "ok", stats.latency_ms, model=model, attempt=attempt, input_tokens=stats.input_tokens,
                output_tokens=stats.output_tokens, cost_usd=round(stats.cost_usd, 5))
        return out, stats


def parse(**kw):
    """Structured output from the configured client, with retries and tracing."""
    return _call("parse", kw["model"], lambda: get_client().parse(**kw))


def chat(**kw):
    """One turn of a tool-using conversation, with retries and tracing."""
    return _call("chat", kw["model"], lambda: get_client().chat(**kw))


@dataclass
class CallStats:
    model: str
    latency_ms: int
    input_tokens: int
    output_tokens: int

    @property
    def cost_usd(self) -> float:
        p_in, p_out = PRICES.get(self.model, (0.0, 0.0))
        return (self.input_tokens * p_in + self.output_tokens * p_out) / 1_000_000


class LLMClient(Protocol):
    def parse(
        self, *, model: str, system: str, content: list[dict], output: type[T], effort: str = "medium"
    ) -> tuple[T, CallStats]: ...

    def chat(
        self, *, model: str, system: str, messages: list[dict], tools: list[dict], effort: str = "low"
    ) -> tuple[Any, CallStats]: ...


class AnthropicLLM:
    def __init__(self) -> None:
        self._client = anthropic.Anthropic(max_retries=0, timeout=300)  # retries are ours, so they are logged

    def parse(self, *, model, system, content, output, effort="medium"):
        t0 = time.perf_counter()
        resp = self._client.messages.parse(
            model=model,
            max_tokens=16000,
            system=system,
            messages=[{"role": "user", "content": content}],
            output_format=output,
            output_config={"effort": effort},
        )
        stats = _stats(model, resp, t0)
        if resp.stop_reason == "refusal":
            raise ModelOutputError(f"{model} declined the request")
        if resp.stop_reason == "max_tokens":
            raise ModelOutputError(f"{model} hit max_tokens before finishing the extraction")
        if resp.parsed_output is None:
            raise ModelOutputError(f"{model} returned no parsable output")
        return resp.parsed_output, stats

    def chat(self, *, model, system, messages, tools, effort="low"):
        t0 = time.perf_counter()
        resp = self._client.messages.create(
            model=model,
            max_tokens=8000,
            system=system,
            messages=messages,
            tools=tools,
            output_config={"effort": effort},
        )
        if resp.stop_reason == "refusal":
            raise ModelOutputError(f"{model} declined the request")
        return resp, _stats(model, resp, t0)


def _stats(model: str, resp: Any, t0: float) -> CallStats:
    usage = getattr(resp, "usage", None)
    return CallStats(
        model=model,
        latency_ms=int((time.perf_counter() - t0) * 1000),
        input_tokens=getattr(usage, "input_tokens", 0) or 0,
        output_tokens=getattr(usage, "output_tokens", 0) or 0,
    )


_client: LLMClient | None = None


def get_client() -> LLMClient:
    global _client
    if _client is None:
        _client = AnthropicLLM()
    return _client


def set_client(client: LLMClient | None) -> None:
    """Inject a fake (tests) or reset to the real client (None)."""
    global _client
    _client = client
