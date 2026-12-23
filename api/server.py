"""HTTP API and web app.  Run with:  uvicorn api.server:app --port 8000   (or: make web)

Thin by design: every endpoint returns what docintel already computes. The React app in web/ is built
to web/dist and served from here, so one process serves both.
"""

from __future__ import annotations

import contextvars
import json
import math
import os
import queue
import re
import threading
from contextlib import asynccontextmanager
from datetime import date, datetime
from pathlib import Path

import pandas as pd
from fastapi import FastAPI, HTTPException, UploadFile
from fastapi.responses import FileResponse, Response, StreamingResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel
from sqlalchemy import func, select

from docintel import llm, monitor, observe
from docintel import public as public_docs
from docintel.config import ROOT, hide_model_names, settings
from docintel.explore import DEFAULT_QUESTIONS, popular_questions, suggest_followups
from docintel.db import Document, ExtractionRun, Fact, Flag, Fund, get_state, init_db, session_scope
from docintel.normalize import format_value
from docintel.query import (ask, current_facts, facts_frame, tool_compare_funds, tool_correlation, tool_data_coverage,
                            tool_fund_terms, tool_reported_vs_computed)
from docintel.schemas import METRICS
from docintel.views import glance_frame

init_db()


@asynccontextmanager
async def lifespan(_: FastAPI):
    if settings.hosted:  # nobody's Google sign-in is here yet: a watcher starts when a signed-in browser picks a folder
        from docintel.sync import set_watched_folders

        with session_scope() as s:
            set_watched_folders(s, [])
    sync()  # start watching the Drive folder

    def index():  # passages and vectors for search, off the request path
        try:
            from docintel.retrieve import sync_index

            sync_index()
        except Exception:
            pass

    threading.Thread(target=index, daemon=True).start()
    yield


app = FastAPI(title="Fund Document Intelligence", lifespan=lifespan)
if settings.hosted:  # sign-in, keys and Google sign-in per browser (api/hosted.py); its routes go first
    from api import hosted

    app.add_middleware(hosted.SessionMiddleware)
    app.include_router(hosted.router)
LABELS = {k: v.label for k, v in METRICS.items()}
_sync = None
_jobs: dict[str, dict] = {}


def sync():
    global _sync
    if _sync is None and os.getenv("DOCINTEL_NO_SYNC") != "1" and not settings.hosted:
        from docintel.sync import BackgroundSync

        _sync = BackgroundSync()
    return _sync


def clean(x, raw: bool = False):
    """JSON-safe: NaN to null, dates to ISO strings, numpy scalars to Python. Model ids become tiers ("mid model")
    everywhere the app shows them; ``raw`` keeps them, for the call-replay endpoints that need the real id."""
    if isinstance(x, dict):
        return {str(k): clean(v, raw) for k, v in x.items()}
    if isinstance(x, (list, tuple, set)):
        return [clean(v, raw) for v in x]
    if isinstance(x, str):
        return x if raw else hide_model_names(x)
    if isinstance(x, (datetime, date, pd.Timestamp, pd.Period)):
        return str(x) if isinstance(x, pd.Period) else x.isoformat()
    if hasattr(x, "item") and not isinstance(x, (str, bytes)):
        x = x.item()
    if isinstance(x, float) and (math.isnan(x) or math.isinf(x)):
        return None
    return x


def counts() -> dict:
    with session_scope() as s:
        return {
            "documents": s.scalar(select(func.count()).select_from(Document).where(Document.status != "superseded")),
            "funds": s.scalar(select(func.count()).select_from(Fund)),
            "accepted": s.scalar(select(func.count()).select_from(Fact).where(Fact.status == "accepted")),
            "review": s.scalar(select(func.count()).select_from(Fact).where(Fact.status == "needs_review")),
            "cost_usd": s.scalar(select(func.coalesce(func.sum(ExtractionRun.cost_usd), 0.0))),
            "flags_open": s.scalar(select(func.count()).select_from(Flag).where(Flag.status == "open")),
        }


def documents() -> list[dict]:
    with session_scope() as s:
        rows = s.execute(
            select(Document.id, Document.name, Document.source, Document.status, Document.doc_type, Document.as_of_date,
                   Document.ingested_at, Document.source_id, Document.error, Document.attempts,
                   select(func.count()).where(Fact.document_id == Document.id).scalar_subquery(),
                   select(func.coalesce(func.sum(ExtractionRun.cost_usd), 0.0)).where(ExtractionRun.document_id == Document.id).scalar_subquery())
            .where(Document.status != "superseded").order_by(Document.ingested_at.desc())).all()
    keys = ["id", "name", "source", "status", "doc_type", "as_of", "ingested_at", "source_id", "error", "attempts", "values", "cost_usd"]
    out = [dict(zip(keys, r)) for r in rows]
    for d in out:  # a real, publicly available document: where it came from, so anyone can check it
        d["public"] = public_docs.info(d["source"], d.pop("source_id"))
    return out


def public_funds() -> set[str]:
    """Funds whose values come from a real public document (the rest of the demo is synthetic)."""
    with session_scope() as s:
        return set(s.scalars(select(Fund.name).join(Fact, Fact.fund_id == Fund.id).join(Document, Fact.document_id == Document.id)
                             .where(Document.source == public_docs.SOURCE, Document.status != "superseded").distinct()))


def alert_dicts() -> list[dict]:
    return [a.to_dict() for a in monitor.all_alerts()]


