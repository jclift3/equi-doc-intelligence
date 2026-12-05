"""Streamlit UI. Run with:  streamlit run app/streamlit_app.py"""

from __future__ import annotations

import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import pandas as pd  # noqa: E402
import streamlit as st  # noqa: E402
from sqlalchemy import func, select  # noqa: E402

from docintel.config import ROOT, settings  # noqa: E402
from docintel.db import Document, ExtractionRun, Fact, Fund, get_state, init_db, session_scope, set_state  # noqa: E402
from docintel.normalize import format_value, merge_funds  # noqa: E402
from docintel.query import ask, current_facts, facts_frame  # noqa: E402
from docintel.schemas import METRICS  # noqa: E402

st.set_page_config(page_title="Fund Document Intelligence", page_icon="📄", layout="wide")
init_db()


@st.cache_resource
def background_sync():
    from docintel.sync import BackgroundSync

    return BackgroundSync()


SYNC = background_sync()
METRIC_LABELS = {k: v.label for k, v in METRICS.items()}
STATUS_ICON = {"processed": "✅", "needs_review": "🟡", "failed": "❌", "skipped": "⏭️", "processing": "⏳", "pending": "⏳", "superseded": "🗄️"}


# --------------------------------------------------------------------------- #
# Helpers
# --------------------------------------------------------------------------- #


def counts() -> dict:
    with session_scope() as s:
        return {
            "docs": s.scalar(select(func.count()).select_from(Document).where(Document.status != "superseded")),
            "funds": s.scalar(select(func.count()).select_from(Fund)),
            "accepted": s.scalar(select(func.count()).select_from(Fact).where(Fact.status == "accepted")),
            "review": s.scalar(select(func.count()).select_from(Fact).where(Fact.status == "needs_review")),
            "cost": s.scalar(select(func.coalesce(func.sum(ExtractionRun.cost_usd), 0.0))),
        }


def documents_frame() -> pd.DataFrame:
    with session_scope() as s:
        rows = s.execute(
            select(Document.id, Document.name, Document.source, Document.status, Document.doc_type, Document.as_of_date,
                   Document.ingested_at, Document.error,
                   select(func.count()).where(Fact.document_id == Document.id).scalar_subquery().label("facts"),
                   select(func.coalesce(func.sum(ExtractionRun.cost_usd), 0.0)).where(ExtractionRun.document_id == Document.id).scalar_subquery().label("cost_usd"))
            .where(Document.status != "superseded").order_by(Document.ingested_at.desc())
        ).all()
    df = pd.DataFrame(rows, columns=["id", "name", "source", "status", "doc_type", "as_of", "ingested_at", "error", "facts", "cost_usd"])
    df["status"] = df["status"].map(lambda s: f"{STATUS_ICON.get(s, '')} {s}")
    return df


def show_evidence(fact_id: int) -> None:
    with session_scope() as s:
        f = s.get(Fact, fact_id)
        if f is None:
            return
        st.markdown(f"**{f.fund.name}** {f.share_class or ''} · {METRIC_LABELS[f.metric]} · {f.period_end}")
        st.markdown(f"Value **{format_value(f.metric, f.value, f.text_value)}** (printed as `{f.value_as_printed}`)"
                    + (" · *estimate*" if f.is_estimate else ""))
        where = "row" if f.document.name.lower().endswith(".csv") else "page"
        st.markdown(f"Source: **{f.document.name}**, {where} {f.page}")
        st.code(f.source_quote, language=None, wrap_lines=True)
        path = f.document.raw_bytes_path
        if path and f.document.name.lower().endswith(".pdf") and f.page and Path(path).exists():
            from docintel.highlight import page_png

            shot = page_png(path, int(f.page), f.source_quote or "", f.value_as_printed or "")
            if shot:
                st.image(shot[0], caption=("The quote, highlighted on page " if shot[1] else "Page ") + f"{f.page} of {f.document.name}"
                         + ("" if shot[1] else " (no text layer to highlight: check the value by eye)"))
                if shot[1]:
                    with st.expander("Whole page"):
                        st.image(page_png(path, int(f.page), f.source_quote or "", f.value_as_printed or "", crop=False)[0])
        checks = pd.DataFrame([{"check": k, "ok": "✅" if v["ok"] else "❌", "detail": v.get("detail", "")} for k, v in (f.checks or {}).items()])
        if not checks.empty:
            st.dataframe(checks, hide_index=True, width="stretch")
        if f.reviewed_by_human:
            st.caption("Reviewed by a person.")


# --------------------------------------------------------------------------- #
# Pages
# --------------------------------------------------------------------------- #


def go(page: str) -> None:
    """Jump to another page: the sidebar picks this up on the full rerun, before its radio is drawn."""
    st.session_state["goto"] = page
    st.rerun()


