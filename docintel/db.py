"""Persistence. SQLite by default; any SQLAlchemy URL works (Postgres, BigQuery dialect)."""

from __future__ import annotations

from contextlib import contextmanager
from datetime import date, datetime, timezone
from typing import Iterator

from sqlalchemy import (
    LargeBinary,
    JSON,
    Date,
    DateTime,
    Float,
    ForeignKey,
    Integer,
    String,
    Text,
    UniqueConstraint,
    create_engine,
    event,
)
from sqlalchemy.orm import DeclarativeBase, Mapped, Session, mapped_column, relationship, sessionmaker

from .config import settings


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


class Base(DeclarativeBase):
    pass


class Document(Base):
    """One source file version. (source, source_id, content_hash) makes ingestion idempotent."""

    __tablename__ = "documents"
    __table_args__ = (UniqueConstraint("source", "source_id", "content_hash"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    source: Mapped[str] = mapped_column(String(32))  # gdrive | local | upload
    source_id: Mapped[str] = mapped_column(String(256))  # Drive file id or path
    name: Mapped[str] = mapped_column(String(512))
    mime_type: Mapped[str] = mapped_column(String(128))
    content_hash: Mapped[str] = mapped_column(String(64), index=True)
    source_modified_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    ingested_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    # pending -> processing -> processed | needs_review | failed | skipped | superseded
    status: Mapped[str] = mapped_column(String(32), default="pending", index=True)
    doc_type: Mapped[str | None] = mapped_column(String(64))
    as_of_date: Mapped[date | None] = mapped_column(Date)
    page_count: Mapped[int | None] = mapped_column(Integer)
    has_text_layer: Mapped[bool] = mapped_column(default=True)
    text: Mapped[str | None] = mapped_column(Text)  # page-delimited plain text, for grounding + search
    error: Mapped[str | None] = mapped_column(Text)
    raw_bytes_path: Mapped[str | None] = mapped_column(String(1024))
    attempts: Mapped[int | None] = mapped_column(Integer)  # processing attempts, for bounded automatic retry
    # The taxonomy layer: None (not run) | done | skipped | failed. Kept apart from status, because a reader
    # failure must never cost the document its numbers.
    signals_status: Mapped[str | None] = mapped_column(String(16))

    facts: Mapped[list["Fact"]] = relationship(back_populates="document", cascade="all, delete-orphan")
    signals: Mapped[list["Signal"]] = relationship(back_populates="document", cascade="all, delete-orphan")
    runs: Mapped[list["ExtractionRun"]] = relationship(back_populates="document", cascade="all, delete-orphan")


class ExtractionRun(Base):
    """Every LLM call made for a document: model, prompt version, raw output, cost. The audit trail."""

    __tablename__ = "extraction_runs"

    id: Mapped[int] = mapped_column(primary_key=True)
    document_id: Mapped[int] = mapped_column(ForeignKey("documents.id"), index=True)
    step: Mapped[str] = mapped_column(String(32))  # classify | extract | csv_mapping | escalate
    model: Mapped[str] = mapped_column(String(64))
    prompt_version: Mapped[str] = mapped_column(String(32))
    started_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    latency_ms: Mapped[int | None] = mapped_column(Integer)
    input_tokens: Mapped[int | None] = mapped_column(Integer)
    output_tokens: Mapped[int | None] = mapped_column(Integer)
    cost_usd: Mapped[float | None] = mapped_column(Float)
    output: Mapped[dict | None] = mapped_column(JSON)
    error: Mapped[str | None] = mapped_column(Text)
    trace_id: Mapped[str | None] = mapped_column(String(16), index=True)  # the run this call belonged to

    document: Mapped[Document] = relationship(back_populates="runs")


class TraceEvent(Base):
    """One step of one run (a document's ingestion or a question), kept even when the run fails."""

    __tablename__ = "trace_events"

    id: Mapped[int] = mapped_column(primary_key=True)
    trace_id: Mapped[str] = mapped_column(String(16), index=True)
    kind: Mapped[str] = mapped_column(String(16))  # ingest | ask
    label: Mapped[str] = mapped_column(String(512))  # document name or the question
    document_id: Mapped[int | None] = mapped_column(Integer, index=True)
    seq: Mapped[int] = mapped_column(Integer)
    name: Mapped[str] = mapped_column(String(64))
    status: Mapped[str] = mapped_column(String(16))  # ok | error | retry | info
    at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    duration_ms: Mapped[int | None] = mapped_column(Integer)
    detail: Mapped[dict | None] = mapped_column(JSON)


class ModelCall(Base):
    """One attempt at one model call, with everything needed to run it again: the full request and what came back.

    Large inputs (the PDF itself) are stored once in the blob folder and referenced by hash, so the table stays
    small and the same document is never stored twice. ``python -m docintel.replay`` reads these rows.
    """

    __tablename__ = "model_calls"

    id: Mapped[int] = mapped_column(primary_key=True)
    trace_id: Mapped[str] = mapped_column(String(16), index=True)
    workflow: Mapped[str] = mapped_column(String(16), index=True)  # ingest | ask | readout | replay ...
    step: Mapped[str | None] = mapped_column(String(64))  # the pipeline step that made the call
    document_id: Mapped[int | None] = mapped_column(Integer, index=True)
    seq: Mapped[int] = mapped_column(Integer)
    kind: Mapped[str] = mapped_column(String(8))  # parse | chat
    model: Mapped[str] = mapped_column(String(64))
    attempt: Mapped[int] = mapped_column(Integer, default=1)
    status: Mapped[str] = mapped_column(String(16))  # ok | retry | error
    at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    latency_ms: Mapped[int | None] = mapped_column(Integer)
    input_tokens: Mapped[int | None] = mapped_column(Integer)
    output_tokens: Mapped[int | None] = mapped_column(Integer)
    cost_usd: Mapped[float | None] = mapped_column(Float)
    request: Mapped[dict | None] = mapped_column(JSON)
    response: Mapped[dict | None] = mapped_column(JSON)
    error: Mapped[str | None] = mapped_column(Text)
    replay_of: Mapped[int | None] = mapped_column(Integer)  # the call this one re-ran


class EvalCase(Base):
    """A person's decision on a held item, kept as a test case: this document, this question, this right answer.

    Review work is the most expensive labelling we get, so it is never thrown away: ``python -m evals.cases``
    exports these rows and re-scores any model against them.
    """

    __tablename__ = "eval_cases"

    id: Mapped[int] = mapped_column(primary_key=True)
    kind: Mapped[str] = mapped_column(String(16))  # signal | fact
    document_name: Mapped[str] = mapped_column(String(512))
    content_hash: Mapped[str | None] = mapped_column(String(64))
    key: Mapped[str] = mapped_column(String(128))  # the question, or fund|metric|period
    expected: Mapped[str | None] = mapped_column(String(256))  # None means "this should not be extracted"
    proposed: Mapped[str | None] = mapped_column(String(256))  # what the system had
    decision: Mapped[str] = mapped_column(String(16))  # accepted | corrected | rejected
    reason_held: Mapped[str | None] = mapped_column(Text)
    quote: Mapped[str | None] = mapped_column(Text)
    trace_id: Mapped[str | None] = mapped_column(String(16))
    decided_by: Mapped[str | None] = mapped_column(String(64))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class Manager(Base):
    """The firm that runs one or more funds."""

    __tablename__ = "managers"

    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(256), unique=True)


class Person(Base):
    """A named individual at a manager. What documents say about them is in PersonMention rows, each with its line."""

    __tablename__ = "people"

    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(256))
    name_key: Mapped[str] = mapped_column(String(256), unique=True)

    mentions: Mapped[list["PersonLink"]] = relationship(back_populates="person", cascade="all, delete-orphan")


