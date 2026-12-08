"""Read side of the run traces: what ran, how it went, what it cost. Plain dicts, so any UI or API can serve them."""

from __future__ import annotations

from collections import defaultdict

from sqlalchemy import select

from .db import TraceEvent, session_scope


def _nested(e: TraceEvent, events: list[TraceEvent]) -> bool:
    """A model call made inside a pipeline step is already counted in that step's time."""
    return e.name.startswith("llm.") and events[0].kind == "ingest"


def _summarise(events: list[TraceEvent]) -> dict:
    first = events[0]
    llm = [e for e in events if e.name.startswith("llm.")]
    errors = [e for e in events if e.status == "error"]
    final = events[-1]
    outcome = "failed" if final.status == "error" or final.name == "failed" else "ok"
    if outcome == "ok" and (errors or any(e.status == "retry" for e in events)):
        outcome = "recovered"  # something went wrong on the way and the harness dealt with it
    spans = [e for e in events if not e.name.startswith("llm.") and e.duration_ms is not None]
    return {
        "trace_id": first.trace_id, "kind": first.kind, "label": first.label, "document_id": first.document_id,
        "at": first.at, "outcome": outcome, "steps": len(events),
        "duration_ms": (first.detail or {}).get("wall_ms") or sum(e.duration_ms or 0 for e in spans + llm if not _nested(e, events)),
        "llm_calls": sum(e.status == "ok" for e in llm),
        "retries": sum(e.status == "retry" for e in events),
        "errors": len(errors),
        "input_tokens": sum((e.detail or {}).get("input_tokens", 0) for e in llm),
        "output_tokens": sum((e.detail or {}).get("output_tokens", 0) for e in llm),
        "cost_usd": sum((e.detail or {}).get("cost_usd", 0.0) for e in llm),
        "error": next(((e.detail or {}).get("error") for e in reversed(errors)), None),
    }


def runs(limit: int = 200, kind: str | None = None) -> list[dict]:
    """Most recent runs first."""
    with session_scope() as s:
        q = select(TraceEvent).order_by(TraceEvent.id.desc()).limit(limit * 40)
        if kind:
            q = q.where(TraceEvent.kind == kind)
        by_trace: dict[str, list[TraceEvent]] = defaultdict(list)
        for e in s.scalars(q):
            by_trace[e.trace_id].append(e)
        out = [_summarise(sorted(ev, key=lambda e: e.seq)) for ev in by_trace.values() if any(e.seq == 0 for e in ev)]
    return sorted(out, key=lambda r: r["at"], reverse=True)[:limit]


def run_events(trace_id: str) -> list[dict]:
    with session_scope() as s:
        return [{"seq": e.seq, "step": e.name, "status": e.status, "duration_ms": e.duration_ms, "detail": e.detail or {}}
                for e in s.scalars(select(TraceEvent).where(TraceEvent.trace_id == trace_id).order_by(TraceEvent.seq))]


def summary(rs: list[dict] | None = None) -> dict:
    rs = runs(1000) if rs is None else rs
    n = len(rs)
    lat = sorted(r["duration_ms"] for r in rs)
    pct = lambda p: lat[min(n - 1, int(p * n))] if n else 0
    return {
        "runs": n,
        "ok": sum(r["outcome"] == "ok" for r in rs),
        "recovered": sum(r["outcome"] == "recovered" for r in rs),
        "failed": sum(r["outcome"] == "failed" for r in rs),
        "retries": sum(r["retries"] for r in rs),
        "llm_calls": sum(r["llm_calls"] for r in rs),
        "cost_usd": sum(r["cost_usd"] for r in rs),
        "p50_ms": pct(0.5), "p95_ms": pct(0.95),
    }


def error_breakdown(rs: list[dict] | None = None) -> list[dict]:
    """Which step went wrong how often, across runs: where to look first."""
    rs = runs(1000) if rs is None else rs
    ids = [r["trace_id"] for r in rs]
    counts: dict[tuple, dict] = {}
    with session_scope() as s:
        for e in s.scalars(select(TraceEvent).where(TraceEvent.trace_id.in_(ids), TraceEvent.status.in_(["error", "retry"]))):
            c = counts.setdefault((e.name, e.status), {"step": e.name, "status": e.status, "count": 0, "example": ""})
            c["count"] += 1
            c["example"] = c["example"] or str((e.detail or {}).get("error") or (e.detail or {}).get("because") or "")[:160]
    return sorted(counts.values(), key=lambda c: -c["count"])


def workflows(rs: list[dict] | None = None) -> list[dict]:
    """Cost and latency per kind of work (a document read, a question answered), which is how the spend is budgeted."""
    rs = runs(1000) if rs is None else rs
    by: dict[str, list[dict]] = defaultdict(list)
    for r in rs:
        by[r["kind"]].append(r)
    out = []
    for kind, g in by.items():
        lat = sorted(r["duration_ms"] for r in g)
        cost = sum(r["cost_usd"] for r in g)
        out.append({"workflow": kind, "runs": len(g), "cost_usd": cost, "cost_per_run": cost / len(g),
                    "llm_calls_per_run": sum(r["llm_calls"] for r in g) / len(g), "failed": sum(r["outcome"] == "failed" for r in g),
                    "p50_ms": lat[len(lat) // 2], "p95_ms": lat[min(len(lat) - 1, int(0.95 * len(lat)))]})
    return sorted(out, key=lambda w: -w["cost_usd"])


def steps() -> list[dict]:
    """The same spend cut by pipeline step and model: where the money and the waiting go."""
    from .db import ModelCall

    by: dict[tuple, dict] = {}
    with session_scope() as s:
        for c in s.scalars(select(ModelCall)):
            d = by.setdefault((c.workflow, c.step or "", c.model), {"workflow": c.workflow, "step": c.step or "", "model": c.model,
                                                                    "calls": 0, "failed": 0, "cost_usd": 0.0, "ms": []})
            d["calls"] += 1
            d["failed"] += c.status != "ok"
            d["cost_usd"] += c.cost_usd or 0.0
            d["ms"].append(c.latency_ms or 0)
    out = []
    for d in by.values():
        ms = sorted(d.pop("ms"))
        out.append({**d, "cost_per_call": d["cost_usd"] / d["calls"], "p50_ms": ms[len(ms) // 2]})
    return sorted(out, key=lambda d: -d["cost_usd"])