def glance_frame(cur: pd.DataFrame) -> tuple[pd.DataFrame, object]:
    """One row per fund and share class: latest month, calendar YTD and the last 12 months, all computed in code.

    YTD is the compound of that year's monthly returns and is left blank unless every month from January is on file.
    """
    r = cur[cur["metric"] == "monthly_return"].copy()
    if r.empty:
        return pd.DataFrame(), None
    r["month"] = pd.to_datetime(r["period_end"]).dt.to_period("M")
    r["label"] = r["fund"] + r["share_class"].map(lambda c: f" ({c})" if c else "")
    latest = r["month"].max()
    strategy = cur[cur["metric"] == "strategy"].drop_duplicates("fund").set_index("fund")["text_value"]
    aum = cur[cur["metric"] == "fund_aum"].sort_values("period_end").drop_duplicates("fund", keep="last").set_index("fund")
    rows = []
    for label, g in r.groupby("label"):
        s = g.set_index("month")["value"].sort_index()
        last = s.index.max()
        year = s[s.index.year == last.year]
        fund = g["fund"].iloc[0]
        rows.append({
            "Fund": label, "Strategy": (g["strategy"].iloc[0] or strategy.get(fund) or "").replace("_", " "),
            "Latest month": str(last), "Return %": s.iloc[-1] * 100,
            "YTD %": f"{((1 + year).prod() - 1) * 100:+.2f}" if len(year) == last.month else "",
            "Last 12 months": [round(v * 100, 2) for v in s.reindex(pd.period_range(last - 11, last, freq="M")).fillna(0)],
            "Fund AUM": (f"{aum.loc[fund, 'currency'] or ''} {aum.loc[fund, 'value'] / 1e6:,.0f}m".strip() if fund in aum.index else ""),
            "Months behind": (latest - last).n,
        })
    return pd.DataFrame(rows).sort_values("Return %", ascending=False), latest


def page_overview() -> None:
    import altair as alt

    from docintel import monitor

    st.title("Fund Document Intelligence")
    st.caption("Manager documents dropped into the watched Drive folder are parsed, extracted, checked and land here. "
               "Every figure on this page is computed in code from accepted values and traces back to a source quote.")

    @st.fragment(run_every=10)
    def live():
        c = counts()
        cur = current_facts(facts_frame(False))
        alerts = monitor.run_rules() if not cur.empty else []
        high = sum(a.severity == "high" for a in alerts)
        cols = st.columns(6)
        cols[0].metric("Funds", c["funds"])
        cols[1].metric("Documents", c["docs"])
        cols[2].metric("Accepted data points", f"{c['accepted']:,}")
        cols[3].metric("Needs review", c["review"])
        cols[4].metric("Open alerts", len(alerts), f"{high} high severity" if high else None, delta_color="inverse")
        cols[5].metric("LLM spend", f"${c['cost']:.2f}")
        with session_scope() as s:
            folder = get_state(s, "drive_folder_id") or settings.drive_folder_id
            last = get_state(s, "last_sync:gdrive")
        if folder:
            st.caption(f"Watching Drive folder `{folder}` · last sync {last or 'never'} · every {settings.sync_interval_seconds}s"
                       + (f" · ⚠️ {SYNC.last_error}" if SYNC.last_error else ""))
        elif not c["docs"]:
            st.info("No Drive folder connected yet. Go to **Connect** to link Google Drive, or load the demo corpus.")
            return

        glance, latest = glance_frame(cur)
        left, right = st.columns([3, 2], gap="large")
        with left:
            if glance.empty:
                st.info("No monthly returns yet.")
            else:
                now = glance[glance["Months behind"] == 0]
                st.subheader(f"Movers · {latest.strftime('%B %Y')}")
                chart = alt.Chart(now.assign(up=now["Return %"] >= 0)).mark_bar(cornerRadiusEnd=3, height=20).encode(
                    x=alt.X("Return %:Q", title="Monthly return %"),
                    y=alt.Y("Fund:N", sort=list(now["Fund"]), title=None, axis=alt.Axis(labelLimit=320)),
                    color=alt.Color("up:N", scale=alt.Scale(domain=[True, False], range=["#2f9e44", "#e03131"]), legend=None),
                    tooltip=["Fund", alt.Tooltip("Return %:Q", format=".2f"), "Strategy"])
                labels = chart.mark_text(dx=4, align="left", fontSize=12).encode(
                    text=alt.Text("Return %:Q", format="+.2f"), color=alt.value("#555"),
                    x=alt.X("pos:Q")).transform_calculate(pos="max(datum['Return %'], 0)")
                st.altair_chart((chart + labels).properties(height=max(150, 34 * len(now) + 40)), width="stretch")
                behind = glance[glance["Months behind"] > 0]
                if not behind.empty:
                    st.caption("Not shown, no return for this month yet: " + ", ".join(
                        f"{r['Fund']} (latest {r['Latest month']})" for _, r in behind.iterrows()))
            st.subheader("Latest documents")
            docs = documents_frame()
            st.dataframe(docs[["name", "status", "doc_type", "facts"]].head(6), hide_index=True, width="stretch",
                         column_config={"name": "document",
                                        "doc_type": "type", "facts": "values"})
        with right:
            st.subheader("Needs attention")
            if not alerts and not c["review"]:
                st.success("Nothing to look at: no rule fired and the review queue is empty.")
            for a in alerts[:3]:
                with st.container(border=True):
                    st.markdown(f"{'🔴' if a.severity == 'high' else '🟠'} **{monitor.RULES[a.rule]}** · {a.fund} · {a.period[:7]}")
                    st.caption(a.message)
            b1, b2 = st.columns(2)
            if alerts:
                if b1.button(f"All {len(alerts)} alerts", width="stretch"):
                    go("Alerts")
            if c["review"]:
                if b2.button(f"Review {c['review']} flagged value{'s' if c['review'] != 1 else ''}", width="stretch", type="primary"):
                    go("Review queue")

        if not glance.empty:
            st.subheader("Funds at a glance")
            lim = max(1.0, max(abs(v) for row in glance["Last 12 months"] for v in row))
            st.dataframe(
                glance.drop(columns=["Months behind"]), hide_index=True, width="stretch",
                column_config={
                    "Fund": st.column_config.TextColumn(width="large"),
                    "Return %": st.column_config.NumberColumn(format="%+.2f"),
                    "YTD %": st.column_config.TextColumn(help="Compound of this calendar year's monthly returns; "
                                                           "blank unless every month from January is on file."),
                    "Last 12 months": st.column_config.BarChartColumn(y_min=-lim, y_max=lim, width="medium",
                                                                      help="Monthly returns, oldest to newest.")})

    live()


