"""Open-ended querying: one flexible, typed query over the extracted data, charts, document search and follow-ups.

The fixed tools in query.py answer the questions we expected. ``query_data`` answers the rest: filter any
metric by fund, strategy, period and value, group by fund / strategy / year / month / share class, aggregate,
sort and limit. It is still a typed query computed in code, never SQL written by the model, so every figure
it returns carries the fact ids behind it and passes through the same answer check.

``chart`` builds a chart's data in code from the same queries; the model only picks what to plot.
``search_text`` is SQLite FTS5 (BM25) over document text, with the page each hit is on.
``suggest_followups`` proposes the next questions from the answer and from what people ask most.
"""

from __future__ import annotations

import re
from collections import Counter

import pandas as pd
from sqlalchemy import select, text

from . import analytics as an
from .db import Document, TraceEvent, engine, session_scope
from .normalize import format_value
from .schemas import METRICS, MetricKind, PeriodType

GROUPS = ("none", "fund", "strategy", "year", "month", "share_class")
AGGS = ("mean", "median", "sum", "min", "max", "count", "latest", "compound")
_PCT_KINDS = (MetricKind.RETURN, MetricKind.RATE)


def _q():  # late import: query.py imports this module
    from . import query
    return query


def _fmt(metric: str, v: float | None) -> str | None:
    if v is None or pd.isna(v):
        return None
    return format_value(metric, float(v), None)


def _filtered(metric: str, funds, strategy, start, end, min_value, max_value, text_value, include_unreviewed):
    """current_facts for one metric after the filters, plus any fund names that matched nothing."""
    q = _q()
    df = q.current_facts(q.facts_frame(include_unreviewed))
    if df.empty:
        return df, []
    ids, unmatched = q._match_funds(funds, df)
    sel = df[(df["metric"] == metric) & df["fund_id"].isin(ids)]
    if strategy:
        smap = _strategy_map(include_unreviewed)
        want = strategy.lower().replace(" ", "_").replace("-", "_")
        keep = {fid for fid, st in smap.items() if want in str(st).lower().replace(" ", "_").replace("-", "_")}
        sel = sel[sel["fund_id"].isin(keep)]
    if start and (w := q._period_window(metric, start)):
        sel = sel[sel["period_end"] >= w[0]]
    if end and (w := q._period_window(metric, end)):
        sel = sel[sel["period_end"] <= w[1]]
    if METRICS[metric].kind == MetricKind.TEXT:
        if text_value:
            sel = sel[sel["text_value"].fillna("").str.lower() == text_value.lower()]
    else:
        if min_value is not None:
            sel = sel[sel["value"] >= min_value]
        if max_value is not None:
            sel = sel[sel["value"] <= max_value]
    return sel, unmatched


def one_per_fund_period(sel: pd.DataFrame) -> pd.DataFrame:
    """One value per fund and period. The same month stored under two share classes (an admin export and a
    factsheet) would otherwise count twice in an average or a ranking. Each fund's main class (the one with
    the most values) wins; another class fills only the periods the main class lacks."""
    if sel.empty:
        return sel
    n = sel.groupby(["fund_id", "share_class"])["fact_id"].transform("count")
    return (sel.assign(_n=n).sort_values(["_n", "share_class"], ascending=[False, True])
            .drop_duplicates(["fund_id", "period_end"]).drop(columns="_n"))


def _strategy_map(include_unreviewed: bool) -> dict[int, str]:
    q = _q()
    df = q.current_facts(q.facts_frame(include_unreviewed))
    if df.empty:
        return {}
    out = {int(r.fund_id): r.strategy for r in df.drop_duplicates("fund_id").itertuples() if r.strategy}
    for r in df[df["metric"] == "strategy"].sort_values("period_end").itertuples():
        out[int(r.fund_id)] = str(r.text_value)
    return out


