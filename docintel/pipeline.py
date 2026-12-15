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
from . import signals, trace
from .config import DATA_DIR, settings
from .db import Document, ExtractionRun, Fact, session_scope
from .grids import find_grids
from .llm import LLMError, ModelOutputError, TransientLLMError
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
    on_start=None,
) -> int | None:
    """Ingest one file. Returns the document id, or None if this exact version was already ingested.

    ``on_start(doc_id)`` is called once the document row exists, before it is read (the live feed uses it)."""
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
            # The old version stays on record with what was read from it; its values simply stop counting.
            old.status = "superseded"
            for f in old.facts:
                f.status = "superseded"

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
            attempts=0,
        )
        s.add(doc)
        s.flush()
        doc_id = doc.id

    if on_start is not None:
        on_start(doc_id)
    _run(doc_id, name, data)
    return doc_id


MAX_DOCUMENT_ATTEMPTS = 3


def _run(doc_id: int, name: str, data: bytes) -> None:
    """One traced processing attempt. All of a document's values are written in one transaction or not at all."""
    with session_scope() as s:
        doc = s.get(Document, doc_id)
        doc.attempts = (doc.attempts or 0) + 1
        attempt = doc.attempts
    with trace.start("ingest", name, doc_id) as t:
        t.event("attempt", n=attempt, bytes=len(data))
        try:
            process_document(doc_id, data)
        except Exception as e:  # keep the sync loop alive; the UI shows the error
            log.exception("processing failed for %s", name)
            retryable = isinstance(e, TransientLLMError)
            with session_scope() as s:
                doc = s.get(Document, doc_id)
                doc.status, doc.error = "failed", f"{type(e).__name__}: {e}"
            t.event("failed", "error", error=f"{type(e).__name__}: {e}"[:500], rolled_back=True,
                    will_retry=retryable and attempt < MAX_DOCUMENT_ATTEMPTS)
        else:
            with session_scope() as s:
                doc = s.get(Document, doc_id)
                t.event("done", "ok", document_status=doc.status, values=len(doc.facts),
                        needs_review=sum(f.status == "needs_review" for f in doc.facts))


def recover(stale_after_seconds: int = 600) -> list[str]:
    """Pick up what an earlier run left behind. Called at the start of every sync.

    * A document still "processing" after ``stale_after_seconds`` was interrupted (the process died
      mid-document). Nothing of it was committed, so it is simply run again.
    * A document that failed on a transient model error (timeouts, rate limits, an overloaded API,
      after the per-call retries were used up) is tried again, up to MAX_DOCUMENT_ATTEMPTS in total.
    Deterministic failures (a corrupt file, a refusal) are not retried: the answer would be the same.
    """
    from datetime import timedelta, timezone

    cutoff = datetime.now(timezone.utc) - timedelta(seconds=stale_after_seconds)
    todo = []
    with session_scope() as s:
        for d in s.scalars(select(Document).where(Document.status.in_(["processing", "failed"]))):
            when = d.ingested_at if d.ingested_at.tzinfo else d.ingested_at.replace(tzinfo=timezone.utc)
            interrupted = d.status == "processing" and when <= cutoff
            transient = d.status == "failed" and (d.error or "").startswith("TransientLLMError")
            if (interrupted or transient) and (d.attempts or 0) < MAX_DOCUMENT_ATTEMPTS and d.raw_bytes_path:
                todo.append((d.id, d.name, d.raw_bytes_path, "interrupted" if interrupted else "transient failure"))
    done = []
    for doc_id, name, path, why in todo:
        try:
            data = open(path, "rb").read()
        except OSError:
            continue
        log.info("recovering %s (%s)", name, why)
        with session_scope() as s:
            doc = s.get(Document, doc_id)
            doc.facts.clear()
            doc.status, doc.error = "processing", None
        _run(doc_id, name, data)
        done.append(name)
    return done


