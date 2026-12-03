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
        st.markdown(f"Value **{format_value(f.metric, f.value)}** (printed as `{f.value_as_printed}`)"
                    + (" · *estimate*" if f.is_estimate else ""))
        where = "row" if f.document.name.lower().endswith(".csv") else "page"
        st.markdown(f"Source: **{f.document.name}**, {where} {f.page}")
        st.code(f.source_quote, language=None, wrap_lines=True)
        checks = pd.DataFrame([{"check": k, "ok": "✅" if v["ok"] else "❌", "detail": v.get("detail", "")} for k, v in (f.checks or {}).items()])
        if not checks.empty:
            st.dataframe(checks, hide_index=True, width="stretch")
        if f.reviewed_by_human:
            st.caption("Reviewed by a person.")


# --------------------------------------------------------------------------- #
# Pages
# --------------------------------------------------------------------------- #


def page_overview() -> None:
    st.title("Fund Document Intelligence")
    st.caption("Drop manager documents into the watched Drive folder. They are parsed, extracted, checked and land here.")

    @st.fragment(run_every=10)
    def live():
        c = counts()
        cols = st.columns(5)
        cols[0].metric("Documents", c["docs"])
        cols[1].metric("Funds", c["funds"])
        cols[2].metric("Accepted data points", c["accepted"])
        cols[3].metric("Needs review", c["review"])
        cols[4].metric("LLM spend", f"${c['cost']:.2f}")
        with session_scope() as s:
            folder = get_state(s, "drive_folder_id") or settings.drive_folder_id
            last = get_state(s, "last_sync:gdrive")
        if folder:
            st.caption(f"Watching Drive folder `{folder}` · last sync {last or 'never'} · every {settings.sync_interval_seconds}s"
                       + (f" · ⚠️ {SYNC.last_error}" if SYNC.last_error else ""))
        else:
            st.info("No Drive folder connected yet. Go to **Connect** to link Google Drive, or load the demo corpus.")
        df = documents_frame()
        st.subheader("Recent documents")
        st.dataframe(df.drop(columns=["id"]).head(25), hide_index=True, width="stretch")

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

    if METRICS[metric].kind.value in ("return", "rate"):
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
        column_config={"display": st.column_config.NumberColumn(METRIC_LABELS[metric], format=fmt),
                       "fact_id": st.column_config.NumberColumn("id"), "conflict": st.column_config.CheckboxColumn("sources disagree")},
    )
    st.download_button("Download CSV", sel.drop(columns=["display"]).to_csv(index=False), f"{metric}.csv", "text/csv")
    rows = event.selection.rows if event and event.selection else []
    if rows:
        with st.container(border=True):
            show_evidence(int(table.sort_values(["fund", "period_end"]).iloc[rows[0]]["fact_id"]))


def heatmap(grid: pd.DataFrame):
    """Red-to-green cells with blanks left blank (Streamlit shows NaN as "None" otherwise)."""
    from matplotlib import colormaps
    from matplotlib.colors import to_hex

    cmap = colormaps["RdYlGn"]

    def color(v):
        if pd.isna(v):
            return ""
        x = min(max((v + 5) / 10, 0), 1)
        r, g, b, _ = cmap(x)
        ink = "#000" if 0.2 < x < 0.8 else "#fff"
        return f"background-color: {to_hex((r, g, b))}; color: {ink}"

    text = grid.map(lambda v: "" if pd.isna(v) else f"{v:.2f}")
    colors = grid.map(color)
    return text.style.apply(lambda _: colors, axis=None)


def page_ask() -> None:
    st.title("Ask")
    st.caption("Answers come from the database through typed query tools. Every number cites the data point it came from.")
    examples = ["Which fund had the best January 2026 return?", "What was Northbrook's YTD return as of October 2026?",
                "Compound Larkspur's returns for Q1 2026", "Which funds had a negative September 2026?"]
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
                               "value": format_value(f.metric, f.value), "printed": f.value_as_printed, "status": f.status,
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
                            f"**{format_value(f.metric, f.value)}**  \n{f.document.name}, page {f.page}")
                c1.code(f.source_quote, language=None, wrap_lines=True)
                c2.markdown("\n".join(f"- ❌ `{k}` {v.get('detail', '')}" for k, v in failed.items()))
                b1, b2, b3 = c2.columns([1, 1, 2])
                new_val = b3.number_input("Corrected value (stored form)", value=float(f.value), format="%.6f", key=f"v{f.id}",
                                          label_visibility="collapsed")
                if b1.button("Accept", key=f"a{f.id}"):
                    f.value, f.status, f.reviewed_by_human = new_val, "accepted", True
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


PAGES = {
    "Overview": page_overview,
    "Data": page_data,
    "Ask": page_ask,
    "Documents": page_documents,
    "Review queue": page_review,
    "Connect": page_connect,
}
with st.sidebar:
    st.header("📄 Doc Intelligence")
    choice = st.radio("Go to", list(PAGES), label_visibility="collapsed")
    c = counts()
    if c["review"]:
        st.warning(f"{c['review']} values need review")
    if not os.getenv("ANTHROPIC_API_KEY"):
        st.error("ANTHROPIC_API_KEY is not set. Copy .env.example to .env and add a key; browsing works, ingesting and Ask don't.")
PAGES[choice]()
