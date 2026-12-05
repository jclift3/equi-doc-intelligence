"""Fault injection: the harness around the model retries, falls back, resumes, never half-writes, and keeps a trace."""

import pytest
from sqlalchemy import select

from docintel import llm
from docintel.llm import CallStats, ModelOutputError, TransientLLMError
from docintel.schemas import DocumentClassification, DocumentExtraction, ExtractedFund, ExtractedValue

DOC = "Meridian_Letter_September_2026.pdf"


def good_extraction() -> DocumentExtraction:
    values = [
        ExtractedValue(metric="monthly_return", period="2026-09", value_as_printed="1.56%", value=1.56, unit="percent",
                       source_quote="Fund returned 1.56% net of fees in September", page=1),
        ExtractedValue(metric="ytd_return", period="2026-09-30", value_as_printed="+15.95%", value=15.95, unit="percent",
                       source_quote="bringing year-to-date performance to +15.95%", page=1),
    ]
    return DocumentExtraction(doc_type="investor_letter", as_of_date="2026-09-30",
                              funds=[ExtractedFund(fund_name="Meridian Equity Long/Short Fund", values=values)])


class FaultyLLM:
    """Answers correctly, except that the first ``faults`` extraction calls raise ``error`` (optionally only for one model)."""

    def __init__(self, faults=0, error=None, only_model=None):
        self.faults, self.error, self.only_model, self.calls = faults, error, only_model, []

    def parse(self, *, model, system, content, output, effort="medium"):
        self.calls.append((model, output.__name__))
        if output is DocumentClassification:
            return DocumentClassification(doc_type="investor_letter", is_financial=True, reason="letter"), CallStats(model, 5, 100, 20)
        if self.faults > 0 and self.only_model in (None, model):
            self.faults -= 1
            raise self.error
        return good_extraction(), CallStats(model, 5, 1000, 200)


@pytest.fixture()
def harness(db, corpus, monkeypatch):
    sleeps = []
    monkeypatch.setattr(llm, "_sleep", sleeps.append)

    def run(fake):
        from docintel.pipeline import ingest_bytes

        llm.set_client(fake)
        return ingest_bytes(source="local", source_id=DOC, name=DOC, data=(corpus / DOC).read_bytes(), mime_type="application/pdf")

    yield run, sleeps
    llm.set_client(None)


def state(doc_id):
    from docintel.db import Document, Fact, TraceEvent, session_scope

    with session_scope() as s:
        doc = s.get(Document, doc_id)
        facts = s.scalars(select(Fact).where(Fact.document_id == doc_id)).all()
        events = s.scalars(select(TraceEvent).where(TraceEvent.document_id == doc_id).order_by(TraceEvent.id)).all()
        return doc.status, doc.error, doc.attempts, len(facts), [(e.name, e.status) for e in events], events


def test_a_transient_api_error_is_retried_with_backoff_and_every_attempt_is_traced(harness):
    run, sleeps = harness
    fake = FaultyLLM(faults=2, error=TransientLLMError("529 overloaded"))
    status, error, attempts, n_facts, names, events = state(run(fake))
    assert (status, error, attempts, n_facts) == ("processed", None, 1, 2)
    assert names.count(("llm.parse", "retry")) == 2
    assert len(sleeps) == 2 and sleeps[1] > sleeps[0]  # exponential backoff
    retry = next(e for e in events if e.status == "retry")
    assert "overloaded" in retry.detail["error"] and retry.detail["attempt"] == 1
    assert ("done", "ok") in names


def test_an_outage_fails_the_document_cleanly_and_recover_finishes_it_when_the_api_is_back(harness):
    from docintel.pipeline import recover

    run, _ = harness
    fake = FaultyLLM(faults=3, error=TransientLLMError("connection reset"))
    doc_id = run(fake)
    status, error, attempts, n_facts, names, _ = state(doc_id)
    assert status == "failed" and error.startswith("TransientLLMError") and n_facts == 0
    assert ("failed", "error") in names  # the trace survives the rollback

    assert recover() == [DOC]  # the API answers now
    status, error, attempts, n_facts, _, _ = state(doc_id)
    assert (status, error, attempts, n_facts) == ("processed", None, 2, 2)
    assert recover() == []


def test_retries_are_bounded_so_a_long_outage_cannot_loop_forever(harness):
    from docintel.pipeline import MAX_DOCUMENT_ATTEMPTS, recover

    run, _ = harness
    fake = FaultyLLM(faults=10**6, error=TransientLLMError("timeout"))
    doc_id = run(fake)
    for _ in range(5):
        recover()
    status, _, attempts, n_facts, _, _ = state(doc_id)
    assert (status, attempts, n_facts) == ("failed", MAX_DOCUMENT_ATTEMPTS, 0)
    assert sum(c[1] == "DocumentExtraction" for c in fake.calls) == MAX_DOCUMENT_ATTEMPTS * llm.MAX_ATTEMPTS


def test_a_permanent_error_fails_at_once_and_is_never_retried(harness):
    from docintel.pipeline import recover

    run, sleeps = harness
    fake = FaultyLLM(faults=10, error=ValueError("400 invalid request"))
    doc_id = run(fake)
    status, error, attempts, n_facts, names, _ = state(doc_id)
    assert status == "failed" and n_facts == 0 and sleeps == []
    assert names.count(("llm.parse", "error")) == 1 and ("llm.parse", "retry") not in names
    assert recover() == []