@app.get("/api/overview")
def overview():
    c = counts()
    cur = current_facts(facts_frame(False))
    alerts = alert_dicts() if not cur.empty else []
    glance, latest = glance_frame(cur)
    from docintel.sync import watched_folders

    with session_scope() as s:
        ids = watched_folders(s)
        last = get_state(s, "last_sync:gdrive")
    folder = ids[0] if ids else None
    rs = observe.runs(300)
    return clean({
        "counts": c, "alerts": alerts[:4], "alert_count": len(alerts), "high_alerts": sum(a["severity"] == "high" for a in alerts),
        "latest_month": latest.strftime("%B %Y") if latest is not None else None,
        "funds": [] if glance.empty else glance.rename(columns={
            "Fund": "fund", "Strategy": "strategy", "Latest month": "latest_month", "Return %": "return_pct", "YTD %": "ytd_pct",
            "Last 12 months": "last_12", "Fund AUM": "aum", "Months behind": "months_behind"}).assign(
            public=lambda x: x["fund"].isin(public_funds())).to_dict("records"),
        "documents": documents()[:6],
        "sync": {"folder": folder, "folders": len(ids), "last": last, "interval": settings.watch_poll_seconds, "error": getattr(_sync, "last_error", None),
                 **(_sync.status() if _sync else {})},
        "runs": observe.summary(rs),
        "has_key": llm.has_key(),
        "hosted": settings.hosted,
    })


@app.get("/api/metrics")
def metrics():
    return [{"key": k, "label": v.label, "kind": v.kind.value} for k, v in METRICS.items()]


@app.get("/api/facts")
def facts(metric: str = "monthly_return", include_review: bool = False):
    df = current_facts(facts_frame(include_review))
    if df.empty:
        return {"rows": [], "metrics": []}
    present = sorted(df["metric"].unique())
    sel = df[df["metric"] == metric]
    rows = [{"id": int(r.fact_id), "fund": r.fund, "share_class": r.share_class or "", "period": r.period_end, "value": r.value,
             "text": r.text_value, "display": format_value(metric, r.value, r.text_value), "estimate": bool(r.is_estimate),
             "conflict": bool(r.conflict), "status": r.status, "document": r.document, "page": r.page, "currency": r.currency}
            for r in sel.sort_values(["fund", "share_class", "period_end"]).itertuples()]
    return clean({"rows": rows, "metrics": [{"key": m, "label": LABELS[m]} for m in present], "kind": METRICS[metric].kind.value})


@app.get("/api/facts/{fact_id}")
def fact(fact_id: int):
    with session_scope() as s:
        f = s.get(Fact, fact_id)
        if f is None:
            raise HTTPException(404)
        path = f.document.raw_bytes_path
        return clean({
            "id": f.id, "fund": f.fund.name, "share_class": f.share_class or "", "metric": f.metric, "metric_label": LABELS[f.metric],
            "period": f.period_end, "display": format_value(f.metric, f.value, f.text_value), "printed": f.value_as_printed,
            "estimate": f.is_estimate, "status": f.status, "document": f.document.name, "document_id": f.document_id, "page": f.page,
            "quote": f.source_quote, "reviewed": bool(f.reviewed_by_human), "value": f.value, "text": f.text_value,
            "allowed": METRICS[f.metric].allowed or None,
            "checks": [{"check": k, "ok": v["ok"], "detail": v.get("detail", "")} for k, v in (f.checks or {}).items()],
            "has_page_image": bool(path and f.document.name.lower().endswith(".pdf") and f.page and Path(path).exists()),
            "open_flag": _open_flag_id(s, "ReportedValue", f.id),
        })


def _open_flag_id(s, object_type: str, object_id: int) -> int | None:
    from docintel.feedback import open_flag

    f = open_flag(s, object_type, object_id)
    return f.id if f else None


@app.get("/api/facts/{fact_id}/page.png")
def fact_page(fact_id: int, crop: bool = True):
    from docintel.highlight import page_png

    with session_scope() as s:
        f = s.get(Fact, fact_id)
        if f is None or not f.document.raw_bytes_path or not f.page:
            raise HTTPException(404)
        args = (f.document.raw_bytes_path, int(f.page), f.source_quote or "", f.value_as_printed or "")
    shot = page_png(*args, crop=crop) if Path(args[0]).exists() else None
    if not shot:
        raise HTTPException(404)
    return Response(shot[0], media_type="image/png", headers={"X-Highlighted": "1" if shot[1] else "0"})


@app.get("/api/compare")
def compare(funds: str | None = None, start: str | None = None, end: str | None = None):
    picked = [f for f in (funds or "").split("|") if f] or None
    df = current_facts(facts_frame(False))
    if df.empty or "monthly_return" not in set(df["metric"]):
        return {"empty": True}
    months = [str(m) for m in sorted({pd.Period(d, "M") for d in df.loc[df["metric"] == "monthly_return", "period_end"]})]
    res = tool_compare_funds(picked, start, end).data
    custom = bool(start or end)
    return clean({
        "all_funds": sorted(df["fund"].unique()), "months": months, "scorecard": res,
        "correlation": [p for p in tool_correlation(picked, start if custom else None, end if custom else None).data["pairs"]
                        if p["correlation"] is not None],
        "reported": [{**c, "metric_label": LABELS[c["metric"]],
                      "reported_display": format_value(c["metric"], c["reported"]) if c["metric"] != "sharpe_ratio" else f"{c['reported']:.2f}",
                      "computed_display": format_value(c["metric"], c["computed"]) if c["metric"] != "sharpe_ratio" else f"{c['computed']:.2f}"}
                     for c in tool_reported_vs_computed(picked).data["checks"]],
        "terms": tool_fund_terms(picked).data["funds"], "term_labels": LABELS,
        "coverage": tool_data_coverage(picked).data["funds"],
    })


