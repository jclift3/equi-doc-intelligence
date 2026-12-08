"""Run traces: what the harness did for one document or one question, step by step.

A trace is a list of timed events (parse, each model call and retry, checks, escalation, each tool
call). Events are buffered in memory and written in their own transaction when the run ends, so a
run that fails and rolls back its data still leaves the record of why it failed.
"""

from __future__ import annotations

import logging
import time
import uuid
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass, field
from typing import Iterator

log = logging.getLogger(__name__)


@dataclass
class Span:
    name: str
    status: str = "ok"  # ok | error | retry | info
    detail: dict = field(default_factory=dict)
    duration_ms: int | None = None

    def set(self, **detail) -> None:
        self.detail.update(detail)


class Trace:
    def __init__(self, kind: str, label: str, document_id: int | None = None, persist: bool = True) -> None:
        self.id = uuid.uuid4().hex[:12]
        self.kind, self.label, self.document_id, self.persist = kind, label, document_id, persist
        self.events: list[Span] = []
        self.calls: list[dict] = []  # full request and response of every model call, for replay
        self._open: list[str] = []  # names of the steps in progress, innermost last
        self._t0 = time.perf_counter()

    @contextmanager
    def span(self, name: str, **detail) -> Iterator[Span]:
        sp = Span(name, detail=dict(detail))
        self.events.append(sp)
        self._open.append(name)
        t0 = time.perf_counter()
        try:
            yield sp
        except Exception as e:
            sp.status = "error"
            sp.detail.setdefault("error", f"{type(e).__name__}: {e}"[:500])
            raise
        finally:
            self._open.pop()
            sp.duration_ms = int((time.perf_counter() - t0) * 1000)

    def call(self, **row) -> None:
        """Keep one model call (request, response, cost) so it can be inspected and replayed."""
        self.calls.append({"step": self._open[-1] if self._open else None, "seq": len(self.calls), **row})

    def event(self, name: str, status: str = "info", duration_ms: int | None = None, **detail) -> None:
        self.events.append(Span(name, status, dict(detail), duration_ms))

    def save(self) -> None:
        if not self.persist or not self.events:
            return
        self.events[0].detail.setdefault("wall_ms", int((time.perf_counter() - self._t0) * 1000))  # the whole run, start to finish
        from .db import ModelCall, TraceEvent, session_scope

        try:
            with session_scope() as s:
                for i, e in enumerate(self.events):
                    s.add(TraceEvent(trace_id=self.id, kind=self.kind, label=self.label[:512], document_id=self.document_id,
                                     seq=i, name=e.name, status=e.status, duration_ms=e.duration_ms, detail=_jsonable(e.detail)))
                for c in self.calls:
                    s.add(ModelCall(trace_id=self.id, workflow=self.kind, document_id=self.document_id, **_jsonable(c)))
        except Exception:  # observability must never take the pipeline down
            log.exception("could not save trace %s", self.id)


def _jsonable(x):
    import json

    return json.loads(json.dumps(x, default=str))


_current: ContextVar[Trace | None] = ContextVar("docintel_trace", default=None)
_live: dict[int, Trace] = {}  # document id -> the ingest run in progress, so the UI can show the step it is on


def live_step(document_id: int) -> tuple[str | None, int | None]:
    """The innermost step a document's run is on right now, and how long the run has been going (ms)."""
    t = _live.get(document_id)
    if t is None:
        return None, None
    return (t._open[-1] if t._open else None), int((time.perf_counter() - t._t0) * 1000)


def current() -> Trace:
    """The trace of the run in progress, or a throwaway one when nothing is being traced."""
    return _current.get() or Trace("none", "", persist=False)


@contextmanager
def start(kind: str, label: str, document_id: int | None = None) -> Iterator[Trace]:
    t = Trace(kind, label, document_id)
    token = _current.set(t)
    if document_id is not None:
        _live[document_id] = t
    try:
        yield t
    finally:
        _current.reset(token)
        if document_id is not None and _live.get(document_id) is t:
            del _live[document_id]
        t.save()
