"""End-to-end pipeline with a scripted LLM: proves the plumbing, routing, validation and provenance."""

from docintel import llm
from docintel.llm import CallStats
from docintel.schemas import DocumentClassification, DocumentExtraction, ExtractedFund, ExtractedValue

DOC = "Meridian_Letter_September_2026.pdf"


def _extraction(hallucinate: bool) -> DocumentExtraction:
    values = [
        ExtractedValue(metric="monthly_return", period="2026-09", value_as_printed="1.56%", value=1.56, unit="percent",
                       source_quote="Fund returned 1.56% net of fees in September", page=1),
        ExtractedValue(metric="ytd_return", period="2026-09-30", value_as_printed="+15.95%", value=15.95, unit="percent",
                       source_quote="bringing year-to-date performance to +15.95%", page=1),
    ]
    if hallucinate:
        values.append(ExtractedValue(metric="fund_aum", period="2026-09-30", value_as_printed="$850mm", value=850,
                                     unit="currency", scale="millions", source_quote="Fund assets of $850mm", page=1))
    return DocumentExtraction(doc_type="investor_letter", as_of_date="2026-09-30",
                              funds=[ExtractedFund(fund_name="Meridian Equity Long/Short Fund", values=values)])


class ScriptedLLM:
    def __init__(self):
        self.calls = []

    def parse(self, *, model, system, content, output, effort="medium"):
        self.calls.append((model, output.__name__))
        stats = CallStats(model, 5, 1000, 200)
        if output is DocumentClassification:
            return DocumentClassification(doc_type="investor_letter", is_financial=True, reason="letter"), stats
        # The first (cheaper) model hallucinates; the escalation model does not.
        return _extraction(hallucinate=(model == "claude-sonnet-5-5")), stats


def test_pipeline_validates_escalates_and_records_provenance(db, corpus):
    from sqlalchemy import select

    from docintel.db import Document, ExtractionRun, Fact, session_scope
    from docintel.pipeline import ingest_bytes

    fake = ScriptedLLM()
    llm.set_client(fake)
    try:
        data = (corpus / DOC).read_bytes()
        doc_id = ingest_bytes(source="local", source_id=DOC, name=DOC, data=data, mime_type="application/pdf")
        assert ingest_bytes(source="local", source_id=DOC, name=DOC, data=data) is None  # idempotent
    finally:
        llm.set_client(None)

    assert [c[1] for c in fake.calls] == ["DocumentClassification", "DocumentExtraction", "DocumentExtraction"]
    assert [c[0] for c in fake.calls] == ["claude-haiku-5-5", "claude-sonnet-5-5", "claude-opus-5-5"]
    with session_scope() as s:
        doc = s.get(Document, doc_id)
        facts = s.scalars(select(Fact).where(Fact.document_id == doc_id)).all()
        steps = [r.step for r in s.scalars(select(ExtractionRun).where(ExtractionRun.document_id == doc_id))]
        assert doc.status == "processed"
        assert steps == ["classify", "extract", "escalate"]
        assert {f.metric for f in facts} == {"monthly_return", "ytd_return"}  # hallucinated AUM gone
        assert all(f.status == "accepted" and f.page == 1 for f in facts)
        mr = next(f for f in facts if f.metric == "monthly_return")
        assert abs(mr.value - 0.0156) < 1e-12


def test_unescalated_hallucination_goes_to_review(db, corpus, monkeypatch):
    from sqlalchemy import select

    from docintel.config import settings
    from docintel.db import Fact, session_scope
    from docintel.pipeline import ingest_bytes

    class AlwaysHallucinates(ScriptedLLM):
        def parse(self, *, model, system, content, output, effort="medium"):
            out, stats = super().parse(model=model, system=system, content=content, output=output, effort=effort)
            return (_extraction(True), stats) if output is DocumentExtraction else (out, stats)

    llm.set_client(AlwaysHallucinates())
    try:
        doc_id = ingest_bytes(source="local", source_id="x", name=DOC, data=(corpus / DOC).read_bytes())
    finally:
        llm.set_client(None)
    with session_scope() as s:
        aum = s.scalars(select(Fact).where(Fact.document_id == doc_id, Fact.metric == "fund_aum")).one()
        assert aum.status == "needs_review"
        assert not aum.checks["quote_in_source"]["ok"]