def page_data() -> None:
    st.title("Extracted data")
    include = st.toggle("Include values still awaiting review", value=False)
    df = current_facts(facts_frame(include))
    if df.empty:
        st.info("No data yet.")
        return
    c1, c2, c3 = st.columns([2, 2, 2])
    metric = c1.selectbox("Metric", sorted(df["metric"].unique()), index=sorted(df["metric"].unique()).index("monthly_return")
                          if "monthly_return" in df["metric"].unique() else 0, format_func=METRIC_LABELS.get)
    funds = c2.multiselect("Funds", sorted(df["fund"].unique()))
    lo, hi = min(df["period_end"]), max(df["period_end"])
    default_lo = max(lo, (pd.Timestamp(hi) - pd.DateOffset(months=11)).date().replace(day=1))
    rng = c3.date_input("Period", value=(default_lo, hi), min_value=lo, max_value=hi)
    sel = df[df["metric"] == metric]
    if funds:
        sel = sel[sel["fund"].isin(funds)]
    if isinstance(rng, tuple) and len(rng) == 2:
        sel = sel[(sel["period_end"] >= rng[0]) & (sel["period_end"] <= rng[1])]

    text_metric = METRICS[metric].kind.value == "text"
    if text_metric:
        sel = sel.assign(display=sel["text_value"].str.replace("_", " "))
        fmt = None
    elif METRICS[metric].kind.value in ("return", "rate"):
        sel = sel.assign(display=sel["value"] * 100)
        fmt = "%.2f%%"
    else:
        sel = sel.assign(display=sel["value"])
        fmt = "%,.2f"

    if metric == "monthly_return" and not sel.empty:
        st.subheader("Monthly returns (%)")
        label = sel["fund"] + sel["share_class"].map(lambda c: f" ({c})" if c else "")
        grid = sel.assign(label=label, month=pd.to_datetime(sel["period_end"]).dt.strftime("%Y-%m")).pivot_table(
            index="label", columns="month", values="display", aggfunc="first").sort_index(axis=1).rename_axis("Fund")
        grid = grid.dropna(how="all")
        st.dataframe(heatmap(grid), width="stretch")

    st.subheader("Data points")
    st.caption("Select a row to see the exact source quote and the checks it passed.")
    table = sel[["fact_id", "fund", "share_class", "period_end", "display", "is_estimate", "conflict", "status", "document", "page"]]
    event = st.dataframe(
        table.sort_values(["fund", "period_end"]), hide_index=True, width="stretch", on_select="rerun", selection_mode="single-row",
        column_config={"display": (st.column_config.TextColumn(METRIC_LABELS[metric]) if text_metric
                                   else st.column_config.NumberColumn(METRIC_LABELS[metric], format=fmt)),
                       "fact_id": st.column_config.NumberColumn("id"), "conflict": st.column_config.CheckboxColumn("sources disagree")},
    )
    st.download_button("Download CSV", sel.drop(columns=["display"]).to_csv(index=False), f"{metric}.csv", "text/csv")
    rows = event.selection.rows if event and event.selection else []
    if rows:
        with st.container(border=True):
            show_evidence(int(table.sort_values(["fund", "period_end"]).iloc[rows[0]]["fact_id"]))


def heatmap(grid: pd.DataFrame, lo: float = -5, hi: float = 5, cmap: str = "RdYlGn", fmt: str = "{:.2f}"):
    """Coloured cells with blanks left blank (Streamlit shows NaN as "None" otherwise)."""
    from matplotlib import colormaps
    from matplotlib.colors import to_hex

    cm = colormaps[cmap]

    def color(v):
        if pd.isna(v):
            return ""
        x = min(max((v - lo) / (hi - lo), 0), 1)
        r, g, b, _ = cm(x)
        ink = "#000" if 0.2 < x < 0.8 else "#fff"
        return f"background-color: {to_hex((r, g, b))}; color: {ink}"

    text = grid.map(lambda v: "" if pd.isna(v) else fmt.format(v))
    colors = grid.map(color)
    return text.style.apply(lambda _: colors, axis=None)


