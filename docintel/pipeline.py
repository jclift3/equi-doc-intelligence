"""Ingestion pipeline: bytes from any connector -> validated, provenance-linked facts.

    parse (code) -> classify (small LLM) -> extract (LLM) -> validate (code)
        -> escalate to a stronger model if checks fail -> resolve funds (code) -> store

Idempotent: a file is keyed by (source, source_id, content_hash). Re-syncing an
unchanged file is a no-op; an edited file supersedes its previous version.
"""

from __future__ import annotations

import hashlib
import logging
import re
from datetime import date, datetime

from sqlalchemy import select
from sqlalchemy.orm import Session

from . import extract as ex
from .config import DATA_DIR, settings
from .db import Document, ExtractionRun, Fact, session_scope
from .llm import LLMError
from .normalize import canonical_share_class, parse_period, resolve_fund
from .parsing import parse
from .validate import Candidate, check_document, check_value

log = logging.getLogger(__name__)
FILES_DIR = DATA_DIR / "files"


def ingest_bytes(
    *,
    source: str,
    source_id: str,
    name: str,
    data: bytes,
    mime_type: str = "",
    modified_at: datetime | None = None,
) -> int | None:
    """Ingest one file. Returns the document id, or None if this exact version was already ingested."""
    content_hash = hashlib.sha256(data).hexdigest()
    with session_scope() as s:
        existing = s.scalar(
            select(Document).where(
                Document.source == source, Document.source_id == source_id, Document.content_hash == content_hash
            )
        )
        if existing:
            return None
        for old in s.scalars(
            select(Document).where(Document.source == source, Document.source_id == source_id, Document.status != "superseded")
        ):
            old.status = "superseded"
            old.facts.clear()

        FILES_DIR.mkdir(parents=True, exist_ok=True)
        path = FILES_DIR / f"{content_hash[:16]}_{re.sub(r'[^A-Za-z0-9._-]+', '_', name)}"
        path.write_bytes(data)
        doc = Document(
            source=source,
            source_id=source_id,
            name=name,
            mime_type=mime_type,
            content_hash=content_hash,
            source_modified_at=modified_at,
            status="processing",
            raw_bytes_path=str(path),
        )
        s.add(doc)
        s.flush()
        doc_id = doc.id

    try:
        process_document(doc_id, data)
    except Exception as e:  # keep the sync loop alive; the UI shows the error
        log.exception("processing failed for %s", name)
        with session_scope() as s:
            doc = s.get(Document, doc_id)
            doc.status, doc.error = "failed", f"{type(e).__name__}: {e}"
    return doc_id


def process_document(doc_id: int, data: bytes) -> None:
    routes = settings.models
    with session_scope() as s:
        doc = s.get(Document, doc_id)
        parsed = parse(data, doc.name, doc.mime_type)
        doc.page_count = len(parsed.pages)
        doc.has_text_layer = parsed.has_text_layer
        doc.text = parsed.full_text if parsed.kind != "unsupported" else None

        if parsed.kind == "unsupported":
            doc.status, doc.error = "skipped", "unsupported file type"
            return

        if parsed.kind == "csv":
            doc.doc_type = "performance_report"
            cands = _csv_candidates(s, doc, parsed.table)
        else:
            cls, step = ex.classify(parsed, data, doc.name, routes.classify)
            _log_run(s, doc, step)
            doc.doc_type = cls.doc_type
            if not cls.is_financial or cls.doc_type == "other":
                doc.status = "skipped"
                doc.error = f"not a fund document: {cls.reason}"
                return
            cands = _doc_candidates(s, doc, parsed, data)

        run_id = max((r.id for r in doc.runs), default=None)
        _store(s, doc, cands, run_id)
        doc.status = "needs_review" if any(not c.passed for c in cands) else "processed"
        if not cands:
            doc.status, doc.error = "needs_review", "no values extracted"


def _validate(
    cands: list[Candidate], parsed_pages: list[str], has_text: bool, as_of: date | None = None
) -> list[Candidate]:
    for c in cands:
        check_value(c, parsed_pages, has_text, as_of=as_of)
    check_document(cands)
    return cands