def tool_query_data(metric: str, funds: list[str] | None = None, strategy: str | None = None,
                    start: str | None = None, end: str | None = None, min_value: float | None = None,
                    max_value: float | None = None, text_value: str | None = None, group_by: str = "none",
                    agg: str = "mean", order: str = "desc", limit: int = 20, include_unreviewed: bool = False):
    """Filter, group, aggregate, sort and limit any extracted metric. Computed in code; every row cites its facts."""
    q = _q()
    if metric not in METRICS:
        return q.ToolResult({"error": f"unknown metric {metric}", "valid_metrics": list(METRICS)})
    if group_by not in GROUPS:
        return q.ToolResult({"error": f"group_by must be one of {GROUPS}"})
    if agg not in AGGS:
        return q.ToolResult({"error": f"agg must be one of {AGGS}"})
    spec = METRICS[metric]
    if agg == "compound" and metric != "monthly_return":
        return q.ToolResult({"error": "agg=compound only applies to monthly_return"})
    sel, unmatched = _filtered(metric, funds, strategy, start, end, min_value, max_value, text_value, include_unreviewed)
    if group_by != "share_class":
        sel = one_per_fund_period(sel)
    limit = max(1, min(int(limit or 20), 100))
    base = {"metric": metric, "filters": {k: v for k, v in dict(funds=funds, strategy=strategy, start=start, end=end,
                                                                  min_value=min_value, max_value=max_value,
                                                                  text_value=text_value).items() if v not in (None, [], "")},
            "unmatched_funds": unmatched}
    if sel.empty:
        return q.ToolResult({**base, "rows": [], "note": "no stored values match these filters"})

    if group_by == "none":
        if spec.kind == MetricKind.TEXT:
            sel = sel.sort_values(["fund", "period_end"])
        else:
            sel = sel.sort_values(["value", "period_end"], ascending=(order == "asc"))
        total = len(sel)
        rows = [q._row(r) for _, r in sel.head(limit).iterrows()]
        return q.ToolResult({**base, "group_by": "none", "matching_values": total, "rows": rows,
                             "truncated": total > limit}, [r["fact_id"] for r in rows])

    if spec.kind == MetricKind.TEXT and agg != "count":
        agg = "count"
    sel = sel.copy()
    if group_by == "strategy":
        smap = _strategy_map(include_unreviewed)
        sel["_g"] = sel["fund_id"].map(lambda f: smap.get(int(f)) or "strategy not stated")
    elif group_by == "year":
        sel["_g"] = sel["period_end"].map(lambda d: str(d.year))
    elif group_by == "month":
        sel["_g"] = sel["period_end"].map(lambda d: f"{d.year}-{d.month:02d}")
    elif group_by == "share_class":
        sel["_g"] = sel["fund"] + sel["share_class"].map(lambda c: f" ({c})" if c else "")
    else:
        sel["_g"] = sel["fund"]

    rows, all_ids = [], []
    for g, part in sel.groupby("_g"):
        ids = part["fact_id"].astype(int).tolist()
        row: dict = {"group": g, "values": len(part), "funds": int(part["fund_id"].nunique())}
        vals = part["value"].astype(float)
        if agg == "count":
            v = float(len(part))
            row["value"] = int(v)
            row["display"] = str(int(v))
        elif agg == "compound":
            # Compound only an unbroken run per fund; a gap would silently overstate or understate the total.
            per_fund = []
            for _, fp in part.sort_values("period_end").groupby("fund_id"):
                fp = fp[fp["share_class"] == fp["share_class"].min()]
                idx = pd.PeriodIndex([pd.Period(d, "M") for d in fp["period_end"]], freq="M")
                gaps = an.gaps(pd.Series(fp["value"].values, index=idx))
                per_fund.append(((1 + fp["value"].astype(float)).prod() - 1, gaps))
            if group_by in ("fund", "share_class") and per_fund:
                v, gaps = per_fund[0]
                row["months"] = len(part)
                if gaps:
                    row["missing_months"] = gaps
            else:
                v = float(pd.Series([x for x, _ in per_fund]).mean())
                row["note"] = "mean of each fund's compounded return"
            row["value"] = round(float(v), 8)
            row["display"] = _fmt(metric, v)
        else:
            if agg == "latest":
                v = float(part.sort_values("period_end")["value"].iloc[-1])
                row["as_of"] = part["period_end"].max().isoformat()
            else:
                v = float(getattr(vals, agg)())
            row["value"] = round(v, 8)
            row["display"] = _fmt(metric, v)
            if agg in ("min", "max"):
                hit = part.loc[vals.idxmin() if agg == "min" else vals.idxmax()]
                row["at"] = {"fund": hit["fund"], "period_end": hit["period_end"].isoformat(), "fact_id": int(hit["fact_id"])}
        row["period_range"] = [part["period_end"].min().isoformat(), part["period_end"].max().isoformat()]
        row["cite"] = q.cite(ids)
        rows.append(row)
        all_ids += ids
    rows.sort(key=lambda r: (r["value"] is None, r["value"] if order == "asc" else -r["value"]))
    total = len(rows)
    rows = rows[:limit]
    for i, r in enumerate(rows, 1):
        r["rank"] = i
    return q.ToolResult({**base, "group_by": group_by, "agg": agg, "groups": total, "rows": rows,
                         "truncated": total > limit,
                         "method": f"{agg} of stored {metric} values per {group_by}, computed in code"},
                        sorted(set(all_ids)))


