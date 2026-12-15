"""Replay a recorded model call: send the exact same request again, to the same model or a different one.

Every model call is stored with its full input (``model_calls``), so a result can be reproduced after the fact,
and the same input can be put to another model to see what it would have said and what it would have cost.

    python -m docintel.replay --list                 # recent calls
    python -m docintel.replay 412                    # run call 412 again as it was
    python -m docintel.replay 412 --model other:m    # same input, another model
"""

from __future__ import annotations

import argparse
import json

from sqlalchemy import select

from . import llm, trace
from .db import ModelCall, init_db, session_scope


def calls(limit: int = 50, trace_id: str | None = None) -> list[dict]:
    with session_scope() as s:
        q = select(ModelCall).order_by(ModelCall.id.desc()).limit(limit)
        if trace_id:
            q = select(ModelCall).where(ModelCall.trace_id == trace_id).order_by(ModelCall.seq)
        return [_row(c) for c in s.scalars(q)]


def _row(c: ModelCall, full: bool = False) -> dict:
    from .config import model_tier

    d = {"id": c.id, "trace_id": c.trace_id, "workflow": c.workflow, "step": c.step, "kind": c.kind, "model": c.model,
         "tier": model_tier(c.model), "attempt": c.attempt, "status": c.status, "at": c.at, "latency_ms": c.latency_ms,
         "input_tokens": c.input_tokens, "output_tokens": c.output_tokens, "cost_usd": c.cost_usd, "error": c.error,
         "replay_of": c.replay_of}
    if full:
        d.update(request=c.request, response=c.response)
    return d


def get(call_id: int) -> dict | None:
    with session_scope() as s:
        c = s.get(ModelCall, call_id)
        return _row(c, full=True) if c else None


def diff(a, b, path: str = "") -> list[str]:
    """Where two responses differ, as readable paths. Order of list items matters, as it does to the pipeline."""
    if isinstance(a, dict) and isinstance(b, dict):
        return [d for k in sorted(set(a) | set(b)) for d in diff(a.get(k), b.get(k), f"{path}.{k}" if path else k)]
    if isinstance(a, list) and isinstance(b, list):
        out = [d for i, (x, y) in enumerate(zip(a, b)) for d in diff(x, y, f"{path}[{i}]")]
        return out + ([f"{path}: {len(a)} items before, {len(b)} now"] if len(a) != len(b) else [])
    return [] if a == b else [f"{path}: {json.dumps(a, default=str)[:120]} -> {json.dumps(b, default=str)[:120]}"]


def replay(call_id: int, model: str | None = None) -> dict:
    """Send a stored request again. The new call is itself traced and stored, linked to the one it re-ran."""
    orig = get(call_id)
    if orig is None:
        raise LookupError(f"no model call {call_id}")
    kw = llm.restore(orig["request"])
    kw["model"] = model or orig["model"]
    with trace.start("replay", f"call {call_id} on {kw['model']}") as t:
        out, stats = (llm.parse if orig["kind"] == "parse" else llm.chat)(**kw)
        for c in t.calls:
            c["replay_of"] = call_id
    new = llm._response(out)
    return {"replay_of": call_id, "trace_id": t.id,
            "before": {k: orig[k] for k in ("model", "latency_ms", "input_tokens", "output_tokens", "cost_usd")},
            "now": {"model": kw["model"], "latency_ms": stats.latency_ms, "input_tokens": stats.input_tokens,
                    "output_tokens": stats.output_tokens, "cost_usd": round(stats.cost_usd, 6)},
            "same_output": new == orig["response"], "differences": diff(orig["response"], new)[:50], "response": new}


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("call_id", nargs="?", type=int)
    ap.add_argument("--model", help="send the same input to this model instead")
    ap.add_argument("--list", action="store_true")
    a = ap.parse_args()
    init_db()
    if a.list or a.call_id is None:
        for c in calls(40):
            print(f"{c['id']:>6}  {c['at']:%m-%d %H:%M}  {c['workflow']:<8} {(c['step'] or ''):<22} {c['model']:<24} {c['status']:<6}"
                  f" {c['latency_ms'] or 0:>6} ms  ${c['cost_usd'] or 0:.4f}")
        return
    r = replay(a.call_id, a.model)
    print(json.dumps({k: v for k, v in r.items() if k != "response"}, indent=2, default=str))


if __name__ == "__main__":
    main()