class PersonLink(Base):
    """One document's statement about one person: their relation to a fund and anything that happened, with the line."""

    __tablename__ = "person_links"

    id: Mapped[int] = mapped_column(primary_key=True)
    person_id: Mapped[int] = mapped_column(ForeignKey("people.id"), index=True)
    document_id: Mapped[int] = mapped_column(ForeignKey("documents.id"), index=True)
    fund_id: Mapped[int | None] = mapped_column(ForeignKey("funds.id"), index=True)
    relation: Mapped[str] = mapped_column(String(32))  # key_person | portfolio_manager | other
    event: Mapped[str] = mapped_column(String(16))  # joined | departed | promoted | none
    role: Mapped[str | None] = mapped_column(String(128))
    quote: Mapped[str | None] = mapped_column(Text)
    page: Mapped[int | None] = mapped_column(Integer)
    period_end: Mapped[date | None] = mapped_column(Date)
    status: Mapped[str] = mapped_column(String(16), index=True)  # accepted | needs_review
    checks: Mapped[dict] = mapped_column(JSON, default=dict)

    person: Mapped[Person] = relationship(back_populates="mentions")
    fund: Mapped["Fund | None"] = relationship()
    document: Mapped["Document"] = relationship()


class ActionLog(Base):
    """Every action a person takes through the ontology: what, on which object, by whom, and the state before and after."""

    __tablename__ = "action_log"

    id: Mapped[int] = mapped_column(primary_key=True)
    action: Mapped[str] = mapped_column(String(48), index=True)
    object_type: Mapped[str] = mapped_column(String(32), index=True)
    object_id: Mapped[int] = mapped_column(Integer, index=True)
    actor: Mapped[str] = mapped_column(String(64))
    params: Mapped[dict | None] = mapped_column(JSON)
    before: Mapped[dict | None] = mapped_column(JSON)
    after: Mapped[dict | None] = mapped_column(JSON)
    at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class Fund(Base):
    __tablename__ = "funds"

    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(256), unique=True)
    manager: Mapped[str | None] = mapped_column(String(256))
    manager_id: Mapped[int | None] = mapped_column(ForeignKey("managers.id"), index=True)
    strategy: Mapped[str | None] = mapped_column(String(128))
    base_currency: Mapped[str | None] = mapped_column(String(8))

    aliases: Mapped[list["FundAlias"]] = relationship(back_populates="fund", cascade="all, delete-orphan")