# --------------------------------------------------------------------------- #
# Charts: the model picks what to plot, code builds the numbers
# --------------------------------------------------------------------------- #

def _unit(metric: str) -> tuple[str, float]:
    k = METRICS[metric].kind
    if k in _PCT_KINDS:
        return "%", 100.0
    return "", 1.0


def tool_chart(kind: str, metric: str = "monthly_return", title: str | None = None, funds: list[str] | None = None,
               strategy: str | None = None, start: str | None = None, end: str | None = None, cumulative: bool = False,
               group_by: str = "fund", agg: str = "mean", order: str = "desc", limit: int = 12,
               include_unreviewed: bool = False):
    """Data for an inline chart. kinds: line (a metric over time per fund), bar (a query_data aggregate),
    risk_return (annualized volatility vs return per fund over a common window)."""
    q = _q()
    if kind == "risk_return":
        r = q.tool_compare_funds(funds, start, end, include_unreviewed=include_unreviewed)
        if "error" in r.data:
            return r
        pts = [{"label": f["fund"], "x": round(f["annualized_volatility"] * 100, 2), "y": round(f["annualized_return"] * 100, 2)}
               for f in r.data["funds"] if f.get("annualized_volatility") is not None and f.get("annualized_return") is not None]
        chart = {"type": "scatter", "title": title or f"Risk vs return, {r.data['window'][0]} to {r.data['window'][1]}",
                 "x_label": "Annualized volatility", "y_label": "Annualized return", "unit": "%", "points": pts,
                 "note": f"{r.data['months']} common months; computed from monthly returns"}
        return q.ToolResult({"chart": chart, "excluded": r.data.get("excluded", []),
                             "shown_to_user": "the chart is drawn under your answer"}, r.fact_ids)

    if metric not in METRICS or METRICS[metric].kind == MetricKind.TEXT:
        return q.ToolResult({"error": f"cannot chart {metric}; pick a numeric metric"})
    unit, scale = _unit(metric)

    if kind == "bar":
        r = tool_query_data(metric, funds, strategy, start, end, group_by=group_by if group_by != "none" else "fund",
                            agg=agg, order=order, limit=limit, include_unreviewed=include_unreviewed)
        if "error" in r.data:
            return r
        unit_b = "" if agg == "count" else unit
        sc = 1.0 if agg == "count" else scale
        bars = [{"label": x["group"], "value": round(x["value"] * sc, 4), "display": x["display"]} for x in r.data["rows"]]
        chart = {"type": "bar", "title": title or f"{METRICS[metric].label} ({agg} by {group_by})", "unit": unit_b, "bars": bars}
        return q.ToolResult({"chart": chart, "rows": r.data["rows"], "shown_to_user": "the chart is drawn under your answer"},
                            r.fact_ids)

    if kind == "line":
        sel, unmatched = _filtered(metric, funds, strategy, start, end, None, None, None, include_unreviewed)
        if sel.empty:
            return q.ToolResult({"error": "no stored values match these filters", "unmatched_funds": unmatched})
        # One line per fund: the share class with the most points, so classes don't zig-zag into one line.
        best = sel.groupby(["fund", "share_class"])["fact_id"].count().reset_index().sort_values("fact_id")
        best = best.drop_duplicates("fund", keep="last")
        sel = sel.merge(best[["fund", "share_class"]], on=["fund", "share_class"])
        series = sorted(sel["fund"].unique().tolist())[:limit]
        sel = sel[sel["fund"].isin(series)].sort_values("period_end")
        monthly = METRICS[metric].period_type == PeriodType.MONTH
        xkey = sel["period_end"].map(lambda d: f"{d.year}-{d.month:02d}" if monthly else d.isoformat())
        sel = sel.assign(_x=xkey)
        data: dict[str, dict] = {}
        cum = cumulative and metric == "monthly_return"
        for fund, g in sel.groupby("fund"):
            wealth = 100.0
            for x, v in zip(g["_x"], g["value"].astype(float)):
                if cum:
                    wealth *= 1 + v
                    val = round(wealth, 2)
                else:
                    val = round(v * scale, 4)
                data.setdefault(x, {"x": x})[fund] = val
        points = [data[k] for k in sorted(data)]
        if cum:
            # Start every line at 100 the month before its first return.
            first = points[0]["x"] if points else None
            if first and monthly:
                prev = str(pd.Period(first, "M") - 1)
                points.insert(0, {"x": prev, **{f: 100.0 for f in series}})
        chart = {"type": "line", "title": title or (f"Growth of 100 ({METRICS[metric].label.lower()}s compounded)" if cum
                                                   else METRICS[metric].label),
                 "unit": "" if cum else unit, "series": series, "points": points,
                 "note": "growth of 100, compounded in code from monthly returns" if cum else None}
        ids = sel["fact_id"].astype(int).tolist()
        summary = {f: {"points": int((sel["fund"] == f).sum()), "first": sel[sel["fund"] == f]["_x"].iloc[0],
                       "last": sel[sel["fund"] == f]["_x"].iloc[-1]} for f in series}
        if cum:
            for f in series:
                vals = [p[f] for p in points if f in p]
                summary[f]["ending_growth_of_100"] = vals[-1]
                summary[f]["cumulative_return_display"] = f"{(vals[-1] / 100 - 1) * 100:+.2f}%"
        return q.ToolResult({"chart": chart, "series": summary, "unmatched_funds": unmatched,
                             "shown_to_user": "the chart is drawn under your answer"}, ids)

    return q.ToolResult({"error": "kind must be line, bar or risk_return"})


