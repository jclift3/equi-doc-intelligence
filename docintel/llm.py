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
        self._client = anthropic.Anthropic()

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
            raise LLMError(f"{model} declined the request")
        if resp.stop_reason == "max_tokens":
            raise LLMError(f"{model} hit max_tokens before finishing the extraction")
        if resp.parsed_output is None:
            raise LLMError(f"{model} returned no parsable output")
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
            raise LLMError(f"{model} declined the request")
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