def page_compare() -> None:
    import altair as alt

    from docintel.query import (tool_compare_funds, tool_correlation, tool_data_coverage, tool_fund_terms,
                                tool_reported_vs_computed)

    st.title("Compare funds")
    st.caption("Every statistic is computed in code from accepted monthly returns, over one window that every fund "
               "covers, so the comparison is like for like. No statistic on this page comes from the model; terms are "
               "extracted values, each checked against its quote.")
    df = current_facts(facts_frame(False))
    if df.empty or "monthly_return" not in set(df["metric"]):
        st.info("No monthly returns yet.")
        return
    c1, c2 = st.columns([3, 2])
    picked = c1.multiselect("Funds (all if empty)", sorted(df["fund"].unique())) or None
    auto = tool_compare_funds(picked).data
    labels = [str(m) for m in sorted({pd.Period(d, "M") for d in df.loc[df["metric"] == "monthly_return", "period_end"]})]
    default = tuple(auto["window"]) if "window" in auto else (labels[0], labels[-1])
    span = c2.select_slider("Window (starts on the months every fund covers)", options=labels, value=default) \
        if len(labels) > 1 else default
    custom = tuple(span) != default
    res = tool_compare_funds(picked, span[0], span[1]).data if custom else auto
    if "error" in res:
        st.warning(res["error"])
        return

    st.subheader(f"Scorecard · {res['window'][0]} to {res['window'][1]} ({res['months']} months)")
    rows = pd.DataFrame(res["funds"])
    if rows.empty:
        st.info("No fund has every month of that window.")
    else:
        cols = {"fund": "Fund", "annualized_return": "Ann. return %", "annualized_volatility": "Volatility %",
                "sharpe_ratio": "Sharpe", "sortino_ratio": "Sortino", "max_drawdown": "Max drawdown %",
                "worst_month": "Worst month %", "pct_positive_months": "Up months %", "source_fact_count": "Source values"}
        view = rows[list(cols)].copy()
        for c in ("annualized_return", "annualized_volatility", "max_drawdown", "worst_month", "pct_positive_months"):
            view[c] = view[c] * 100
        view = view.rename(columns=cols)
        st.dataframe(view, hide_index=True, width="stretch",
                     column_config={c: st.column_config.NumberColumn(format="%.2f") for c in list(cols.values())[1:-1]})
        pts = pd.DataFrame({"fund": view["Fund"], "label": view["Fund"].map(lambda n: " ".join(n.split()[:2])),
                            "vol": view["Volatility %"], "ret": view["Ann. return %"], "sharpe": view["Sharpe"]})
        base = alt.Chart(pts).encode(
            x=alt.X("vol:Q", title="Annualized volatility %", scale=alt.Scale(zero=True)),
            y=alt.Y("ret:Q", title="Annualized return %"),
            tooltip=[alt.Tooltip("fund:N", title="Fund"), alt.Tooltip("ret:Q", title="Return %", format=".2f"),
                     alt.Tooltip("vol:Q", title="Volatility %", format=".2f"), alt.Tooltip("sharpe:Q", title="Sharpe", format=".2f")])
        chart = (base.mark_rule(color="#bbb").encode(y=alt.datum(0))
                 + base.mark_circle(size=160, color="#2b6cb0", opacity=0.9)
                 + base.mark_text(align="left", dx=10, fontSize=13).encode(text="label:N"))
        st.altair_chart(chart.properties(height=330, title="Return vs. volatility, same months for every fund"), width="stretch")
    if res["excluded"]:
        st.caption("Not compared: " + "; ".join(f"{e['fund']} ({e['reason']})" for e in res["excluded"]))

    left, right = st.columns([1, 1])
    with left:
        st.subheader("Correlation of monthly returns")
        pairs = [p for p in tool_correlation(picked, span[0] if custom else None, span[1] if custom else None).data["pairs"]
                 if p["correlation"] is not None]
        names = sorted({p["fund_a"] for p in pairs} | {p["fund_b"] for p in pairs})
        mat = pd.DataFrame(index=names, columns=names, dtype=float)
        for p in pairs:
            mat.loc[p["fund_a"], p["fund_b"]] = mat.loc[p["fund_b"], p["fund_a"]] = p["correlation"]
        short = {n: " ".join(n.split()[:2]) for n in names}
        if len(set(short.values())) < len(short):
            short = {n: n for n in names}
        mat = mat.rename(index=short, columns=short)
        st.dataframe(heatmap(mat, lo=-1, hi=1, cmap="RdBu_r", fmt="{:.2f}"), width="stretch")
        st.caption("Over the months each pair shares (at least 6). Low or negative means the funds diversify each other.")
    with right:
        st.subheader("Reported vs. computed")
        checks = tool_reported_vs_computed(picked).data["checks"]
        if checks:
            show = lambda m, v: format_value(m, v) if m != "sharpe_ratio" else f"{v:.2f}"
            st.dataframe(pd.DataFrame([{
                "Fund": " ".join(c["fund"].split()[:2]), "Figure": METRIC_LABELS[c["metric"]],
                "Manager says": show(c["metric"], c["reported"]), "Our data says": show(c["metric"], c["computed"]),
                "n": c["months_used"], "": "✅" if c["consistent"] else "⚠️"} for c in checks]),
                hide_index=True, width="stretch")
            st.caption("A manager's own risk figures, recomputed from the monthly returns on file. A gap usually means "
                       "their figure covers a longer history than we hold, which is worth asking for.")
        else:
            st.caption("No manager-reported risk figures to check.")

    st.subheader("Terms")
    st.caption("Fees, liquidity and strategy as each fund's documents state them; select a row to see the quotes. "
               "A blank is a term no document states, not a zero. Max wait = notice plus one full dealing "
               "period, the longest wait for a request that just misses a deadline (ignores gates and payment delays).")
    terms = tool_fund_terms(picked).data["funds"]
    if terms:
        def cell(e, m):
            t = e["terms"].get(m)
            if not t:
                return ""
            return (t.get("currency", "") + " " + t["display"]).strip() if m == "min_investment" else t["display"]
        cols = {"strategy": "Strategy", "base_currency": "Ccy", "management_fee_rate": "Mgmt fee",
                "performance_fee_rate": "Perf fee", "hurdle_rate": "Hurdle", "high_water_mark": "HWM",
                "redemption_frequency": "Dealing", "redemption_notice_days": "Notice", "lockup_months": "Lock-up",
                "min_investment": "Minimum"}
        tdf = pd.DataFrame([{"Fund": e["fund"] + (f" ({e['share_class']})" if e["share_class"] else ""),
                             **{label: cell(e, m) for m, label in cols.items()},
                             "Max wait (days)": e.get("liquidity", {}).get("max_days_from_request_to_dealing_date")}
                            for e in terms])
        ev = st.dataframe(tdf, hide_index=True, width="stretch", on_select="rerun", selection_mode="single-row",
                          column_config={"Fund": st.column_config.TextColumn(width="large"),
                                         "Max wait (days)": st.column_config.NumberColumn(width="small")})
        sel_rows = ev.selection.rows if ev and ev.selection else []
        if sel_rows:
            e = terms[sel_rows[0]]
            with st.container(border=True):
                for m, t in e["terms"].items():
                    st.markdown(f"**{METRIC_LABELS[m]}**: {t['display']} · {t['document']}, page {t['page']}"
                                + (" · whole fund" if t["applies_to"] == "whole fund" and e["share_class"] else "")
                                + (" · changed over time" if t.get("changed_over_time") else ""))
                    st.code(t["quote"], language=None, wrap_lines=True)
    else:
        st.caption("No fund terms on file yet.")

    st.subheader("Data coverage")
    cov = tool_data_coverage(picked).data["funds"]
    st.dataframe(pd.DataFrame([{
        "Fund": c["fund"],
        "Months of returns": c["monthly_returns"]["months"] if c["monthly_returns"] else 0,
        "From": c["monthly_returns"]["first"] if c["monthly_returns"] else "",
        "To": c["monthly_returns"]["last"] if c["monthly_returns"] else "",
        "Gaps": ", ".join(c["monthly_returns"]["gaps"]) if c["monthly_returns"] else "",
        "Months stale": c["monthly_returns"]["months_behind_latest_in_database"] if c["monthly_returns"] else None,
        "Awaiting review": c["values_awaiting_review"],
        "Conflicting periods": c["periods_with_conflicting_sources"],
        "Documents": c["documents"]} for c in cov]), hide_index=True, width="stretch")