# --------------------------------------------------------------------------- #
# Full-text search over documents (SQLite FTS5, BM25 ranking)
# --------------------------------------------------------------------------- #

_PAGE = re.compile(r"=== Page (\d+) ===")


def tool_manager_statements(topics: list[str] | None = None, funds: list[str] | None = None, answers: list[str] | None = None,
                            since: str | None = None, latest_only: bool = True, include_unreviewed: bool = False):
    """What managers say, from the checked taxonomy answers (docintel/taxonomy.py). Counting is done here."""
    from . import signals
    from .taxonomy import BY_KEY, SIGNALS

    q = _q()
    bad = [k for k in (topics or []) if k not in BY_KEY]
    if bad:
        return q.ToolResult({"error": f"unknown topics {bad}", "topics": [s.key for s in SIGNALS]}, [])
    start = None
    if since and (w := q._period_window("monthly_return", since)):
        start = w[0]
    with session_scope() as s:
        rows = signals.signal_rows(s, include_unreviewed, topics or None, start)
        read = {name: st for name, st in s.execute(select(Document.name, Document.signals_status)
                                                   .where(Document.status != "superseded")) if st}
    if latest_only:
        latest = signals.latest_by_fund(rows)
        keep = {r["id"] for by_key in latest.values() for rs in by_key.values() for r in rs}
        rows = [r for r in rows if r["id"] in keep]
    unmatched: list[str] = []
    if funds:
        names = sorted({f for r in rows for f in r["funds"]})
        idx, unmatched = q._match_funds(funds, pd.DataFrame({"fund_id": range(len(names)), "fund": names})) if names else ([], funds)
        want = {names[i] for i in idx}
        rows = [r for r in rows if want & set(r["funds"])]
    if answers:
        rows = [r for r in rows if r["answer"] in answers]
    out = [{"cite": f"[S{r['id']}]", "funds": r["funds"], "period_end": r["period_end"], "topic": r["key"], "label": r["label"],
            "answer": r["answer"], "quote": r["quote"], "document": r["document"], "page": r["page"],
            **({"other_passages": [e["quote"] for e in r["passages"][1:]]} if len(r["passages"]) > 1 else {}),
            **({"held_for_review": True} if r["status"] != "accepted" else {})} for r in rows]
    counts: dict[str, dict] = {}
    for r in rows:
        c = counts.setdefault(f"{r['key']}={r['answer']}", {"count": 0, "funds": []})
        for f in r["funds"]:
            if f not in c["funds"]:
                c["funds"].append(f)
                c["count"] += 1
    return q.ToolResult({
        "statements": out, "funds_by_answer": counts, "unmatched_funds": unmatched,
        "documents_read_for_statements": len(read),
        "note": "only statements a document makes are listed. No row means the document did not say it, or it has not been "
                "read for statements; it never means 'no'. Counts are per fund, from each fund's latest document"
                + ("" if latest_only else " (all periods shown)") + "."}, [])