def process_document(doc_id: int, data: bytes) -> None:
    routes = settings.models
    t = trace.current()
    with session_scope() as s:
        doc = s.get(Document, doc_id)
        with t.span("parse") as sp:
            parsed = parse(data, doc.name, doc.mime_type)
            sp.set(kind=parsed.kind, pages=len(parsed.pages), text_layer=parsed.has_text_layer,
                   ocr=bool(getattr(parsed, "ocr_pages", None)))
        doc.page_count = len(parsed.pages)
        doc.has_text_layer = parsed.has_text_layer
        doc.text = parsed.full_text if parsed.kind != "unsupported" else None

        if parsed.kind == "unsupported":
            doc.status, doc.error = "skipped", "unsupported file type"
            t.event("skip", reason="unsupported file type")
            return

        if parsed.kind == "csv":
            doc.doc_type = "performance_report"
            cands, kept_run_id = _csv_candidates(s, doc, parsed.table), None
        else:
            with t.span("classify") as sp:
                cls, step = ex.classify(parsed, data, doc.name, routes.classify)
                sp.set(doc_type=cls.doc_type, is_financial=cls.is_financial, reason=cls.reason)
            _log_run(s, doc, step)
            doc.doc_type = cls.doc_type
            if not cls.is_financial or cls.doc_type == "other":
                doc.status = "skipped"
                doc.error = f"not a fund document: {cls.reason}"
                t.event("skip", reason=doc.error)
                return
            cands, kept_run_id = _doc_candidates(s, doc, parsed, data)

        run_id = kept_run_id or max((r.id for r in doc.runs if not r.error), default=None)
        with t.span("store") as sp:
            _store(s, doc, cands, run_id)
            doc.status = "needs_review" if any(not c.passed for c in cands) else "processed"
            if not cands:
                doc.status, doc.error = "needs_review", "no values extracted"
            s.flush()
            sp.set(accepted=sum(c.passed for c in cands), needs_review=sum(not c.passed for c in cands))
        with t.span("corroborate") as sp:
            sp.set(accepted_on_second_source=corroborate(s, {f.fund_id for f in doc.facts}))
        if parsed.kind != "csv" and signals.enabled():
            # The meaning layer. A reader or judge failure is recorded and leaves the numbers untouched.
            signals.run_for_document(s, doc, parsed, data)


def _check_summary(cands: list[Candidate]) -> dict:
    """What the deterministic checks decided, for the trace: how many passed and which checks failed how often."""
    failed: dict[str, int] = {}
    for c in cands:
        for k, v in (c.checks or {}).items():
            if not v["ok"]:
                failed[k] = failed.get(k, 0) + 1
    return {"values": len(cands), "passed": sum(c.passed for c in cands), "failed_checks": failed}


def _validate(
    cands: list[Candidate], parsed_pages: list[str], has_text: bool, as_of: date | None = None,
    ocr_pages: list[str] | None = None,
) -> list[Candidate]:
    for c in cands:
        check_value(c, parsed_pages, has_text, as_of=as_of, ocr_pages=ocr_pages)
    check_document(cands, parsed_pages)
    return cands


def _score(cands: list[Candidate]) -> tuple[int, int]:
    passed = sum(c.passed for c in cands)
    return passed, -(len(cands) - passed)


def _doc_candidates(s: Session, doc: Document, parsed, data: bytes) -> tuple[list[Candidate], int]:
    routes = settings.models
    t = trace.current()
    grids = find_grids(parsed)
    from .feedback import extraction_notes

    notes = extraction_notes(s)
    try:
        with t.span("extract", model=routes.extract, grids_found_by_code=len(grids)) as sp:
            result, step = ex.extract(parsed, data, doc.name, routes.extract, notes=notes)
            sp.set(funds=len(result.funds))
    except ModelOutputError as e:
        # The model's answer was unusable (cut off, unparsable, declined). Asking it again would repeat
        # the answer, so fall back to the stronger model once.
        if routes.escalate == routes.extract:
            raise
        _log_run(s, doc, ex.LLMStep("extract", routes.extract, None, None, str(e)))
        with t.span("fallback", model=routes.escalate, because=str(e)[:200]) as sp:
            result, step = ex.extract(parsed, data, doc.name, routes.escalate, step="escalate", notes=notes)
            sp.set(funds=len(result.funds))
        routes = type("R", (), {"extract": routes.escalate, "escalate": routes.escalate})()  # nothing stronger left
    kept_run = _log_run(s, doc, step)
    _set_as_of(doc, result.as_of_date)
    with t.span("validate") as sp:
        cands = _validate(ex.extraction_to_candidates(result, grids), parsed.pages, parsed.has_text_layer, doc.as_of_date, parsed.ocr_pages)
        sp.set(**_check_summary(cands))

    failed = [c for c in cands if not c.passed]
    ratio = len(failed) / len(cands) if cands else 1.0
    if parsed.has_text_layer and ratio > settings.escalation_failure_ratio and routes.escalate != routes.extract:
        with t.span("escalate", model=routes.escalate, failed_ratio=round(ratio, 3),
                    threshold=settings.escalation_failure_ratio) as sp:
            try:
                result2, step2 = ex.extract(parsed, data, doc.name, routes.escalate, step="escalate", notes=notes)
                run2 = _log_run(s, doc, step2)
                as_of2 = parse_period("fund_aum", result2.as_of_date) if result2.as_of_date else doc.as_of_date
                cands2 = _validate(ex.extraction_to_candidates(result2, grids), parsed.pages, parsed.has_text_layer, as_of2, parsed.ocr_pages)
                better = _score(cands2) > _score(cands)
                sp.set(**_check_summary(cands2), kept="escalation" if better else "first attempt")
                if better:
                    cands, kept_run = cands2, run2
                    _set_as_of(doc, result2.as_of_date)
            except LLMError as e:  # the first attempt still stands; its failures go to review
                sp.status = "error"
                sp.set(error=str(e)[:300], kept="first attempt")
                _log_run(s, doc, ex.LLMStep("escalate", routes.escalate, None, None, str(e)))
    # The values are stored against the run that produced them, not the last one tried (a failed escalation, say).
    return cands, kept_run.id