def test_unusable_model_output_falls_back_to_the_stronger_model(harness):
    run, sleeps = harness
    fake = FaultyLLM(faults=1, error=ModelOutputError("claude-sonnet-5-5 hit max_tokens before finishing the extraction"),
                     only_model="claude-sonnet-5-5")
    status, _, _, n_facts, names, events = state(run(fake))
    assert (status, n_facts, sleeps) == ("processed", 2, [])  # not retried: the same model would repeat itself
    assert [c[0] for c in fake.calls] == ["claude-haiku-5-5", "claude-sonnet-5-5", "claude-opus-5-5"]
    fb = next(e for e in events if e.name == "fallback")
    assert "max_tokens" in fb.detail["because"] and fb.status == "ok"


def test_a_crash_after_extraction_writes_nothing_and_leaves_a_trace(harness, monkeypatch):
    from docintel import pipeline

    run, _ = harness
    monkeypatch.setattr(pipeline, "corroborate", lambda *a: (_ for _ in ()).throw(RuntimeError("disk full")))
    status, error, _, n_facts, names, _ = state(run(FaultyLLM()))
    assert status == "failed" and "disk full" in error
    assert n_facts == 0  # the values were flushed and then rolled back: all or nothing
    assert ("store", "ok") in names and ("corroborate", "error") in names and ("failed", "error") in names


def test_a_document_interrupted_mid_run_is_picked_up_on_the_next_sync(harness, corpus):
    from docintel.db import Document, session_scope
    from docintel.pipeline import recover

    run, _ = harness
    doc_id = run(FaultyLLM())
    with session_scope() as s:  # as a killed process would leave it: marked processing, nothing stored
        d = s.get(Document, doc_id)
        d.facts.clear()
        d.status = "processing"
    assert recover() == []  # too recent: it may still be running in another worker
    assert recover(stale_after_seconds=0) == [DOC]
    status, _, attempts, n_facts, _, _ = state(doc_id)
    assert (status, attempts, n_facts) == ("processed", 2, 2)


# --------------------------------------------------------------------------- #
# The Ask agent
# --------------------------------------------------------------------------- #


class Block:
    def __init__(self, **kw):
        self.__dict__.update(kw)


class Turn:
    def __init__(self, content, stop_reason):
        self.content, self.stop_reason = content, stop_reason


class ScriptedChat:
    """Calls one tool on the first turn, then answers with whatever the tool returned."""

    def __init__(self, tool, always_call=False):
        self.tool, self.always_call, self.seen = tool, always_call, []

    def chat(self, *, model, system, messages, tools, effort="low"):
        stats = CallStats(model, 5, 500, 50)
        if len(messages) == 1 or self.always_call:
            return Turn([Block(type="tool_use", id=f"t{len(messages)}", name=self.tool, input={})], "tool_use"), stats
        self.seen = messages[-1]["content"]
        return Turn([Block(type="text", text="I could not look that up: the tool failed.")], "end_turn"), stats


def ask_events():
    from docintel.db import TraceEvent, session_scope

    with session_scope() as s:
        return [(e.name, e.status, e.detail) for e in s.scalars(select(TraceEvent).where(TraceEvent.kind == "ask").order_by(TraceEvent.id))]


def test_a_tool_that_breaks_is_reported_to_the_model_not_the_user(db, monkeypatch):
    from docintel import query

    monkeypatch.setitem(query.TOOLS, "list_funds", lambda **kw: 1 / 0)
    fake = ScriptedChat("list_funds")
    llm.set_client(fake)
    try:
        ans = query.ask("Which funds do we have?")
    finally:
        llm.set_client(None)
    assert "could not" in ans.text
    assert fake.seen[0]["is_error"] and "ZeroDivisionError" in fake.seen[0]["content"]
    ev = ask_events()
    assert ("tool.list_funds", "error") in [(n, s) for n, s, _ in ev]
    assert ev[-1][:2] == ("answer", "ok")


def test_an_agent_that_never_stops_calling_tools_is_cut_off_at_the_step_limit(db):
    from docintel import query

    fake = ScriptedChat("list_funds", always_call=True)
    llm.set_client(fake)
    try:
        ans = query.ask("loop forever", max_steps=3)
    finally:
        llm.set_client(None)
    assert "step limit" in ans.text
    names = [(n, s) for n, s, _ in ask_events()]
    assert names.count(("llm.chat", "ok")) == 3 and ("step_limit", "error") in names


def test_a_runs_duration_is_wall_clock_time_not_the_sum_of_some_steps(db, monkeypatch):
    import time

    from docintel import observe, query

    class Slow(ScriptedChat):
        def chat(self, **kw):
            time.sleep(0.06)
            return super().chat(**kw)

    llm.set_client(Slow("list_funds"))
    try:
        query.ask("Which funds do we have?")
    finally:
        llm.set_client(None)
    run = observe.runs(10, "ask")[0]
    assert run["duration_ms"] >= 120 and run["llm_calls"] == 2