class FundAlias(Base):
    """Raw names seen in documents, mapped to a canonical fund. Reviewer merges update this."""

    __tablename__ = "fund_aliases"

    id: Mapped[int] = mapped_column(primary_key=True)
    alias_key: Mapped[str] = mapped_column(String(256), unique=True)  # normalized form
    raw_name: Mapped[str] = mapped_column(String(256))
    fund_id: Mapped[int] = mapped_column(ForeignKey("funds.id"), index=True)

    fund: Mapped[Fund] = relationship(back_populates="aliases")


class Fact(Base):
    """One normalized data point with its provenance and validation outcome."""

    __tablename__ = "facts"

    id: Mapped[int] = mapped_column(primary_key=True)
    document_id: Mapped[int] = mapped_column(ForeignKey("documents.id"), index=True)
    fund_id: Mapped[int] = mapped_column(ForeignKey("funds.id"), index=True)
    share_class: Mapped[str | None] = mapped_column(String(64))
    metric: Mapped[str] = mapped_column(String(64), index=True)
    period_end: Mapped[date] = mapped_column(Date, index=True)
    value: Mapped[float] = mapped_column(Float)  # normalized; 0 for categorical terms
    text_value: Mapped[str | None] = mapped_column(String(64))  # categorical terms (strategy, currency...)
    currency: Mapped[str | None] = mapped_column(String(8))
    is_estimate: Mapped[bool] = mapped_column(default=False)
    value_as_printed: Mapped[str] = mapped_column(String(64))
    source_quote: Mapped[str] = mapped_column(Text)
    page: Mapped[int | None] = mapped_column(Integer)
    # accepted | needs_review | rejected | superseded (its document was replaced by a newer version)
    status: Mapped[str] = mapped_column(String(16), index=True)
    checks: Mapped[dict] = mapped_column(JSON, default=dict)  # check name -> {"ok": bool, "detail": str}
    reviewed_by_human: Mapped[bool] = mapped_column(default=False)
    extraction_run_id: Mapped[int | None] = mapped_column(ForeignKey("extraction_runs.id"))

    document: Mapped[Document] = relationship(back_populates="facts")
    fund: Mapped[Fund] = relationship()


