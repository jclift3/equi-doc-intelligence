"""What the system is doing with each new file right now.

Every file that arrives, whether it was dropped into the watched Drive folder (or a folder inside it) or uploaded
in the app, goes through the same steps and is reported here: detected, queued, reading (with the step the run is
on), then done, held for review, skipped, a duplicate, or failed. The feed lives in memory: it is a live view, and
the documents table and the run traces stay the record.
"""

from __future__ import annotations

import hashlib
import threading
import time
from collections import OrderedDict
from datetime import datetime, timezone

from sqlalchemy import func, select

from . import trace
from .db import Document, Fact, Signal, session_scope

MAX_ITEMS = 300
_lock = threading.Lock()
_items: "OrderedDict[str, dict]" = OrderedDict()
_seq = 0

# Plain words for the steps a run goes through (span names in pipeline.py and signals.py).
STEP_LABELS = {
    "parse": "Reading the file",
    "classify": "Working out what kind of document it is",
    "extract": "Pulling out the numbers, each with its quote",
    "fallback": "Trying again on a stronger model",
    "validate": "Checking every value against the page",
    "escalate": "Second pass on a stronger model",
    "store": "Saving what passed",
    "corroborate": "Cross-checking against other documents",
    "signals.read": "Answering the set of questions",
    "signals.judge": "A second agent checks each answer",
    "signals.second_review": "A stronger reviewer settles what was held",
}

ACTIVE = ("detected", "queued", "downloading", "reading")
SOURCES = {"gdrive": "Drive", "upload": "Upload", "local": "Folder", "letters": "Demo", "public": "Public"}


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def key(source: str, source_id: str) -> str:
    return f"{source}:{source_id}"


def note(k: str, **fields) -> dict:
    """Create or update one file's entry. A file that comes back (a new version) starts a fresh entry."""
    global _seq
    with _lock:
        item = _items.get(k)
        restart = item is not None and fields.get("stage") in ("detected", "queued") and item["stage"] not in ACTIVE
        if item is None or restart:
            _seq += 1
            item = {"key": k, "seq": _seq, "detected_at": _now(), "stage": "detected", "document_id": None,
                    "step": None, "summary": None, "error": None, "finished_at": None, "path": None}
            _items.pop(k, None)
        item.update(fields, updated_at=_now())
        if fields.get("stage") == "reading" and not item.get("started_at"):
            item["started_at"] = _now()
            item["_t0"] = time.perf_counter()
        if fields.get("stage") not in (None, *ACTIVE) and item.get("finished_at") is None:
            item["finished_at"] = _now()
            if "_t0" in item:
                item["seconds"] = round(time.perf_counter() - item["_t0"], 1)
        _items[k] = item
        _items.move_to_end(k)
        while len(_items) > MAX_ITEMS:
            _items.popitem(last=False)
        return item


def feed(limit: int = 60) -> list[dict]:
    """The file being read first, then the ones waiting (in arrival order), then finished ones, newest first.
    A file being read carries the step its run is on right now."""
    order = {"reading": 0, "downloading": 1, "detected": 2, "queued": 2}
    with _lock:
        rows = [dict(v) for v in _items.values()]
    active = sorted((r for r in rows if r["stage"] in order), key=lambda r: (order[r["stage"]], r["seq"]))
    done = sorted((r for r in rows if r["stage"] not in order), key=lambda r: (r.get("finished_at") or "", r["seq"]), reverse=True)
    rows = (active + done)[:limit]
    for r in rows:
        r.pop("_t0", None)
        if r["stage"] == "reading" and r.get("document_id"):
            step, ms = trace.live_step(r["document_id"])
            r["step"] = STEP_LABELS.get(step or "", step)
            r["elapsed_ms"] = ms
    return rows


def counts() -> dict:
    with _lock:
        stages = [v["stage"] for v in _items.values()]
    return {s: stages.count(s) for s in set(stages)}


def clear() -> None:
    with _lock:
        _items.clear()


def summarize(doc_id: int) -> dict:
    """What came out of one document: its status, how many values passed and were held, answers found, funds."""
    with session_scope() as s:
        d = s.get(Document, doc_id)
        if d is None:
            return {}
        facts = s.execute(select(Fact.status, func.count()).where(Fact.document_id == doc_id).group_by(Fact.status)).all()
        sig = s.execute(select(Signal.status, func.count()).where(Signal.document_id == doc_id).group_by(Signal.status)).all()
        by = dict(facts)
        sigs = dict(sig)
        funds = sorted({f.fund.name for f in d.facts if f.fund is not None})
        return {"status": d.status, "doc_type": d.doc_type, "pages": d.page_count, "error": d.error,
                "values_accepted": by.get("accepted", 0) + by.get("corroborated", 0),
                "values_held": by.get("needs_review", 0), "answers_accepted": sigs.get("accepted", 0),
                "answers_held": sigs.get("needs_review", 0), "funds": funds[:6]}


def find_duplicate(data: bytes, source: str, source_id: str) -> tuple[int, str] | None:
    """The same bytes already read from another place (an upload that was also dropped in Drive, say)."""
    h = hashlib.sha256(data).hexdigest()
    with session_scope() as s:
        d = s.scalar(select(Document).where(Document.content_hash == h, Document.status != "superseded",
                                            ~((Document.source == source) & (Document.source_id == source_id))))
        return (d.id, d.name) if d is not None else None


def ingest(*, source: str, source_id: str, name: str, data: bytes, mime_type: str = "", modified_at=None,
           path: str | None = None, dedupe: bool = True) -> int | None:
    """Ingest one file and report every step to the feed. Returns the document id (None if nothing new)."""
    from .pipeline import ingest_bytes

    k = key(source, source_id)
    note(k, name=name, source=SOURCES.get(source, source), path=path, stage="queued")
    dup = find_duplicate(data, source, source_id) if dedupe else None
    if dup is not None:
        note(k, stage="duplicate", document_id=dup[0], summary={"same_as": dup[1]})
        return None
    holder: dict = {}

    def started(doc_id: int) -> None:
        holder["id"] = doc_id
        note(k, stage="reading", document_id=doc_id)

    try:
        doc_id = ingest_bytes(source=source, source_id=source_id, name=name, data=data, mime_type=mime_type,
                              modified_at=modified_at, on_start=started)
    except Exception as e:
        note(k, stage="failed", error=f"{type(e).__name__}: {e}"[:300])
        raise
    if doc_id is None:
        note(k, stage="unchanged")
        return None
    summ = summarize(doc_id)
    stage = {"processed": "done", "needs_review": "review", "skipped": "skipped", "failed": "failed"}.get(summ.get("status"), "done")
    note(k, stage=stage, summary=summ, error=summ.get("error") if stage in ("failed", "skipped") else None)
    return doc_id