@app.get("/api/alerts")
def alerts():
    out = alert_dicts()
    ids = {i for a in out for i in a["fact_ids"]}
    ev = {}
    with session_scope() as s:
        for f in s.scalars(select(Fact).where(Fact.id.in_(ids))) if ids else []:
            ev[f.id] = {"id": f.id, "metric": LABELS[f.metric], "period": f.period_end, "estimate": f.is_estimate,
                        "display": format_value(f.metric, f.value, f.text_value), "document": f.document.name, "page": f.page,
                        "quote": f.source_quote}
    for a in out:
        a["evidence"] = [ev[i] for i in a["fact_ids"] if i in ev]
    rules = {k: v for k, v in monitor.RULES.items() if k != "manager_statement" or any(a["rule"] == k for a in out)}
    return clean({"alerts": out, "rules": rules,
                  "thresholds": {"outlier_z": monitor.OUTLIER_Z, "revision_bp": monitor.REVISION_MIN * 1e4,
                                 "aum_drop": monitor.AUM_DROP_MIN, "stale_months": monitor.STALE_MONTHS}})


class Question(BaseModel):
    question: str
    history: list[dict] = []


def _answer_payload(a) -> dict:
    df = facts_frame(True)
    src = df[df["fact_id"].isin(a.fact_ids[:400])]
    sources = [{"id": int(r.fact_id), "fund": r.fund, "metric": LABELS[r.metric], "period": r.period_end,
                "display": format_value(r.metric, r.value, r.text_value), "document": r.document, "page": r.page, "quote": r.quote}
               for r in src.itertuples()]
    charts = [t["output"]["chart"] for t in a.trace if t["tool"] == "chart" and isinstance(t["output"], dict)
              and "chart" in t["output"]][:3]
    docs = [{k: v for k, v in h.items() if k != "passage"}
            for t in a.trace if t["tool"] == "search_documents" for h in t["output"].get("results", [])][:5]
    said = {}
    for tr in a.trace:
        if tr["tool"] == "manager_statements" and isinstance(tr["output"], dict):
            for st in tr["output"].get("statements", []):
                said[st["cite"]] = {**st, "id": int(st["cite"][2:-1])}
    cited = {int(x) for x in re.findall(r"\bS(\d+)\b", " ".join(re.findall(r"\[[^\]]*\]", a.text)))}
    statements = [v for v in said.values() if v["id"] in cited] or list(said.values())[:12]
    return clean({"text": a.text, "sources": sources, "statements": statements, "cost_usd": a.cost_usd, "charts": charts, "documents": docs,
                  "numbers_checked": a.numbers_checked, "unverified": a.unverified, "corrected": a.corrected,
                  "tools": [{"tool": t["tool"], "input": t["input"], "fact_ids": len(t["fact_ids"]),
                             "output": str(t["output"])[:1500]} for t in a.trace],
                  "trace_for_followups": [{"tool": t["tool"], "input": t["input"],
                                           "output": {k: v for k, v in t["output"].items() if k in ("ranking", "rows", "funds")}
                                           if isinstance(t["output"], dict) else {}} for t in a.trace]})


@app.post("/api/ask")
def ask_endpoint(q: Question):
    try:
        a = ask(q.question, history=q.history)
    except Exception as e:
        raise HTTPException(502, f"{type(e).__name__}: {e}")
    return _answer_payload(a)


@app.post("/api/ask/stream")
def ask_stream(q: Question):
    """Server-sent events: one per tool call as it happens, then the full answer."""
    import queue
    import threading

    events: queue.Queue = queue.Queue()

    def run():
        try:
            a = ask(q.question, history=q.history, on_event=events.put)
            events.put({"type": "answer", "answer": _answer_payload(a)})
        except Exception as e:  # reported to the page, which shows it in place of the answer
            events.put({"type": "error", "error": f"{type(e).__name__}: {e}"})
        events.put(None)

    threading.Thread(target=contextvars.copy_context().run, args=(run,), daemon=True).start()  # with this request's key

    def gen():
        while (e := events.get()) is not None:
            yield f"data: {json.dumps(e, default=str)}\n\n"

    return StreamingResponse(gen(), media_type="text/event-stream", headers={"Cache-Control": "no-cache"})


class FollowupRequest(BaseModel):
    question: str
    answer: str
    tools: list[dict] = []
    history: list[str] = []


@app.post("/api/ask/followups")
def followups(r: FollowupRequest):
    return suggest_followups(r.question, r.answer, r.tools, r.history)


@app.get("/api/ask/suggestions")
def suggestions():
    """Starter questions: what people ask most, topped up with defaults."""
    pop = [p["question"] for p in popular_questions(6)]
    out = list(dict.fromkeys(pop + DEFAULT_QUESTIONS))[:6]
    return {"questions": out, "popular": len(pop)}


@app.get("/api/search")
def search(q: str, limit: int = 8, mode: str = "hybrid"):
    """Global search: funds by name; passages by keyword and by meaning, merged (docintel/retrieve.py)."""
    from docintel.retrieve import search as passages

    q = q.strip()
    if not q:
        return {"funds": [], "documents": [], "searched_by": []}
    df = current_facts(facts_frame(False))
    funds = []
    if not df.empty:
        from rapidfuzz import fuzz, process
        from rapidfuzz.utils import default_process

        names = df.drop_duplicates("fund_id").set_index("fund_id")["fund"].to_dict()
        for name, score, fid in process.extract(q, names, scorer=fuzz.WRatio, processor=default_process, limit=5):
            if score >= 60:
                g = df[df["fund_id"] == fid]
                funds.append({"fund": name, "score": round(score), "values": int(len(g)),
                              "last_period": max(g["period_end"]).isoformat()})
    r = passages(q, limit=limit, mode=mode if mode in ("hybrid", "keyword", "meaning") else "hybrid", per_document=1)
    return clean({"funds": funds, "documents": r["results"], "searched_by": r["arms"], "note": r.get("note")})