def _score(cands: list[Candidate]) -> tuple[int, int]:
    passed = sum(c.passed for c in cands)
    return passed, -(len(cands) - passed)


def _doc_candidates(s: Session, doc: Document, parsed, data: bytes) -> list[Candidate]:
    routes = settings.models
    result, step = ex.extract(parsed, data, doc.name, routes.extract)
    _log_run(s, doc, step)
    _set_as_of(doc, result.as_of_date)
    cands = _validate(ex.extraction_to_candidates(result), parsed.pages, parsed.has_text_layer, doc.as_of_date)

    failed = [c for c in cands if not c.passed]
    ratio = len(failed) / len(cands) if cands else 1.0
    if parsed.has_text_layer and ratio > settings.escalation_failure_ratio and routes.escalate != routes.extract:
        try:
            result2, step2 = ex.extract(parsed, data, doc.name, routes.escalate, step="escalate")
            _log_run(s, doc, step2)
            as_of2 = parse_period("fund_aum", result2.as_of_date) if result2.as_of_date else doc.as_of_date
            cands2 = _validate(ex.extraction_to_candidates(result2), parsed.pages, parsed.has_text_layer, as_of2)
            if _score(cands2) > _score(cands):
                cands = cands2
                _set_as_of(doc, result2.as_of_date)
        except LLMError as e:
            _log_run(s, doc, ex.LLMStep("escalate", routes.escalate, None, None, str(e)))
    return cands


def _csv_candidates(s: Session, doc: Document, df) -> list[Candidate]:
    routes = settings.models
    last_error = None
    for model in dict.fromkeys([routes.classify, routes.escalate]):  # cheap first, then strong
        mapping, step = ex.map_csv(df, doc.name, model)
        try:
            cands = ex.apply_csv_mapping(mapping, df)
            ex.check_coverage(mapping, df, cands)
        except ex.MappingError as e:
            step.error = str(e)
            _log_run(s, doc, step)
            last_error = e
            continue
        _log_run(s, doc, step)
        return _validate(cands, [], True)
    raise last_error or RuntimeError("CSV mapping failed")


def _set_as_of(doc: Document, as_of: str | None) -> None:
    if as_of:
        doc.as_of_date = parse_period("fund_aum", as_of)


def _log_run(s: Session, doc: Document, step: "ex.LLMStep") -> None:
    st = step.stats
    s.add(
        ExtractionRun(
            document=doc,
            step=step.step,
            model=step.model,
            prompt_version=ex.PROMPT_VERSION,
            latency_ms=st.latency_ms if st else None,
            input_tokens=st.input_tokens if st else None,
            output_tokens=st.output_tokens if st else None,
            cost_usd=st.cost_usd if st else None,
            output=step.output,
            error=step.error,
        )
    )
    s.flush()


def _store(s: Session, doc: Document, cands: list[Candidate], run_id: int | None) -> None:
    for c in cands:
        if c.value is None:
            continue
        period_end = c.period_end or doc.as_of_date
        if period_end is None:
            continue
        fund = resolve_fund(s, c.fund_name)
        s.add(
            Fact(
                document=doc,
                fund_id=fund.id,
                share_class=canonical_share_class(c.share_class),
                metric=c.metric,
                period_end=period_end,
                value=c.value,
                text_value=c.text_value,
                currency=c.currency,
                is_estimate=c.is_estimate,
                value_as_printed=c.value_as_printed[:64],
                source_quote=c.source_quote,
                page=c.page,
                status="accepted" if c.passed else "needs_review",
                checks=c.checks,
                extraction_run_id=run_id,
            )
        )
        if c.metric == "strategy" and c.passed:
            fund.strategy = c.text_value


def reprocess(doc_id: int) -> None:
    """Re-run extraction for a stored document (e.g. after a prompt change)."""
    with session_scope() as s:
        doc = s.get(Document, doc_id)
        data = open(doc.raw_bytes_path, "rb").read()
        doc.facts.clear()
        doc.status, doc.error = "processing", None
    try:
        process_document(doc_id, data)
    except Exception as e:
        with session_scope() as s:
            doc = s.get(Document, doc_id)
            doc.status, doc.error = "failed", f"{type(e).__name__}: {e}"