def _fts_ok() -> bool:
    return engine.dialect.name == "sqlite"


def _pages(body: str) -> list[tuple[int, str]]:
    parts = _PAGE.split(body or "")
    if len(parts) < 3:
        return [(1, body or "")]
    return [(int(parts[i]), parts[i + 1]) for i in range(1, len(parts) - 1, 2)]


def _ensure_index() -> bool:
    """(Re)build the page-level FTS index when the set of documents changed. Cheap at folder scale.

    Each page is its own row, so BM25 ranks the page that discusses a topic, not just the document that names it."""
    if not _fts_ok():
        return False
    try:
        with engine.begin() as c:
            c.execute(text("CREATE TABLE IF NOT EXISTS documents_fts_meta (k TEXT PRIMARY KEY, v TEXT)"))
            want = c.execute(text("SELECT count(*), coalesce(sum(id), 0), coalesce(max(id), 0), coalesce(sum(length(text)), 0) "
                                  "FROM documents WHERE status != 'superseded'")).one()
            sig = "pages-v1:" + ":".join(str(x) for x in want)
            have = c.execute(text("SELECT v FROM documents_fts_meta WHERE k='sig'")).scalar()
            if have != sig:
                c.execute(text("DROP TABLE IF EXISTS documents_fts"))
                c.execute(text("CREATE VIRTUAL TABLE documents_fts USING fts5("
                               "name, body, doc_id UNINDEXED, page UNINDEXED, tokenize='porter unicode61')"))
                docs = c.execute(text("SELECT id, name, coalesce(text, '') FROM documents WHERE status != 'superseded'")).all()
                rows = [{"n": name, "b": body, "d": doc_id, "p": page}
                        for doc_id, name, full in docs for page, body in _pages(full)]
                if rows:
                    c.execute(text("INSERT INTO documents_fts(name, body, doc_id, page) VALUES (:n, :b, :d, :p)"), rows)
                c.execute(text("INSERT OR REPLACE INTO documents_fts_meta VALUES ('sig', :s)"), {"s": sig})
        return True
    except Exception:  # an SQLite build without FTS5: fall back to keyword counting
        return False


