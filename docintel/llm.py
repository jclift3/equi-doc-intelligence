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

import contextvars
import hashlib
import time
import os
import threading
from collections import OrderedDict
from dataclasses import dataclass
from typing import Any, Callable, Protocol, TypeVar

import numpy as np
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
    for client in [*_clients.values(), *list(_session_clients.values())[-1:]]:
        check = getattr(client, "is_transient", None)
        if check and check(e):
            return True
    status = getattr(e, "status_code", None)
    return isinstance(status, int) and (status in (408, 409, 429) or status >= 500)


def _blob_dir():
    from .config import DATA_DIR

    return DATA_DIR / "blobs"


def _record(x):
    """A request as it is stored: identical to what was sent, except that file bytes become a hash into the blob folder."""
    import hashlib

    if isinstance(x, dict):
        if x.get("type") == "base64" and isinstance(x.get("data"), str):
            sha = hashlib.sha256(x["data"].encode()).hexdigest()
            try:
                d = _blob_dir()
                d.mkdir(parents=True, exist_ok=True)
                if not (d / sha).exists():
                    (d / sha).write_text(x["data"])
            except OSError:
                pass
            return {**{k: v for k, v in x.items() if k != "data"}, "blob": sha, "chars": len(x["data"])}
        return {k: _record(v) for k, v in x.items()}
    if isinstance(x, (list, tuple)):
        return [_record(v) for v in x]
    if isinstance(x, type):
        return f"{x.__module__}:{x.__qualname__}"  # the output schema, by import path
    if hasattr(x, "model_dump"):
        return x.model_dump(mode="json")
    return x


def restore(x):
    """The inverse of ``_record``: put file bytes and the output schema back so the request can be sent again."""
    import importlib

    if isinstance(x, dict):
        if "blob" in x and x.get("type") == "base64":
            data = (_blob_dir() / x["blob"]).read_text()
            return {**{k: v for k, v in x.items() if k not in ("blob", "chars")}, "data": data}
        out = {k: restore(v) for k, v in x.items()}
        if isinstance(out.get("output"), str) and ":" in out["output"]:
            mod, name = out["output"].split(":", 1)
            out["output"] = getattr(importlib.import_module(mod), name)
        return out
    if isinstance(x, list):
        return [restore(v) for v in x]
    return x


def _response(out):
    if hasattr(out, "model_dump"):
        try:
            return out.model_dump(mode="json")
        except Exception:
            pass
    content = getattr(out, "content", None)
    if content is not None:
        return {"content": [b.model_dump(mode="json") if hasattr(b, "model_dump") else b for b in content]}
    return out if isinstance(out, (dict, list)) else {"repr": repr(out)[:2000]}


def _call(kind: str, model: str, fn, request: dict | None = None):
    """One model call with bounded retries. Every attempt, successful or not, lands in the run trace.

    Transient failures back off and retry; anything else (bad request, bad key, a refusal, output that
    does not parse) fails at once, because repeating it would only repeat the answer.
    """
    import random

    from . import trace

    t = trace.current()
    req = _record(request) if request is not None and t.persist else None
    for attempt in range(1, MAX_ATTEMPTS + 1):
        t0 = time.perf_counter()
        try:
            out, stats = fn()
        except Exception as e:
            ms = int((time.perf_counter() - t0) * 1000)
            err = f"{type(e).__name__}: {e}"[:300]
            if req is not None:
                t.call(kind=kind, model=model, attempt=attempt, latency_ms=ms, request=req, error=err,
                       status="retry" if is_transient(e) and attempt < MAX_ATTEMPTS else "error")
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
        if req is not None:
            t.call(kind=kind, model=model, attempt=attempt, status="ok", latency_ms=stats.latency_ms, request=req,
                   response=_response(out), input_tokens=stats.input_tokens, output_tokens=stats.output_tokens,
                   cost_usd=round(stats.cost_usd, 6))
        return out, stats


def fallbacks() -> dict[str, str]:
    """``DOCINTEL_FALLBACKS="model-a=model-b,model-c=other:model-d"``: where a job goes when its model is down."""
    pairs = (p.split("=", 1) for p in os.getenv("DOCINTEL_FALLBACKS", "").split(",") if "=" in p)
    return {a.strip(): b.strip() for a, b in pairs}