@app.get("/api/search/status")
def search_status():
    """What the passage index holds and which embedding model, if any, is in use."""
    from docintel.db import Chunk
    from docintel.llm import embedding_status

    with session_scope() as s:
        n = s.scalar(select(func.count(Chunk.id))) or 0
        e = s.scalar(select(func.count(Chunk.id)).where(Chunk.embedding.is_not(None))) or 0
    return {"passages": n, "embedded": e, **embedding_status()}


# --------------------------------------------------------------------------- #
# What managers say: the taxonomy answers (docintel/taxonomy.py, signals.py)
# --------------------------------------------------------------------------- #

def _signals_payload() -> dict:
    from docintel import signals
    from docintel.taxonomy import GROUP_LABELS, SIGNALS

    with session_scope() as s:
        rows = signals.signal_rows(s, include_unreviewed=True)
        docs_read = s.scalar(select(func.count()).select_from(Document).where(Document.status != "superseded",
                                                                              Document.signals_status == "done"))
        from docintel.db import Lesson
        lessons = [{"id": l.id, "key": l.key, "text": l.text, "document": l.document_name, "status": l.status}
                   for l in s.scalars(select(Lesson).order_by(Lesson.id.desc()))]
    accepted = [r for r in rows if r["status"] == "accepted"]
    latest = signals.latest_by_fund(accepted)
    funds = []
    for name in sorted(latest):
        by_key = latest[name]
        period = max((r["period_end"] or "" for rs in by_key.values() for r in rs), default="")
        funds.append({"fund": name, "period": period, "documents": sorted({r["document"] for rs in by_key.values() for r in rs}),
                      "answers": {k: [{"id": r["id"], "answer": r["answer"], "quote": r["quote"], "document": r["document"],
                                       "page": r["page"], "passages": r["passages"], "related": r["related"],
                                       "settled_by": r["settled_by"], "second_review": r["second_review"]}
                                      for r in rs] for k, rs in by_key.items()}})
    return {
        "questions": [{"key": q.key, "group": q.group, "label": q.label, "question": q.question, "answers": list(q.answers),
                       "multi": q.multi, "alert_on": list(q.alert_on)} for q in SIGNALS],
        "groups": GROUP_LABELS, "funds": funds, "themes": signals.themes(accepted),
        "held": [r for r in rows if r["status"] == "needs_review"],
        "lessons": lessons,
        "counts": {"accepted": len(accepted), "held": sum(r["status"] == "needs_review" for r in rows),
                   "documents_read": docs_read,
                   "second_review": sum(r["settled_by"] == "second_review" for r in accepted)},
    }


@app.get("/api/signals")
def signals_endpoint():
    return clean(_signals_payload())


@app.post("/api/signals/readout")
def signals_readout():
    """A short readout written from the accepted answers only. Sentences that cite nothing are dropped in code."""
    from docintel import signals

    with session_scope() as s:
        rows = signals.signal_rows(s)
    try:
        return clean(signals.readout(rows))
    except Exception as e:
        raise HTTPException(503, f"The readout needs a model key: {type(e).__name__}")


def _keep_as_eval_case(s, kind: str, doc, key: str, proposed, expected, decision: str, checks: dict | None, quote) -> None:
    """A person's decision is a label. Keep it, with the trace of the run that produced the item, as a test case."""
    from docintel.feedback import keep_as_eval_case

    keep_as_eval_case(s, kind, doc, key, proposed, expected, decision, checks, quote)


class SignalDecision(BaseModel):
    action: str  # accept | reject
    text: str | None = None  # a corrected answer, from the question's list


def _act(s, name: str, object_id: int, params: dict | None = None) -> None:
    """Every decision goes through the ontology's actions: declared, validated, and logged with before and after."""
    from docintel import ontology

    try:
        ontology.apply_action(s, name, object_id, params)
    except LookupError:
        raise HTTPException(404)
    except ontology.ActionRefused as e:
        raise HTTPException(422, str(e))


def _verb(action: str) -> str:
    if action not in ("accept", "reject"):
        raise HTTPException(422, "action must be accept or reject")
    return action


@app.post("/api/lessons/{lesson_id}")
def decide_lesson(lesson_id: int, d: SignalDecision):
    """A person approves or rejects a rule the second reviewer proposed. Approved rules reach the first reader."""
    with session_scope() as s:
        _act(s, "approve_rule" if _verb(d.action) == "accept" else "reject_rule", lesson_id)
    return {"ok": True}


@app.post("/api/signals/{signal_id}")
def decide_signal(signal_id: int, d: SignalDecision):
    from docintel.db import Signal
    from docintel.taxonomy import NOT_MENTIONED

    with session_scope() as s:
        g = s.get(Signal, signal_id)
        if g is None:
            raise HTTPException(404)
        before = g.answer
        _act(s, f"{_verb(d.action)}_statement", signal_id, {"answer": d.text} if d.text is not None else None)
        decision = "rejected" if d.action == "reject" else "corrected" if g.answer != before else "accepted"
        _keep_as_eval_case(s, "signal", g.document, g.key, before, NOT_MENTIONED if d.action == "reject" else g.answer,
                           decision, g.checks, g.quote)
    return {"ok": True}