class Signal(Base):
    """One checked answer to one taxonomy question about one document (docintel/taxonomy.py).

    Only answers other than "not_mentioned" are stored, plus any "not_mentioned" the checker doubted (held for a
    person as a possible miss)."""

    __tablename__ = "signals"

    id: Mapped[int] = mapped_column(primary_key=True)
    document_id: Mapped[int] = mapped_column(ForeignKey("documents.id"), index=True)
    fund_id: Mapped[int | None] = mapped_column(ForeignKey("funds.id"), index=True)  # set when it applies to one fund only
    key: Mapped[str] = mapped_column(String(64), index=True)
    answer: Mapped[str] = mapped_column(String(64))
    quote: Mapped[str | None] = mapped_column(Text)
    page: Mapped[int | None] = mapped_column(Integer)
    period_end: Mapped[date | None] = mapped_column(Date, index=True)
    status: Mapped[str] = mapped_column(String(16), index=True)  # accepted | needs_review | rejected
    checks: Mapped[dict] = mapped_column(JSON, default=dict)
    reviewed_by_human: Mapped[bool] = mapped_column(default=False)
    # Every passage behind the answer: [{"quote", "page", "source": "reader" | "second_review" | "keyword", "checked"}].
    # "keyword" passages were found by code and are shown as related mentions, not as support.
    evidence: Mapped[list | None] = mapped_column(JSON)
    settled_by: Mapped[str | None] = mapped_column(String(16))  # checks | second_review | person

    document: Mapped[Document] = relationship(back_populates="signals")
    fund: Mapped[Fund | None] = relationship()


class Chunk(Base):
    """One passage of a document's text, the unit search retrieves (docintel/retrieve.py).

    Derived data: rebuilt from Document.text whenever that changes (doc_sig), so it can always be dropped."""

    __tablename__ = "chunks"

    id: Mapped[int] = mapped_column(primary_key=True)
    document_id: Mapped[int] = mapped_column(ForeignKey("documents.id"), index=True)
    doc_sig: Mapped[str] = mapped_column(String(16))  # hash of the text this was cut from
    page: Mapped[int | None] = mapped_column(Integer)
    seq: Mapped[int] = mapped_column(Integer)
    text: Mapped[str] = mapped_column(Text)
    embedding: Mapped[bytes | None] = mapped_column(LargeBinary)  # float32, unit length
    embed_model: Mapped[str | None] = mapped_column(String(128))


class SyncState(Base):
    __tablename__ = "sync_state"

    key: Mapped[str] = mapped_column(String(64), primary_key=True)
    value: Mapped[str | None] = mapped_column(Text)


engine = create_engine(settings.database_url, future=True,
                       # a document is written in one transaction; other writers wait for it instead of failing
                       connect_args={"timeout": 60} if settings.database_url.startswith("sqlite") else {})

if engine.dialect.name == "sqlite":

    @event.listens_for(engine, "connect")
    def _sqlite_pragmas(dbapi_conn, _):  # pragma: no cover - trivial
        cur = dbapi_conn.cursor()
        cur.execute("PRAGMA journal_mode=WAL")  # UI reads while the sync worker writes
        cur.execute("PRAGMA foreign_keys=ON")
        cur.close()


SessionLocal = sessionmaker(engine, expire_on_commit=False)