def page_alerts() -> None:
    from docintel import monitor

    st.title("Alerts")
    st.caption(f"Fixed rules run on accepted data every time this page loads. A return more than {monitor.OUTLIER_Z:g} "
               f"standard deviations from the fund's own history, an estimate revised by {monitor.REVISION_MIN * 1e4:.0f} bp "
               f"or more, assets down {monitor.AUM_DROP_MIN:.0%} or more in a month, returns {monitor.STALE_MONTHS}+ months "
               "behind, a term that changed between documents, or a reported figure the returns don't support. "
               "No model decides what is an alert.")
    alerts = monitor.run_rules()
    if not alerts:
        st.info("No rule fired on the accepted data.")
        return
    c1, c2 = st.columns([2, 3])
    rules = c1.multiselect("Rules", list(monitor.RULES), format_func=monitor.RULES.get)
    funds = c2.multiselect("Funds", sorted({a.fund for a in alerts}))
    shown = [a for a in alerts if (not rules or a.rule in rules) and (not funds or a.fund in funds)]
    high = sum(a.severity == "high" for a in shown)
    st.markdown(f"**{len(shown)} alerts**, {high} high severity")
    for a in shown:
        with st.container(border=True):
            st.markdown(f"{'🔴' if a.severity == 'high' else '🟠'} **{monitor.RULES[a.rule]}** · {a.fund}"
                        + (f" ({a.share_class})" if a.share_class else "") + f" · {a.period[:7]}")
            st.write(a.message)
            with st.expander(f"Evidence ({len(a.fact_ids)} {'value' if len(a.fact_ids) == 1 else 'values'})"):
                with session_scope() as s:
                    facts = [s.get(Fact, i) for i in a.fact_ids]
                    st.dataframe(pd.DataFrame([{
                        "Fact": f"F{f.id}", "Metric": METRIC_LABELS[f.metric], "Period": f.period_end,
                        "Value": format_value(f.metric, f.value, f.text_value) + (" (estimate)" if f.is_estimate else ""),
                        "Document": f.document.name, "Page/row": f.page, "Quote": f.source_quote} for f in facts if f]),
                        hide_index=True, width="stretch")


def page_ask() -> None:
    st.title("Ask")
    st.caption("Answers come from the database through typed query tools. Every number cites the data point it came from.")
    examples = ["Which fund had the best January 2026 return?", "Is there anything across the funds I should look at this month?",
                "Which fund has the best Sharpe ratio over the months all funds share?",
                "Is Cobalt's reported drawdown consistent with its monthly returns?",
                "Which funds have a lock-up, and how long until we could get money out of each?"]
    cols = st.columns(len(examples))
    for c, q in zip(cols, examples):
        if c.button(q, width="stretch"):
            st.session_state["question"] = q
    q = st.chat_input("Ask about the ingested documents") or st.session_state.pop("question", None)
    history = st.session_state.setdefault("answers", [])
    if q:
        with st.spinner("Thinking..."):
            try:
                history.insert(0, (q, ask(q)))
            except Exception as e:
                st.error(f"{type(e).__name__}: {e}")
    for question, a in history:
        with st.chat_message("user"):
            st.write(question)
        with st.chat_message("assistant"):
            st.markdown(a.text)
            if a.fact_ids:
                with st.expander(f"Sources ({len(a.fact_ids)} data points)"):
                    df = facts_frame(True)
                    st.dataframe(df[df["fact_id"].isin(a.fact_ids)][["fact_id", "fund", "metric", "period_end", "value", "document", "page", "quote"]],
                                 hide_index=True, width="stretch")
            with st.expander("Tool calls"):
                st.json(a.trace, expanded=False)
            st.caption(f"Cost ${a.cost_usd:.4f}")