@app.get("/api/review")
def review():
    from docintel.db import Signal

    with session_scope() as s:
        pending = s.scalars(select(Fact).join(Document, Fact.document_id == Document.id)
                            .where(Fact.status == "needs_review", Document.status != "superseded")
                            .order_by(Fact.document_id, Fact.id).limit(100)).all()
        items = [{"id": f.id, "fund": f.fund.name, "share_class": f.share_class or "", "metric": f.metric, "metric_label": LABELS[f.metric],
                  "period": f.period_end, "display": format_value(f.metric, f.value, f.text_value), "value": f.value, "text": f.text_value,
                  "document": f.document.name, "page": f.page, "quote": f.source_quote, "allowed": METRICS[f.metric].allowed or None,
                  "has_page_image": bool(f.document.raw_bytes_path and f.document.name.lower().endswith(".pdf") and f.page),
                  "failed": [{"check": k, "detail": v.get("detail", "")} for k, v in (f.checks or {}).items() if not v["ok"]]}
                 for f in pending]
        held_statements = s.scalar(
            select(func.count()).select_from(Signal).join(Document, Signal.document_id == Document.id)
            .where(Signal.status == "needs_review", Document.status != "superseded")
        ) or 0
        funds = [{"id": f.id, "name": f.name, "names": len(f.aliases)} for f in s.scalars(select(Fund).order_by(Fund.name))]
    return clean({"items": items, "held_statements": held_statements, "funds": funds})


class Decision(BaseModel):
    action: str  # accept | reject
    value: float | None = None
    entered: str | None = None  # a correction as typed, e.g. "1.5%"; parsed and range-checked in the action
    text: str | None = None


@app.post("/api/review/{fact_id}")
def decide(fact_id: int, d: Decision):
    with session_scope() as s:
        f = s.get(Fact, fact_id)
        if f is None:
            raise HTTPException(404)
        before = f.text_value if METRICS[f.metric].allowed else f.value
        _act(s, f"{_verb(d.action)}_value", fact_id, {"value": d.value, "entered": d.entered, "text": d.text})
        now = f.text_value if METRICS[f.metric].allowed else f.value
        decision = "rejected" if d.action == "reject" else "corrected" if now != before else "accepted"
        _keep_as_eval_case(s, "fact", f.document, f"{f.fund.name}|{f.metric}|{f.period_end}", before,
                           None if d.action == "reject" else now, decision, f.checks, f.source_quote)
    return {"ok": True}


# --------------------------------------------------------------------------- #
# Feedback: a person flags a value or statement; settling it corrects, traces the cause and may propose a rule
# --------------------------------------------------------------------------- #

class FlagRequest(BaseModel):
    object_type: str  # ReportedValue | Statement
    object_id: int
    problem: str
    note: str | None = None
    suggested: str | None = None


class Settle(BaseModel):
    outcome: str  # corrected | removed | correct_as_is
    cause: str | None = None
    corrected: str | None = None
    rule: str | None = None


def _flag_row(s, f) -> dict:
    from docintel import feedback
    from docintel.db import Lesson

    l = s.get(Lesson, f.lesson_id) if f.lesson_id else None
    return {"id": f.id, "object_type": f.object_type, "object_id": f.object_id, "problem": f.problem,
            "problem_label": feedback.PROBLEMS.get(f.object_type, {}).get(f.problem, f.problem), "note": f.note,
            "suggested": f.suggested, "status": f.status, "outcome": f.outcome, "cause": f.cause, "before": f.before, "after": f.after,
            "eval_case_id": f.eval_case_id, "created_at": f.created_at, "settled_at": f.settled_at,
            "rule": None if l is None else {"id": l.id, "text": l.text, "status": l.status, "target": l.target, "key": l.key},
            "trace": feedback.trace(s, f)}


@app.post("/api/flags")
def raise_flag(r: FlagRequest):
    """Flag a value or a statement. It is held (out of answers, statistics and alerts) until the flag is settled."""
    from docintel import feedback

    action = {"ReportedValue": "flag_value", "Statement": "flag_statement"}.get(r.object_type)
    if action is None:
        raise HTTPException(422, "object_type must be ReportedValue or Statement")
    with session_scope() as s:
        _act(s, action, r.object_id, {"problem": r.problem, "note": r.note, "suggested": r.suggested})
        f = feedback.open_flag(s, r.object_type, r.object_id)
        return clean(_flag_row(s, f))


@app.get("/api/flags")
def list_flags():
    from docintel import feedback
    from docintel.db import Flag

    with session_scope() as s:
        flags = list(s.scalars(select(Flag).order_by(Flag.status.desc(), Flag.id.desc()).limit(200)))  # open first
        return clean({"flags": [_flag_row(s, f) for f in flags], "summary": feedback.summary(s),
                      "problems": feedback.PROBLEMS, "causes": feedback.CAUSES, "learnable": feedback.LEARNABLE})


@app.post("/api/flags/{flag_id}/settle")
def settle_flag(flag_id: int, r: Settle):
    from docintel.db import Flag

    with session_scope() as s:
        _act(s, "settle_flag", flag_id, r.model_dump())
        return clean(_flag_row(s, s.get(Flag, flag_id)))


@app.get("/api/ontology")
def ontology_schema():
    """What exists, how it links, and what may be done to it."""
    from docintel import ontology

    return ontology.schema()


@app.get("/api/ontology/counts")
def ontology_counts():
    from docintel import ontology

    with session_scope() as s:
        return ontology.counts(s)


@app.get("/api/ontology/graph")
def ontology_graph():
    from docintel import ontology

    with session_scope() as s:
        return clean(ontology.graph(s))