def _fts_query(q: str) -> str:
    terms = [t for t in re.findall(r"\w+", q.lower()) if len(t) > 1]
    stop = {"the", "and", "for", "what", "which", "did", "does", "about", "with", "from", "their", "this", "that", "say", "says"}
    terms = [t for t in terms if t not in stop] or terms
    # Any term may match; BM25 ranks pages that match more (and rarer) terms first. Prefix match each term.
    return " OR ".join(f'"{t}"*' for t in terms[:12])


def search_text(query: str, limit: int = 8, page_chars: int = 0) -> list[dict]:
    """Ranked page hits: document, page, a snippet around the match ([[ ]] marks matched words) and, when
    page_chars > 0, that much of the page's text so a reader can quote the passage itself."""
    if not query.strip():
        return []
    if _ensure_index():
        expr = _fts_query(query)
        if not expr:
            return []
        try:
            with engine.connect() as c:
                rows = c.execute(text(
                    "SELECT doc_id, name, page, bm25(documents_fts, 2.0, 1.0) AS score, "
                    "snippet(documents_fts, 1, '[[', ']]', ' … ', 48) AS snip, body "
                    "FROM documents_fts WHERE documents_fts MATCH :q ORDER BY score LIMIT :n"),
                    {"q": expr, "n": limit}).all()
        except Exception:
            rows = []
        out = []
        for doc_id, name, page, score, snip, body in rows:
            hit = {"document_id": int(doc_id), "document": name, "score": round(-float(score), 3),
                   "page": int(page) if page is not None else None, "snippet": snip.strip()}
            if page_chars:
                hit["page_text"] = body.strip()[:page_chars]
            out.append(hit)
        return out
    # Fallback: keyword counting.
    terms = [t for t in re.findall(r"\w+", query.lower()) if len(t) > 2]
    with session_scope() as s:
        docs = s.execute(select(Document.id, Document.name, Document.text).where(Document.status != "superseded")).all()
    hits = []
    for doc_id, name, body in docs:
        low = (body or "").lower()
        score = sum(low.count(t) for t in terms)
        if score:
            i = min((low.find(t) for t in terms if t in low), default=0)
            hits.append({"document_id": doc_id, "document": name, "score": float(score), "page": None,
                         "snippet": (body or "")[max(0, i - 160): i + 240]})
    hits.sort(key=lambda h: -h["score"])
    return hits[:limit]


# --------------------------------------------------------------------------- #
# Follow-up suggestions: from the answer, and from what people ask most
# --------------------------------------------------------------------------- #

DEFAULT_QUESTIONS = [
    "Which fund had the best return last month?",
    "Chart cumulative returns for every fund this year",
    "Is there anything across the funds I should look at this month?",
    "Rank the funds by Sharpe ratio over the months they all share",
    "Average monthly return by strategy in 2026",
    "Which funds have a lock-up, and how long until we could get money out?",
]


def popular_questions(n: int = 6) -> list[dict]:
    """Questions people have asked most (from the Ask traces), most frequent and then most recent first."""
    with session_scope() as s:
        rows = s.execute(select(TraceEvent.label, TraceEvent.at).where(TraceEvent.kind == "ask", TraceEvent.seq == 0)
                         .order_by(TraceEvent.id.desc()).limit(500)).all()
    norm = lambda x: re.sub(r"\s+", " ", x.strip().rstrip("?")).lower()  # noqa: E731
    counts, first = Counter(), {}
    for label, _ in rows:
        if not label or len(label) > 200:
            continue
        k = norm(label)
        counts[k] += 1
        first.setdefault(k, label.strip())
    ranked = sorted(counts, key=lambda k: -counts[k])
    return [{"question": first[k], "asked": counts[k]} for k in ranked[:n]]