def _with_failover(kind: str, kw: dict):
    """Try the configured model; if it is still failing after the retries, send the same request to its stand-in.

    Only an outage moves a job (timeouts, rate limits, server errors). A refusal or unusable output does not,
    because a different model answering a question the first one declined is a quality decision, not a recovery.
    """
    from . import trace

    model = kw["model"]
    try:
        client = get_client(model)
        return _call(kind, model, lambda: getattr(client, kind)(**{**kw, "model": model_name(model)}), kw)
    except TransientLLMError as e:
        other = fallbacks().get(model)
        if not other:
            raise
        trace.current().event("llm.failover", "info", model=model, to=other, because=str(e)[:200])
        client = get_client(other)
        return _call(kind, other, lambda: getattr(client, kind)(**{**kw, "model": model_name(other)}), {**kw, "model": other})


def parse(**kw):
    """Structured output from the configured client, with retries, failover and tracing."""
    return _with_failover("parse", kw)


def chat(**kw):
    """One turn of a tool-using conversation, with retries, failover and tracing."""
    return _with_failover("chat", kw)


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
    def __init__(self, api_key: str | None = None) -> None:
        import anthropic  # imported here so the core does not depend on any one vendor's SDK

        self._sdk = anthropic
        # retries are ours, so they are logged. api_key None means the environment variable.
        self._client = anthropic.Anthropic(api_key=api_key, max_retries=0, timeout=300)

    def check(self) -> None:
        """One cheap call that fails on a bad key: list a single model."""
        self._client.models.list(limit=1)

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

_PROVIDERS: dict[str, Callable[..., LLMClient]] = {"anthropic": AnthropicLLM}  # factory(api_key=None)
_PREFIXES: dict[str, str] = {"claude-": "anthropic"}  # bare model names that imply a provider
_KEY_ENV: dict[str, str] = {"anthropic": "ANTHROPIC_API_KEY"}  # the variable each adapter reads its key from
_clients: dict[str, LLMClient] = {}
_override: LLMClient | None = None


# --------------------------------------------------------------------------- #
# Keys a person brought with them (the hosted demo)
# --------------------------------------------------------------------------- #
# On the hosted app each signed-in browser can bring its own model key. The API puts it here for the length of one
# request (and copies it into any background work that request starts); it is never written to disk, the database
# or a trace. With no key here, the provider's environment variable is used, as on a laptop.

_session_keys: contextvars.ContextVar[dict[str, str] | None] = contextvars.ContextVar("docintel_model_keys", default=None)
_session_clients: "OrderedDict[tuple[str, str], LLMClient]" = OrderedDict()
_session_lock = threading.Lock()
MAX_SESSION_CLIENTS = 64


def use_keys(keys: dict[str, str] | None) -> contextvars.Token:
    """Model keys for the current request, by provider: ``{"anthropic": "..."}``. Returns a token for ``reset_keys``."""
    return _session_keys.set({k: v for k, v in (keys or {}).items() if v} or None)


def reset_keys(token: contextvars.Token) -> None:
    _session_keys.reset(token)


def session_key(provider: str) -> str | None:
    return (_session_keys.get() or {}).get(provider)


def key_source(model: str = "") -> str | None:
    """Where the key for ``model``'s provider comes from: "session", "server" or None (no key)."""
    from .config import settings

    name = provider_of(model or settings.models.extract)
    if session_key(name):
        return "session"
    env = _KEY_ENV.get(name)
    return "server" if env and os.getenv(env) else None


def has_key(model: str = "") -> bool:
    """Whether the provider that serves ``model`` (default: the extraction route) has a key: brought or configured."""
    return key_source(model) is not None


def check_key(provider: str, key: str) -> None:
    """Raise if ``key`` does not work for ``provider``. One call that costs nothing (a model listing)."""
    if provider not in _PROVIDERS:
        raise LLMError(f"unknown provider '{provider}'")
    client = _PROVIDERS[provider](api_key=key)
    check = getattr(client, "check", None)
    if check is None:
        raise LLMError(f"provider '{provider}' cannot check a key")
    check()


def _session_client(name: str, key: str) -> LLMClient:
    """One client per brought key, kept by a hash of the key (the key itself is not a dictionary key anywhere)."""
    ident = (name, hashlib.sha256(key.encode()).hexdigest())
    with _session_lock:
        client = _session_clients.get(ident)
        if client is None:
            client = _session_clients[ident] = _PROVIDERS[name](api_key=key)
            while len(_session_clients) > MAX_SESSION_CLIENTS:
                _session_clients.popitem(last=False)
        else:
            _session_clients.move_to_end(ident)
        return client