@app.get("/api/ontology/key-people")
def ontology_key_people():
    from docintel import ontology

    with session_scope() as s:
        return clean(ontology.key_person_exposure(s))


@app.get("/api/objects/{type_name}")
def objects(type_name: str):
    from docintel import ontology

    if type_name not in ontology.OBJECTS:
        raise HTTPException(404)
    with session_scope() as s:
        return clean(ontology.list_objects(s, type_name))


@app.get("/api/objects/{type_name}/{object_id}")
def object_view(type_name: str, object_id: int):
    from docintel import ontology

    with session_scope() as s:
        o = ontology.get_object(s, type_name, object_id)
    if o is None:
        raise HTTPException(404)
    return clean(o)


class ActionRequest(BaseModel):
    params: dict | None = None


@app.post("/api/objects/{type_name}/{object_id}/actions/{action}")
def object_action(type_name: str, object_id: int, action: str, r: ActionRequest):
    from docintel import ontology

    a = ontology.ACTIONS.get(action)
    if a is None or a.on != type_name:
        raise HTTPException(404)
    with session_scope() as s:
        _act(s, action, object_id, r.params)
        return clean(ontology.get_object(s, type_name, object_id))


class Merge(BaseModel):
    keep: int
    drop: int


@app.post("/api/funds/merge")
def merge(m: Merge):
    with session_scope() as s:
        _act(s, "merge_fund", m.drop, {"into": m.keep})
    return {"ok": True}


@app.get("/api/documents")
def documents_endpoint():
    return clean(documents())


@app.get("/api/documents/{doc_id}")
def document(doc_id: int):
    with session_scope() as s:
        d = s.get(Document, doc_id)
        if d is None:
            raise HTTPException(404)
        out = {
            "id": d.id, "name": d.name, "status": d.status, "doc_type": d.doc_type, "error": d.error, "pages": d.page_count,
            "text_layer": d.has_text_layer, "as_of": d.as_of_date, "attempts": d.attempts,
            "public": public_docs.info(d.source, d.source_id),
            "calls": [{"step": r.step, "model": r.model, "prompt": r.prompt_version, "input_tokens": r.input_tokens,
                       "output_tokens": r.output_tokens, "cost_usd": r.cost_usd, "latency_ms": r.latency_ms, "error": r.error} for r in d.runs],
            "values": [{"id": f.id, "fund": f.fund.name, "share_class": f.share_class or "", "metric": LABELS[f.metric], "period": f.period_end,
                        "display": format_value(f.metric, f.value, f.text_value), "printed": f.value_as_printed, "status": f.status,
                        "failed": [k for k, v in (f.checks or {}).items() if not v["ok"]], "page": f.page} for f in d.facts],
            "text": (d.text or "")[:60000],
        }
    out["traces"] = [r for r in observe.runs(1000, "ingest") if r["document_id"] == doc_id]
    return clean(out)


def _document(s, doc_id: int) -> Document:
    d = s.get(Document, doc_id)
    if d is None:
        raise HTTPException(404)
    return d


@app.get("/api/documents/{doc_id}/view")
def document_view(doc_id: int):
    """The document as something to read: its pages, and every line an object rests on (docintel/viewer.py)."""
    from docintel import viewer

    with session_scope() as s:
        d = _document(s, doc_id)
        return clean({**viewer.view(s, d), "public": public_docs.info(d.source, d.source_id)})


@app.get("/api/documents/{doc_id}/pages/{n}")
def document_page(doc_id: int, n: int, quote: str = ""):
    """Where each passage sits on one page. ``quote`` also finds a line no object rests on, such as a search hit."""
    from docintel import viewer

    with session_scope() as s:
        p = viewer.page(s, _document(s, doc_id), n, quote[:2000])
    if p is None:
        raise HTTPException(404)
    return p  # the document's own words, so not cleaned: hiding a model name would move every mark after it


@app.get("/api/documents/{doc_id}/pages/{n}/image.png")
def document_page_image(doc_id: int, n: int):
    from docintel.highlight import page_png

    with session_scope() as s:
        d = _document(s, doc_id)
        path = d.raw_bytes_path if d.name.lower().endswith(".pdf") else None
    shot = page_png(path, n, "", resolution=170, crop=False) if path and Path(path).exists() else None
    if not shot:
        raise HTTPException(404)
    return Response(shot[0], media_type="image/png", headers={"Cache-Control": "private, max-age=3600"})


@app.get("/api/documents/{doc_id}/original.pdf")
def document_original(doc_id: int):
    """The file as it was received. PDFs only: an HTML file from outside must not run as a page of this app."""
    with session_scope() as s:
        d = _document(s, doc_id)
        path, name = d.raw_bytes_path, d.name
    if not path or not name.lower().endswith(".pdf") or not Path(path).exists():
        raise HTTPException(404)
    return FileResponse(path, media_type="application/pdf", filename=name, content_disposition_type="inline",
                        headers={"X-Content-Type-Options": "nosniff"})


def _job(name: str, fn) -> dict:
    if _jobs.get(name, {}).get("state") == "running":
        return _jobs[name]
    job = _jobs[name] = {"state": "running", "detail": ""}

    def run():
        try:
            job["detail"] = fn() or ""
            job["state"] = "done"
        except Exception as e:
            job.update(state="failed", detail=f"{type(e).__name__}: {e}")

    threading.Thread(target=contextvars.copy_context().run, args=(run,), daemon=True).start()  # with the caller's key
    return job