def page_documents() -> None:
    from docintel.pipeline import reprocess

    st.title("Documents")
    df = documents_frame()
    if df.empty:
        st.info("No documents yet.")
        return
    event = st.dataframe(df.drop(columns=["id"]), hide_index=True, width="stretch", on_select="rerun", selection_mode="single-row")
    rows = event.selection.rows if event and event.selection else []
    if not rows:
        st.caption("Select a document to see its extraction runs, values and parsed text.")
        return
    doc_id = int(df.iloc[rows[0]]["id"])
    with session_scope() as s:
        d = s.get(Document, doc_id)
        st.subheader(d.name)
        if d.error:
            st.warning(d.error)
        runs = pd.DataFrame([{"step": r.step, "model": r.model, "prompt": r.prompt_version, "in tokens": r.input_tokens,
                              "out tokens": r.output_tokens, "cost $": r.cost_usd, "latency ms": r.latency_ms, "error": r.error}
                             for r in d.runs])
        st.markdown("**LLM calls**")
        st.dataframe(runs, hide_index=True, width="stretch")
        facts = pd.DataFrame([{"id": f.id, "fund": f.fund.name, "class": f.share_class, "metric": f.metric, "period": f.period_end,
                               "value": format_value(f.metric, f.value, f.text_value), "printed": f.value_as_printed, "status": f.status,
                               "failed checks": ", ".join(k for k, v in (f.checks or {}).items() if not v["ok"]), "page": f.page}
                              for f in d.facts])
        st.markdown("**Extracted values**")
        st.dataframe(facts, hide_index=True, width="stretch")
        with st.expander("Parsed text (what the model saw, and what quotes are checked against)"):
            st.text(d.text or "(no text layer)")
    if st.button("Re-run extraction"):
        with st.spinner("Re-processing..."):
            reprocess(doc_id)
        st.rerun()


def page_review() -> None:
    st.title("Review queue")
    st.caption("Values that failed a deterministic check. Nothing here is used in answers until a person accepts it.")
    with session_scope() as s:
        pending = s.scalars(select(Fact).where(Fact.status == "needs_review").order_by(Fact.document_id, Fact.id).limit(50)).all()
        if not pending:
            st.success("Nothing to review.")
        for f in pending:
            failed = {k: v for k, v in (f.checks or {}).items() if not v["ok"]}
            with st.container(border=True):
                c1, c2 = st.columns([3, 2])
                c1.markdown(f"**{f.fund.name}** {f.share_class or ''} · {METRIC_LABELS[f.metric]} · {f.period_end} → "
                            f"**{format_value(f.metric, f.value, f.text_value)}**  \n{f.document.name}, page {f.page}")
                c1.code(f.source_quote, language=None, wrap_lines=True)
                c2.markdown("\n".join(f"- ❌ `{k}` {v.get('detail', '')}" for k, v in failed.items()))
                b1, b2, b3 = c2.columns([1, 1, 2])
                allowed = METRICS[f.metric].allowed
                if allowed:
                    new_val = b3.selectbox("Corrected value", allowed, key=f"v{f.id}", label_visibility="collapsed",
                                           index=allowed.index(f.text_value) if f.text_value in allowed else 0)
                else:
                    new_val = b3.number_input("Corrected value (stored form)", value=float(f.value), format="%.6f", key=f"v{f.id}",
                                              label_visibility="collapsed")
                if b1.button("Accept", key=f"a{f.id}"):
                    if allowed:
                        f.text_value = new_val
                    else:
                        f.value = new_val
                    f.status, f.reviewed_by_human = "accepted", True
                    s.commit()
                    st.rerun()
                if b2.button("Reject", key=f"r{f.id}"):
                    f.status, f.reviewed_by_human = "rejected", True
                    s.commit()
                    st.rerun()

    st.subheader("Merge funds")
    st.caption("If the same fund arrived under two names, merge them. The alias is remembered for future documents.")
    with session_scope() as s:
        funds = {f.id: f"{f.name} ({len(f.aliases)} names)" for f in s.scalars(select(Fund).order_by(Fund.name))}
    if len(funds) >= 2:
        c1, c2, c3 = st.columns([3, 3, 1])
        keep = c1.selectbox("Keep", list(funds), format_func=funds.get)
        drop = c2.selectbox("Merge into it", [k for k in funds if k != keep], format_func=funds.get)
        if c3.button("Merge"):
            with session_scope() as s:
                merge_funds(s, keep, drop)
            st.rerun()


def page_connect() -> None:
    from docintel.connectors import gdrive

    st.title("Connect")
    st.subheader("Google Drive")
    creds = None
    try:
        creds = gdrive.load_credentials()
    except Exception as e:
        st.warning(f"Stored Google token is invalid: {e}")
    if creds is None:
        if not settings.google_client_secrets.exists():
            st.error(f"Missing OAuth client file at `{settings.google_client_secrets}`. See README → Google OAuth setup.")
        if st.button("Connect Google Drive", type="primary", disabled=not settings.google_client_secrets.exists()):
            with st.spinner("Complete the Google sign-in in the browser tab that just opened..."):
                gdrive.connect_interactive()
            st.rerun()
    else:
        st.success("Google Drive connected (read-only).")
        with session_scope() as s:
            current = get_state(s, "drive_folder_id") or settings.drive_folder_id or ""
        drive = gdrive.DriveFolder(current or "root", creds)
        folders = {f["id"]: f["name"] for f in drive.list_folders()}
        choice = st.selectbox("Watched folder", ["", *folders], index=([*folders].index(current) + 1) if current in folders else 0,
                              format_func=lambda k: folders.get(k, "Choose a folder...") if k else "Choose a folder...")
        pasted = st.text_input("...or paste a folder link", value="" if current in folders else current)
        c1, c2, c3 = st.columns(3)
        if c1.button("Save and sync now", type="primary"):
            folder = gdrive.folder_id_from(pasted) if pasted else choice
            with session_scope() as s:
                set_state(s, "drive_folder_id", folder or None)
            SYNC.trigger()
            st.success("Saved. Sync started in the background; new files appear on the Overview page.")
        if c2.button("Sync now"):
            SYNC.trigger()
        if c3.button("Disconnect"):
            gdrive.disconnect()
            st.rerun()
        if SYNC.last_report:
            r = SYNC.last_report
            st.caption(f"Last sync: {r.seen} files seen, {len(r.ingested)} new, {len(r.errors)} errors")
            for e in r.errors:
                st.error(e)

    st.subheader("Without Drive")
    up = st.file_uploader("Upload documents", accept_multiple_files=True, type=["pdf", "csv", "html", "htm", "eml", "txt"])
    if up and st.button("Ingest uploads"):
        from docintel.pipeline import ingest_bytes

        bar = st.progress(0.0)
        for i, f in enumerate(up):
            ingest_bytes(source="upload", source_id=f.name, name=f.name, data=f.getvalue(), mime_type=f.type or "")
            bar.progress((i + 1) / len(up))
        st.success(f"Ingested {len(up)} files.")
    corpus = ROOT / "evals" / "corpus"
    if corpus.exists() and st.button("Load the demo corpus (21 synthetic manager documents)"):
        from docintel.connectors.local import LocalFolder
        from docintel.sync import sync_once

        with st.spinner("Processing demo corpus... (about a minute)"):
            r = sync_once(LocalFolder(corpus))
        st.success(f"Ingested {len(r.ingested)} documents.")