def _entities(answer: str, tools: list[dict]) -> dict:
    funds, metrics = [], []
    for t in tools:
        inp = t.get("input") or {}
        funds += inp.get("funds") or ([inp["fund"]] if inp.get("fund") else [])
        if inp.get("metric"):
            metrics.append(inp["metric"])
        out = t.get("output") or {}
        for key in ("ranking", "rows", "funds"):
            for r in out.get(key, []) if isinstance(out.get(key), list) else []:
                if isinstance(r, dict) and r.get("fund"):
                    funds.append(r["fund"])
    return {"funds": list(dict.fromkeys(funds))[:4], "metrics": list(dict.fromkeys(metrics))[:2],
            "tools": [t.get("tool") for t in tools]}


def rule_followups(question: str, tools: list[dict]) -> list[str]:
    """Deterministic follow-ups from what the answer touched; used when no model is available."""
    e = _entities("", tools)
    used, funds = set(e["tools"]), e["funds"]
    out = []
    top = funds[0] if funds else None
    if "chart" not in used:
        if top:
            out.append(f"Chart {top}'s cumulative return")
        else:
            out.append("Chart cumulative returns for every fund")
    if used & {"rank_funds", "get_values", "query_data"}:
        out.append("How does that ranking look over the last 6 months?")
    if top and "fund_scorecard" not in used:
        out.append(f"Show {top}'s risk scorecard")
    if "alerts" not in used:
        out.append(f"Any red flags for {top}?" if top else "Is there anything I should look at this month?")
    if "compare_funds" not in used:
        out.append("Compare all funds on Sharpe and drawdown")
    return [q for q in dict.fromkeys(out) if q.lower() != question.lower()][:3]


FOLLOWUP_SYSTEM = """You suggest the next questions an allocator would click after reading an answer about \
their fund documents. Give exactly 3, each under 70 characters, phrased as the user would type them. \
Make them specific (name the fund, metric or period from the answer), varied (e.g. drill down, widen out, \
chart it, check a risk), and answerable from extracted fund data: returns, AUM, NAV, fees and terms, \
risk statistics, alerts, document text. Prefer a question people often ask when it fits. Never repeat \
the question already asked."""


def suggest_followups(question: str, answer: str, tools: list[dict], history: list[str] | None = None) -> dict:
    """Three next questions. A small model writes them from the answer; rules are the fallback."""
    popular = [p["question"] for p in popular_questions(8)]
    try:
        from pydantic import BaseModel

        from .config import settings
        from .llm import parse

        class Followups(BaseModel):
            questions: list[str]

        e = _entities(answer, tools)
        prompt = (f"Question: {question}\n\nAnswer:\n{answer[:2500]}\n\nTools used: {', '.join(e['tools']) or 'none'}\n"
                  f"Funds mentioned: {', '.join(e['funds']) or 'none'}\n"
                  f"Earlier questions in this chat: {'; '.join((history or [])[-4:]) or 'none'}\n"
                  f"Questions people often ask: {'; '.join(popular) or 'none'}")
        out, _ = parse(model=settings.models.classify, system=FOLLOWUP_SYSTEM,
                       content=[{"type": "text", "text": prompt}], output=Followups, effort="low")
        qs = [x.strip() for x in out.questions if x.strip() and x.strip().lower() != question.strip().lower()]
        if qs:
            return {"questions": qs[:3], "source": "model", "popular": popular[:4]}
    except Exception:
        pass
    return {"questions": rule_followups(question, tools), "source": "rules", "popular": popular[:4]}