@app.post("/api/documents/{doc_id}/reprocess")
def reprocess_endpoint(doc_id: int):
    from docintel.pipeline import reprocess

    return _job(f"reprocess:{doc_id}", lambda: reprocess(doc_id))


@app.get("/api/jobs/{name}")
def job(name: str):
    return _jobs.get(name, {"state": "none", "detail": ""})


@app.get("/api/runs")
def runs_endpoint():
    rs = observe.runs(500)
    return clean({"runs": rs, "summary": observe.summary(rs), "errors": observe.error_breakdown(rs),
                  "workflows": observe.workflows(rs), "steps": observe.steps()})


@app.get("/api/runs/{trace_id}")
def run_endpoint(trace_id: str):
    return clean(observe.run_events(trace_id))


@app.get("/api/runs/{trace_id}/calls")
def run_calls(trace_id: str):
    """Every model call of one run. Each can be opened in full and replayed."""
    from docintel import replay

    return clean(replay.calls(trace_id=trace_id), raw=True)


@app.get("/api/calls/{call_id}")
def call_endpoint(call_id: int):
    from docintel import replay

    c = replay.get(call_id)
    if c is None:
        raise HTTPException(404)
    return clean(c, raw=True)


class Replay(BaseModel):
    model: str | None = None


@app.post("/api/calls/{call_id}/replay")
def replay_endpoint(call_id: int, r: Replay):
    """Send the stored request again, to the same model or another, and report what changed."""
    from docintel import replay

    try:
        return clean(replay.replay(call_id, r.model), raw=True)
    except LookupError:
        raise HTTPException(404)
    except Exception as e:
        raise HTTPException(502, f"{type(e).__name__}: {e}")


@app.get("/api/eval-cases")
def eval_cases():
    from evals import cases

    return clean(cases.rows())


@app.get("/api/evals")
def evals_endpoint():
    from evals import history

    rs = history.load_runs()
    return clean({"runs": rs, "improvements": history.improvements(), "open": history.review_items(rs[-1]["file"]) if rs else [],
                  "safety_net": history.safety_net(),
                  "writeups": [{"title": md.splitlines()[0].lstrip("# "), "body": md.split("\n", 1)[1]} for md in history.writeups().values()]})


@app.get("/api/connect")
def connect():
    from docintel.connectors import gdrive

    out = {"connected": False, "has_client_file": settings.google_client_secrets.exists(), "folder": None, "folders": [],
           "token_error": None, "last_report": None, "demo_available": (ROOT / "evals" / "corpus").exists(), "public_available": len(public_docs.manifest()),
           "jobs": {k: v for k, v in _jobs.items() if k in ("demo", "oauth")}}
    try:
        creds = gdrive.load_credentials()
    except Exception as e:
        creds, out["token_error"] = None, str(e)
    from docintel.sync import folder_names, watched_folders

    with session_scope() as s:
        ids, names = watched_folders(s), folder_names(s)
        out["last_sync"] = get_state(s, "last_sync:gdrive")
    out["folder"] = ids[0] if ids else None
    out["watched"] = [{"id": i, "name": names.get(i)} for i in ids]  # nothing in Drive is read outside these
    out["connected"] = creds is not None  # folders to choose from come from /api/connect/folders, on demand
    r = getattr(_sync, "last_report", None)
    if r:
        out["last_report"] = {"seen": r.seen, "ingested": r.ingested, "errors": r.errors, "recovered": r.recovered}
    out["watch"] = _sync.status() if _sync else None
    out["has_key"] = llm.has_key()
    out["hosted"] = settings.hosted
    if settings.hosted:
        from docintel.connectors import gdrive

        out["has_client_file"] = gdrive.web_client_config() is not None
    return clean(out)


def _drive(folder: str = "root"):
    from docintel.connectors import gdrive

    try:
        creds = gdrive.load_credentials()
    except Exception as e:
        raise HTTPException(401, f"Google Drive sign-in failed: {e}")
    if creds is None:
        raise HTTPException(401, "Google Drive is not connected")
    return gdrive.DriveFolder(gdrive.folder_id_from(folder), creds)


@app.get("/api/connect/folders")
def folders(q: str = ""):
    """Folders to choose from: the most recently changed, or those whose name matches ``q``."""
    try:
        return clean({"folders": _drive().list_folders(limit=25, query=q)})
    except HTTPException:
        raise
    except Exception as e:
        raise HTTPException(502, f"{type(e).__name__}: {e}")


@app.get("/api/connect/preview")
def preview(folder: str):
    """What watching a folder would mean: how many files the app can read, in which formats, how many subfolders."""
    try:
        return clean(_drive(folder).preview())
    except HTTPException:
        raise
    except Exception as e:
        raise HTTPException(404, f"That folder could not be opened: {type(e).__name__}: {e}")


@app.get("/api/activity")
def activity_feed():
    """The live feed: every new file, where it is in the pipeline right now, and what came out of it."""
    from docintel import activity

    return clean({"items": activity.feed(60), "counts": activity.counts(), "watch": _sync.status() if _sync else None})


class Folder(BaseModel):
    folder: str | None = None
    name: str | None = None


@app.post("/api/connect/oauth")
def oauth():
    from docintel.connectors import gdrive

    return _job("oauth", lambda: gdrive.connect_interactive() and "connected")


@app.post("/api/connect/folder")
def add_folder(f: Folder):
    """Watch one more folder (one per fund, say). Only the folders on this list are ever listed or read."""
    from docintel.connectors import gdrive
    from docintel.sync import set_watched_folders, watched_folders

    if not f.folder:
        raise HTTPException(400, "Which folder?")
    fid = gdrive.folder_id_from(f.folder)
    with session_scope() as s:
        ids = watched_folders(s)
        if settings.hosted and _another_browsers_watcher():  # their folders are not this browser's to read
            ids = []
        set_watched_folders(s, [*ids, fid], {fid: f.name} if f.name else None)
    _restart_watcher()
    return {"ok": True}