def register_provider(name: str, factory: Callable[[], LLMClient], prefixes: tuple[str, ...] = (),
                      prices: dict[str, tuple[float, float]] | None = None, key_env: str | None = None) -> None:
    """Add a vendor: a factory for its adapter, the bare-name prefixes that imply it, its prices and its key variable."""
    _PROVIDERS[name] = factory
    if key_env:
        _KEY_ENV[name] = key_env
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
    key = session_key(name)
    if key:
        return _session_client(name, key)
    from .config import settings

    if settings.hosted and not os.getenv(_KEY_ENV.get(name, ""), ""):
        raise LLMError("No model key yet. Add your own under Account (bottom left); it is kept only for your session.")
    if name not in _clients:
        _clients[name] = _PROVIDERS[name]()
    return _clients[name]


def set_client(client: LLMClient | None) -> None:
    """Inject a fake for every provider (tests) or go back to the real ones (None)."""
    global _override
    _override = client


# --------------------------------------------------------------------------- #
# Embeddings: the same idea as the chat providers. Local by default, swappable, optional
# --------------------------------------------------------------------------- #


class Embedder(Protocol):
    name: str

    def embed_documents(self, texts: list[str]) -> np.ndarray: ...   # (n, d) float32, unit length
    def embed_query(self, text: str) -> np.ndarray: ...              # (d,) float32, unit length


def _unit(m: np.ndarray) -> np.ndarray:
    m = np.asarray(m, dtype=np.float32)
    n = np.linalg.norm(m, axis=-1, keepdims=True)
    return m / np.where(n == 0, 1, n)


class LocalEmbedder:
    """A small open model run on this machine (ONNX, CPU). No key, nothing leaves the machine."""

    def __init__(self, model: str) -> None:
        from fastembed import TextEmbedding  # optional dependency; downloaded model is cached after first use

        self.name = f"local:{model}"
        self._m = TextEmbedding(model)

    def embed_documents(self, texts: list[str]) -> np.ndarray:
        return _unit(np.array(list(self._m.passage_embed(texts))))

    def embed_query(self, text: str) -> np.ndarray:
        return _unit(np.array(list(self._m.query_embed([text]))[0]))


_FACTORIES: dict[str, Callable[[str], Embedder]] = {"local": LocalEmbedder}
_embedder: Embedder | None = None
_embedder_error: str | None = None
_forced = False
_embed_lock = threading.Lock()


def register_embedder(provider: str, factory: Callable[[str], Embedder]) -> None:
    """Add a hosted embedding provider: ``DOCINTEL_EMBED_MODEL=<provider>:<model>`` then selects it."""
    _FACTORIES[provider] = factory


def set_embedder(e: Embedder | None) -> None:
    """Inject an embedder (tests), or None to go back to the configured one."""
    global _embedder, _embedder_error, _forced
    _embedder, _embedder_error, _forced = e, None, e is not None


def embed_model() -> str:
    from .config import settings

    return settings.models.embed


def get_embedder() -> Embedder | None:
    """The configured embedder, or None when embeddings are off or cannot load (search then uses keywords only)."""
    global _embedder, _embedder_error
    if _embedder is not None or _forced:
        return _embedder
    spec = embed_model()
    if spec.lower() in ("", "none", "off") or _embedder_error:
        return None
    with _embed_lock:
        if _embedder is None and not _embedder_error:
            provider, _, model = spec.partition(":")
            try:
                if provider not in _FACTORIES:
                    raise ValueError(f"no embedding provider '{provider}' (known: {sorted(_FACTORIES)})")
                t0 = time.perf_counter()
                _embedder = _FACTORIES[provider](model)
                try:  # tracing the load must never be what stops the model being used
                    from . import trace

                    trace.current().event("llm.embed_load", "ok", int((time.perf_counter() - t0) * 1000), model=spec)
                except Exception:
                    pass
            except Exception as e:  # not installed, no network for the first download, bad name
                _embedder_error = f"{type(e).__name__}: {e}"[:300]
    return _embedder


def embedding_status() -> dict:
    e = get_embedder()
    return {"model": e.name if e else None, "configured": embed_model(), "error": _embedder_error}