def _csv_candidates(s: Session, doc: Document, df) -> list[Candidate]:
    routes = settings.models
    last_error = None
    for model in dict.fromkeys([routes.classify, routes.escalate]):  # cheap first, then strong
        with trace.current().span("map_csv", model=model, rows=len(df)) as sp:
            mapping, step = ex.map_csv(df, doc.name, model)
            try:
                cands = ex.apply_csv_mapping(mapping, df)
                ex.check_coverage(mapping, df, cands)
            except ex.MappingError as e:  # code rejected the model's column mapping: try the stronger model
                step.error = str(e)
                _log_run(s, doc, step)
                last_error = e
                sp.status = "error"
                sp.set(error=str(e)[:300], next="stronger model")
                continue
            _log_run(s, doc, step)
            cands = _validate(cands, [], True)
            sp.set(**_check_summary(cands))
            return cands
    raise last_error or RuntimeError("CSV mapping failed")


def _set_as_of(doc: Document, as_of: str | None) -> None:
    if as_of:
        doc.as_of_date = parse_period("fund_aum", as_of)


def _log_run(s: Session, doc: Document, step: "ex.LLMStep") -> ExtractionRun:
    st = step.stats
    run = ExtractionRun(
            document=doc,
            trace_id=trace.current().id,
            step=step.step,
            model=step.model,
            prompt_version=step.prompt_version or ex.PROMPT_VERSION,
            latency_ms=st.latency_ms if st else None,
            input_tokens=st.input_tokens if st else None,
            output_tokens=st.output_tokens if st else None,
            cost_usd=st.cost_usd if st else None,
            output=step.output,
            error=step.error,
        )
    s.add(run)
    s.flush()
    return run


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


# Failures that only mean "this document can't vouch for the value": no text layer, a quote that
# doesn't match, a number missing from its quote. A value that is implausible, mis-dated or
# contradicted (in_range, period_valid, no_conflict, ytd_compounding, ...) is never corroborated.
GROUNDING_CHECKS = {"quote_in_source", "number_in_quote", "printed_matches"}


def corroborate(s: Session, fund_ids: set[int]) -> int:
    """Accept a value its own document can't vouch for when another verified document states the same value.

    Same fund and metric, same share class (or the fund-wide figure), same period, same value. Fund terms
    match on any date, since a term restated in a later document is the same term. Returns how many were accepted.
    """
    from .schemas import METRICS

    if not fund_ids:
        return 0
    live = select(Fact).join(Document).where(Fact.fund_id.in_(fund_ids), Document.status != "superseded")
    facts = list(s.scalars(live))
    verified: dict[tuple, list[Fact]] = {}
    for f in facts:
        if f.status == "accepted" and not (f.checks or {}).get("corroborated"):
            verified.setdefault((f.fund_id, f.metric), []).append(f)
    accepted, touched = 0, set()
    for f in facts:
        if f.status != "needs_review" or f.reviewed_by_human:
            continue
        failed = {k for k, v in (f.checks or {}).items() if not v["ok"]}
        if not failed or not failed <= GROUNDING_CHECKS:
            continue
        is_term = METRICS[f.metric].is_term
        for v in verified.get((f.fund_id, f.metric), []):
            if v.document_id == f.document_id:
                continue
            if (v.share_class or "") not in ("", f.share_class or ""):
                continue
            if not is_term and v.period_end != f.period_end:
                continue
            same = (v.text_value == f.text_value) if f.text_value is not None else abs(v.value - f.value) <= max(1e-9, abs(v.value) * 1e-9)
            if not same:
                continue
            f.checks = {**f.checks, "corroborated": {"ok": True, "detail": f"same value in {v.document.name}, page {v.page} (F{v.id})"}}
            f.status = "accepted"
            accepted += 1
            touched.add(f.document_id)
            break
    for doc_id in touched:
        d = s.get(Document, doc_id)
        if d.status == "needs_review" and all(x.status != "needs_review" for x in d.facts):
            d.status = "processed"
    return accepted


def reprocess(doc_id: int) -> None:
    """Re-run extraction for a stored document (e.g. after a prompt change)."""
    with session_scope() as s:
        doc = s.get(Document, doc_id)
        data, name = open(doc.raw_bytes_path, "rb").read(), doc.name
        doc.facts.clear()
        doc.status, doc.error = "processing", None
    _run(doc_id, name, data)