@app.post("/api/connect/folder/remove")
def remove_folder(f: Folder):
    """Stop watching a folder. Its documents leave the workspace on the next pass, as a file deleted from Drive does."""
    from docintel.connectors import gdrive
    from docintel.sync import set_watched_folders, watched_folders

    fid = gdrive.folder_id_from(f.folder or "")
    with session_scope() as s:
        set_watched_folders(s, [i for i in watched_folders(s) if i != fid])
    _restart_watcher()
    return {"ok": True}


def _another_browsers_watcher() -> bool:
    from api import hosted

    return hosted.watcher_owner() not in (None, hosted.current().sid)


def _restart_watcher() -> None:
    if settings.hosted:  # the watcher runs as this browser: its Google sign-in and its model key
        _start_session_watcher()
    if sync():
        sync().trigger()  # the folders are listed straight away; new files show in the live feed as they are read


def _stop_thread() -> None:
    global _sync
    if _sync is not None:
        _sync.stop()
        _sync = None


def _stop_watcher() -> None:
    """Stop watching and forget the folder (the browser that chose it signed out or disconnected Drive)."""
    from docintel.sync import set_watched_folders

    _stop_thread()
    with session_scope() as s:
        set_watched_folders(s, [])


def _start_session_watcher() -> None:
    global _sync
    from api import hosted
    from docintel.sync import BackgroundSync

    hosted.claim_watcher(_stop_thread, _stop_watcher)
    _sync = BackgroundSync()  # created inside this request, so its thread carries this browser's credentials


@app.post("/api/connect/disconnect")
def disconnect(back: bool = False):
    from docintel.connectors import gdrive

    if settings.hosted:
        from api import hosted
        from fastapi.responses import RedirectResponse

        hosted.disconnect_drive()
        return RedirectResponse("/account?msg=Drive+disconnected.", 303) if back else {"ok": True}
    gdrive.disconnect()
    return {"ok": True}


@app.post("/api/sync")
def sync_now():
    if sync():
        sync().trigger()
    return {"ok": True}


@app.post("/api/demo")
def demo():
    from docintel.connectors.local import LocalFolder
    from docintel.sync import sync_once

    def run():
        r = sync_once(LocalFolder(ROOT / "evals" / "corpus"))
        n = len(r.ingested)
        letters = ROOT / "evals" / "corpus_narrative"  # the manager letters the taxonomy questions are tested on
        if letters.exists():  # ingested one by one: a second folder sync would retire the first folder's documents
            import mimetypes

            from docintel import activity

            for f in sorted(letters.iterdir()):
                if f.suffix.lower() in (".pdf", ".html", ".txt"):
                    n += bool(activity.ingest(source="letters", source_id=f.name, name=f.name, data=f.read_bytes(),
                                              mime_type=mimetypes.guess_type(f.name)[0] or ""))
        return f"Ingested {n} documents"

    return _job("demo", run)


@app.post("/api/public")
def public_endpoint():
    """Download the real public fund documents listed in evals/public_funds/sources.json and ingest them."""
    def run():
        lines = public_docs.fetch()
        r = public_docs.ingest()
        failed = [x for x in lines if x.startswith("FAILED")]
        return (f"{r.seen} public documents on file, {len(r.ingested)} newly ingested"
                + (f"; {len(failed)} could not be downloaded" if failed else ""))

    return _job("public", run)


@app.post("/api/upload")
async def upload(files: list[UploadFile]):
    """Files dropped onto the app go through the same pipeline and the same live feed as files dropped in Drive."""
    from docintel import activity

    payload = [(f.filename or "upload", await f.read(), f.content_type or "") for f in files]
    if settings.hosted and any(len(d) > MAX_UPLOAD_BYTES for _, d, _ in payload):
        raise HTTPException(413, f"Files up to {MAX_UPLOAD_BYTES // 2**20} MB each on the hosted demo")
    for name, _, _ in payload:  # in the feed at once, before the first one is read
        activity.note(activity.key("upload", name), name=name, source="Upload", stage="queued")

    def run():
        n = 0
        for name, data, mime in payload:
            try:
                n += bool(activity.ingest(source="upload", source_id=name, name=name, data=data, mime_type=mime))
            except Exception:
                pass  # recorded in the feed; the rest of the batch carries on
        return f"Read {n} of {len(payload)} files"

    ctx = contextvars.copy_context()  # read with the key of the browser that uploaded
    _uploads.put(lambda: ctx.run(run))
    _upload_worker()
    return {"ok": True, "queued": len(payload)}


_uploads: "queue.Queue" = queue.Queue()
MAX_UPLOAD_BYTES = 25 * 2**20
_upload_thread: threading.Thread | None = None


def _upload_worker() -> None:
    """One worker reads uploaded batches in the order they arrived."""
    global _upload_thread
    if _upload_thread is None or not _upload_thread.is_alive():
        def loop():
            while True:
                _uploads.get()()
        _upload_thread = threading.Thread(target=loop, daemon=True, name="uploads")
        _upload_thread.start()


DIST = ROOT / "web" / "dist"
if DIST.exists():
    app.mount("/assets", StaticFiles(directory=DIST / "assets"), name="assets")

    @app.get("/{path:path}")
    def spa(path: str):
        f = DIST / path
        return FileResponse(f if path and f.is_file() else DIST / "index.html")