def test_a_file_removed_from_the_folder_leaves_the_table(db, tmp_path):
    from sqlalchemy import select

    from docintel.connectors.local import LocalFolder
    from docintel.db import Document, Fact, session_scope
    from docintel.sync import sync_once

    csv = "as_of_date,fund_name,net_return\n2026-01-31,Alpha Fund,0.01\n2026-02-28,Alpha Fund,0.02\n"
    (tmp_path / "a.csv").write_text(csv)
    fake = ScriptedCsvLLM()
    llm.set_client(fake)
    try:
        assert sync_once(LocalFolder(tmp_path)).ingested == ["a.csv"]
        (tmp_path / "a.csv").unlink()
        rep = sync_once(LocalFolder(tmp_path))
    finally:
        llm.set_client(None)
    assert rep.removed == ["a.csv"]
    with session_scope() as s:
        assert s.scalar(select(Document)).status == "superseded"
        # The values stay on record with their document, and none of them counts any more.
        assert {f.status for f in s.scalars(select(Fact))} == {"superseded"}


class ScriptedCsvLLM:
    def parse(self, *, model, system, content, output, effort="medium"):
        from docintel.schemas import ColumnMetric, CsvMapping

        return CsvMapping(layout="long", fund_column="fund_name", date_column="as_of_date",
                          metric_columns=[ColumnMetric(column="net_return", metric="monthly_return", unit="decimal_fraction")]), \
            CallStats(model, 5, 100, 50)


def test_corroboration_accepts_only_unverifiable_values_another_document_confirms(db):
    from datetime import date

    from docintel.db import Document, Fact, session_scope
    from docintel.normalize import resolve_fund
    from docintel.pipeline import corroborate

    no_text = {"quote_in_source": {"ok": False, "detail": "no text layer (scanned); cannot verify quote"}}
    with session_scope() as s:
        scan = Document(source="t", source_id="scan", name="scan.pdf", mime_type="", content_hash="a", status="needs_review")
        text = Document(source="t", source_id="text", name="text.pdf", mime_type="", content_hash="b", status="processed")
        s.add_all([scan, text])
        s.flush()
        fid = resolve_fund(s, "Alpha Fund").id

        def fact(doc, metric, d, v, status, checks, cls=None):
            f = Fact(document=doc, fund_id=fid, share_class=cls, metric=metric, period_end=d, value=v, value_as_printed=str(v),
                     source_quote="q", page=1, status=status, checks=checks)
            s.add(f)
            return f

        ok = {"quote_in_source": {"ok": True}}
        fact(text, "monthly_return", date(2026, 8, 31), 0.0152, "accepted", ok)
        fact(text, "management_fee_rate", date(2026, 10, 31), 0.015, "accepted", ok)
        same = fact(scan, "monthly_return", date(2026, 8, 31), 0.0152, "needs_review", no_text, cls="Class A")
        term = fact(scan, "management_fee_rate", date(2026, 8, 31), 0.015, "needs_review", no_text)
        differs = fact(scan, "monthly_return", date(2026, 7, 31), 0.0435, "needs_review", no_text)
        bad = fact(scan, "monthly_return", date(2026, 8, 31), 0.0152, "needs_review",
                   {**no_text, "in_range": {"ok": False, "detail": "x"}}, cls="Class B")
        s.flush()
        assert corroborate(s, {fid}) == 2
        assert same.status == "accepted" and "text.pdf" in same.checks["corroborated"]["detail"]
        assert term.status == "accepted"  # a term restated later is the same term
        assert differs.status == "needs_review"  # nothing else states July
        assert bad.status == "needs_review"  # an implausible value is never waved through
        assert scan.status == "needs_review"