def page_runs() -> None:
    from docintel import observe

    st.title("Runs")
    st.caption("Every document processed and every question asked leaves a trace: each step, each model call and "
               "retry, what the checks decided, and what it cost. A run that fails still keeps its trace, because "
               "traces are written separately from the data the run rolls back.")
    rs = observe.runs(500)
    if not rs:
        st.info("No runs traced yet. Process a document or ask a question.")
        return
    sm = observe.summary(rs)
    cols = st.columns(6)
    cols[0].metric("Runs", sm["runs"])
    cols[1].metric("Clean", sm["ok"])
    cols[2].metric("Recovered", sm["recovered"], help="Something went wrong on the way (a retry, a fallback, a tool "
                   "error) and the harness dealt with it.")
    cols[3].metric("Failed", sm["failed"])
    cols[4].metric("Latency p50 / p95", f"{sm['p50_ms'] / 1000:.1f}s / {sm['p95_ms'] / 1000:.1f}s")
    cols[5].metric("Model spend", f"${sm['cost_usd']:.2f}", f"{sm['llm_calls']} calls, {sm['retries']} retries", delta_color="off")

    broken = observe.error_breakdown(rs)
    if broken:
        with st.expander(f"Where things went wrong ({sum(b['count'] for b in broken)} events)", expanded=sm["failed"] > 0):
            st.dataframe(pd.DataFrame(broken), hide_index=True, width="stretch")

    c1, c2 = st.columns([1, 3])
    kind = c1.selectbox("Kind", ["all", "ingest", "ask"], format_func={"all": "All", "ingest": "Documents", "ask": "Questions"}.get)
    outcome = c2.multiselect("Outcome", ["ok", "recovered", "failed"])
    shown = [r for r in rs if (kind == "all" or r["kind"] == kind) and (not outcome or r["outcome"] in outcome)]
    icon = {"ok": "✅", "recovered": "🟡", "failed": "❌"}
    table = pd.DataFrame([{
        "": icon[r["outcome"]], "Kind": "document" if r["kind"] == "ingest" else "question", "Run": r["label"],
        "When": r["at"], "Seconds": r["duration_ms"] / 1000, "Model calls": r["llm_calls"], "Retries": r["retries"],
        "Tokens": r["input_tokens"] + r["output_tokens"], "Cost": r["cost_usd"], "Problem": r["error"] or ""} for r in shown])
    st.caption("Select a run to see its trace.")
    ev = st.dataframe(table, hide_index=True, width="stretch", on_select="rerun", selection_mode="single-row",
                      column_config={"Run": st.column_config.TextColumn(width="large"),
                                     "When": st.column_config.DatetimeColumn(format="MMM D, HH:mm:ss"),
                                     "Seconds": st.column_config.NumberColumn(format="%.1f"),
                                     "Cost": st.column_config.NumberColumn(format="$%.4f")})
    rows = ev.selection.rows if ev and ev.selection else []
    if not rows and shown:
        rows = [next((i for i, r in enumerate(shown) if r["outcome"] != "ok"), 0)]
    if rows:
        r = shown[rows[0]]
        with st.container(border=True):
            st.markdown(f"{icon[r['outcome']]} **{r['label']}** · trace `{r['trace_id']}`")
            mark = {"ok": "🟢", "error": "🔴", "retry": "🟠", "info": "⚪"}
            for e in observe.run_events(r["trace_id"]):
                d = dict(e["detail"])
                head = f"{mark[e['status']]} `{e['step']}`"
                if e["duration_ms"] is not None:
                    head += f" · {e['duration_ms'] / 1000:.2f}s"
                if "model" in d:
                    head += f" · {d.pop('model')}"
                if "cost_usd" in d:
                    head += f" · {d.pop('input_tokens', 0):,} in / {d.pop('output_tokens', 0):,} out · ${d.pop('cost_usd'):.4f}"
                line = " · ".join(f"{k.replace('_', ' ')}: {v}" for k, v in d.items() if k not in ("input", "text"))
                indent = "&nbsp;" * 6 if e["step"].startswith(("llm.", "tool.")) else ""
                st.markdown(indent + head + (f"  \n{indent}<small>{line}</small>" if line else ""), unsafe_allow_html=True)
                if "text" in d:
                    st.caption(d["text"])


