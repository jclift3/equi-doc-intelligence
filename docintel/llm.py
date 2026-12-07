"""The one place a model is called, whichever vendor it comes from.

The pipeline asks for a job ("read", "judge", "extract", "answer") and config.py names the model for it. A model
id is either a bare name or ``provider:name``; ``get_client`` picks the provider's adapter from that. An adapter
is one small class with two methods (``parse`` for structured output, ``chat`` for a tool-using turn), so moving
a job to a different vendor is a line of configuration plus, the first time, one adapter. Reader and judge can
sit on different vendors, which is the point of having a judge.

Every call is measurable (model, latency, tokens, cost) so the pipeline can log an audit record per call and the
evals can report cost per document. Retries, backoff and tracing live here, above the adapters, so they are the
same for every provider. Swappable for a fake in tests via ``set_client``.
"""

from __future__ import annotations

import time
import os
from dataclasses import dataclass
from typing import Any, Callable, Protocol, TypeVar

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
    """Worth retrying? Our own marker, a provider's own judgement, or an HTTP status that means "try again"."""
    if isinstance(e, TransientLLMError):
        return True
    if isinstance(e, LLMError):
        return False
    for client in _clients.values():
        check = getattr(client, "is_transient", None)
        if check and check(e):
            return True
    status = getattr(e, "status_code", None)
    return isinstance(status, int) and (status in (408, 409, 429) or status >= 500)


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
    client, name = get_client(kw["model"]), model_name(kw["model"])
    return _call("parse", kw["model"], lambda: client.parse(**{**kw, "model": name}))


def chat(**kw):
    """One turn of a tool-using conversation, with retries and tracing."""
    client, name = get_client(kw["model"]), model_name(kw["model"])
    return _call("chat", kw["model"], lambda: client.chat(**{**kw, "model": name}))


@dataclass
class CallStats:
    model: str
    latency_ms: int
    input_tokens: int
    output_tokens: int

    @property
    def cost_usd(self) -> float:
        p_in, p_out = PRICES.get(self.model, PRICES.get(model_name(self.model), (0.0, 0.0)))
        return (self.input_tokens * p_in + self.output_tokens * p_out) / 1_000_000


class LLMClient(Protocol):
    """What a provider adapter implements.

    ``parse`` returns a validated instance of ``output``. ``chat`` takes and returns messages as lists of typed
    blocks (text, tool_use, tool_result): that block format is the internal one, and an adapter for a vendor with a
    different wire format translates at its edge. An adapter may also define ``is_transient(e)`` for its SDK's errors.
    """

    def parse(
        self, *, model: str, system: str, content: list[dict], output: type[T], effort: str = "medium"
    ) -> tuple[T, CallStats]: ...

    def chat(
        self, *, model: str, system: str, messages: list[dict], tools: list[dict], effort: str = "low"
    ) -> tuple[Any, CallStats]: ...


class AnthropicLLM:
    def __init__(self) -> None:
        import anthropic  # imported here so the core does not depend on any one vendor's SDK

        self._sdk = anthropic
        self._client = anthropic.Anthropic(max_retries=0, timeout=300)  # retries are ours, so they are logged

    def is_transient(self, e: Exception) -> bool:
        a = self._sdk
        if isinstance(e, (a.APIConnectionError, a.RateLimitError, a.InternalServerError)):
            return True  # APITimeoutError is an APIConnectionError
        return isinstance(e, a.APIStatusError) and (e.status_code in (408, 409, 429) or e.status_code >= 500)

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


# --------------------------------------------------------------------------- #
# Providers
# --------------------------------------------------------------------------- #

_PROVIDERS: dict[str, Callable[[], LLMClient]] = {"anthropic": AnthropicLLM}
_PREFIXES: dict[str, str] = {"claude-": "anthropic"}  # bare model names that imply a provider
_clients: dict[str, LLMClient] = {}
_override: LLMClient | None = None


def register_provider(name: str, factory: Callable[[], LLMClient], prefixes: tuple[str, ...] = (),
                      prices: dict[str, tuple[float, float]] | None = None) -> None:
    """Add a vendor: a factory for its adapter, the bare-name prefixes that imply it, and its prices."""
    _PROVIDERS[name] = factory
    _clients.pop(name, None)
    for p in prefixes:
        _PREFIXES[p] = name
    PRICES.update(prices or {})


def provider_of(model: str) -> str:
    """``google:some-model`` names its provider; a bare name is matched on its prefix, else the default provider."""
    if ":" in model:
        return model.split(":", 1)[0]
    for prefix, name in _PREFIXES.items():
        if model.startswith(prefix):
            return name
    return os.getenv("DOCINTEL_PROVIDER", "anthropic")


def model_name(model: str) -> str:
    return model.split(":", 1)[1] if ":" in model else model


def get_client(model: str = "") -> LLMClient:
    if _override is not None:
        return _override
    name = provider_of(model)
    if name not in _PROVIDERS:
        raise LLMError(f"no provider '{name}' is registered for model '{model}' (known: {sorted(_PROVIDERS)})")
    if name not in _clients:
        _clients[name] = _PROVIDERS[name]()
    return _clients[name]


def set_client(client: LLMClient | None) -> None:
    """Inject a fake for every provider (tests) or go back to the real ones (None)."""
    global _override
    _override = client