class Lesson(Base):
    """Guidance the second reviewer proposed after settling an answer the first pass got stuck on.

    A proposed lesson changes nothing. Once a person approves it, it is added to that question's guide for the
    first reader, and the eval is the test of whether it helped."""

    __tablename__ = "lessons"

    id: Mapped[int] = mapped_column(primary_key=True)
    key: Mapped[str] = mapped_column(String(64), index=True)
    text: Mapped[str] = mapped_column(Text)
    document_name: Mapped[str | None] = mapped_column(String(512))
    status: Mapped[str] = mapped_column(String(16), default="proposed", index=True)  # proposed | approved | rejected
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    # Where it came from (second_review, or a person settling a flag) and what it changes once approved: "guide" is
    # given to the first reader of statements, or of numbers when the key is "metric:<name>"; "check" asks for a new
    # check in code, which an engineer writes against the flag's eval case. None means second_review / guide.
    source: Mapped[str | None] = mapped_column(String(16))
    target: Mapped[str | None] = mapped_column(String(16))
    flag_id: Mapped[int | None] = mapped_column(Integer)


class Flag(Base):
    """A person's report that a stored value or statement looks wrong, and how it was settled.

    Raising a flag holds the item (it leaves answers, statistics and alerts) until a person settles it. Settling
    corrects the item through the ontology's actions, records the cause, keeps the decision as an eval case, and,
    when the cause could repeat, proposes a rule that a person must approve before it changes anything."""

    __tablename__ = "flags"

    id: Mapped[int] = mapped_column(primary_key=True)
    object_type: Mapped[str] = mapped_column(String(32), index=True)  # ReportedValue | Statement
    object_id: Mapped[int] = mapped_column(Integer, index=True)
    document_id: Mapped[int | None] = mapped_column(Integer, index=True)
    problem: Mapped[str] = mapped_column(String(32))
    note: Mapped[str | None] = mapped_column(Text)
    suggested: Mapped[str | None] = mapped_column(String(256))  # what the person thinks it should be, as they read it
    prior_status: Mapped[str | None] = mapped_column(String(16))
    status: Mapped[str] = mapped_column(String(16), default="open", index=True)  # open | settled
    outcome: Mapped[str | None] = mapped_column(String(16))  # corrected | removed | correct_as_is
    cause: Mapped[str | None] = mapped_column(String(16))  # reading | checks | source | setup | not_an_error
    before: Mapped[str | None] = mapped_column(String(256))
    after: Mapped[str | None] = mapped_column(String(256))
    lesson_id: Mapped[int | None] = mapped_column(Integer)
    eval_case_id: Mapped[int | None] = mapped_column(Integer)
    raised_by: Mapped[str] = mapped_column(String(64), default="person")
    settled_by: Mapped[str | None] = mapped_column(String(64))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    settled_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


def init_db() -> None:
    Base.metadata.create_all(engine)
    _add_missing_columns()


def _add_missing_columns() -> None:
    """Tiny forward-only migration so an existing database picks up new nullable columns."""
    from sqlalchemy import inspect, text

    insp = inspect(engine)
    for table in Base.metadata.sorted_tables:
        have = {c["name"] for c in insp.get_columns(table.name)}
        for col in table.columns:
            if col.name not in have and col.nullable:
                with engine.begin() as conn:
                    conn.execute(text(f'ALTER TABLE {table.name} ADD COLUMN {col.name} {col.type.compile(engine.dialect)}'))


@contextmanager
def session_scope() -> Iterator[Session]:
    session = SessionLocal()
    try:
        yield session
        session.commit()
    except Exception:
        session.rollback()
        raise
    finally:
        session.close()


def get_state(session: Session, key: str) -> str | None:
    row = session.get(SyncState, key)
    return row.value if row else None


def set_state(session: Session, key: str, value: str | None) -> None:
    row = session.get(SyncState, key)
    if row is None:
        session.add(SyncState(key=key, value=value))
    else:
        row.value = value