def page_evals() -> None:
    import altair as alt

    from evals import history

    st.title("Evals")
    st.caption("Every eval run is committed as a report, and this page is read straight from those reports. The corpus "
               "has a known right answer for every value, so each run says what was found, what was wrong, what went to "
               "a person and what it cost. When a run exposes a failure, the fix and the guard against it are logged below.")
    runs_ = history.load_runs()
    if not runs_:
        st.info("No eval reports found in evals/results.")
        return
    last, first = runs_[-1], runs_[0]
    cols = st.columns(6)
    cols[0].metric("Values found", f"{last['found']}/{last['expected_values']}")
    cols[1].metric("Wrong values accepted", last["wrong_values"] if last["auto_accept_precision"] == 1 else "see run")
    cols[2].metric("Sent to a person", f"{last['review_rate']:.1%}", f"{(last['review_rate'] - first['review_rate']) * 100:+.1f} pts since run 1",
                   delta_color="inverse")
    cols[3].metric("Questions right", f"{last['questions_right']}/{last['questions']}")
    cols[4].metric("Eval set", f"{last['documents']} docs", f"+{last['expected_values'] - first['expected_values']} values since run 1")
    cols[5].metric("Cost of a full run", f"${last['cost_usd']:.2f}")
    st.caption(f"Latest run: {last['run']} ({last['date']} UTC). Reproduce with `python -m evals.run_evals`.")

    df = pd.DataFrame(runs_)
    df["n"] = range(1, len(df) + 1)
    long = pd.concat([
        df.assign(series="Values found %", y=df["recall"] * 100),
        df.assign(series="Questions right %", y=df["questions_right"] / df["questions"].clip(lower=1) * 100),
        df.assign(series="Not sent to a person %", y=(1 - df["review_rate"]) * 100)])
    left, right = st.columns([3, 2], gap="large")
    with left:
        st.subheader("Run history")
        base = alt.Chart(long).encode(
            x=alt.X("run:N", sort=list(df["run"]), title=None, axis=alt.Axis(labelAngle=-30)),
            y=alt.Y("y:Q", title="%", scale=alt.Scale(domain=[75, 100.5])),
            color=alt.Color("series:N", title=None, legend=alt.Legend(orient="bottom"),
                            scale=alt.Scale(range=["#2b6cb0", "#2f9e44", "#e8590c"])),
            tooltip=["run", "series", alt.Tooltip("y:Q", format=".1f"), "documents", "expected_values"])
        st.altair_chart((base.mark_line(strokeWidth=2.5) + base.mark_circle(size=70)).properties(height=320), width="stretch")
        st.caption("Dips are the eval set getting harder or a change being caught: run-4 added the hard tier, "
                   "run-9 added fund terms, run-11 added alerts. Each dip was fixed before the next run.")
    with right:
        st.subheader("The eval set grew with the system")
        size = alt.Chart(df).mark_bar(color="#868e96", cornerRadiusEnd=3).encode(
            x=alt.X("run:N", sort=list(df["run"]), title=None, axis=alt.Axis(labelAngle=-30)),
            y=alt.Y("expected_values:Q", title="Values with a known answer"), tooltip=["run", "documents", "expected_values", "questions"])
        st.altair_chart(size.properties(height=320), width="stretch")

    st.subheader("What the evals caught, and what changed")
    imp = pd.DataFrame(history.improvements())
    counts = imp["cause"].value_counts()
    st.caption("Failures by root cause: " + " · ".join(f"**{k}** {v}" for k, v in counts.items())
               + ". Most fixes are in code around the model, not in the prompt.")
    st.dataframe(imp.rename(columns={"found_in": "Found in", "fixed_in": "Fixed by", "cause": "Root cause", "symptom": "What went wrong",
                                     "fix": "Fix", "guard": "What guards it now"})[
        ["Found in", "Root cause", "What went wrong", "Fix", "What guards it now", "Fixed by"]],
        hide_index=True, width="stretch", row_height=72,
        column_config={c: st.column_config.TextColumn(width="large") for c in ("What went wrong", "Fix", "What guards it now")})

    st.subheader("All runs")
    st.dataframe(df[["run", "date", "documents", "expected_values", "found", "wrong_values", "auto_accept_precision", "review_rate",
                     "questions_right", "questions", "cost_usd"]].iloc[::-1], hide_index=True, width="stretch",
                 column_config={"review_rate": st.column_config.NumberColumn("sent to a person", format="percent"),
                                "auto_accept_precision": st.column_config.NumberColumn("accepted and right", format="percent"),
                                "cost_usd": st.column_config.NumberColumn("cost", format="$%.2f")})
    still = history.review_items(last["file"])
    if still:
        st.subheader("Still open in the latest run")
        st.dataframe(pd.DataFrame(still), hide_index=True, width="stretch")
    for name, md in history.writeups().items():
        with st.expander(md.splitlines()[0].lstrip("# ")):
            st.markdown(md.split("\n", 1)[1])


PAGES = {
    "Overview": page_overview,
    "Data": page_data,
    "Compare": page_compare,
    "Alerts": page_alerts,
    "Ask": page_ask,
    "Documents": page_documents,
    "Review queue": page_review,
    "Runs": page_runs,
    "Evals": page_evals,
    "Connect": page_connect,
}
with st.sidebar:
    st.header("📄 Doc Intelligence")
    if "goto" in st.session_state:
        st.session_state["nav"] = st.session_state.pop("goto")
    choice = st.radio("Go to", list(PAGES), label_visibility="collapsed", key="nav")
    c = counts()
    if c["review"]:
        st.warning(f"{c['review']} values need review")
    if not os.getenv("ANTHROPIC_API_KEY"):
        st.error("ANTHROPIC_API_KEY is not set. Copy .env.example to .env and add a key; browsing works, ingesting and Ask don't.")
PAGES[choice]()
