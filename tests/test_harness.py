"""Fault injection: the harness around the model retries, falls back, resumes, never half-writes, and keeps a trace."""

import json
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


class DraftsAWrongNumber:
    """Answers with a number no tool returned, then fixes it when the answer check says so."""

    def __init__(self, fix=True):
        self.fix, self.notes = fix, []

    def chat(self, *, model, system, messages, tools, effort="low"):
        stats = CallStats(model, 5, 500, 50)
        if len(messages) == 1:
            return Turn([Block(type="tool_use", id="t1", name="compound_return",
                               input={"fund": "Larkspur", "start_month": "2026-01", "end_month": "2026-03"})], "tool_use"), stats
        last = messages[-1]["content"]
        if isinstance(last, str):  # the answer check's note
            self.notes.append(last)
            if self.fix:
                got = json.loads(messages[2]["content"][0]["content"])
                return Turn([Block(type="text", text=f"Larkspur returned {got['display']} in Q1 2026.")], "end_turn"), stats
        return Turn([Block(type="text", text="Larkspur returned +4.87% in Q1 2026, about 19.48% annualised.")], "end_turn"), stats


def _seed_larkspur():
    from datetime import date

    from docintel.db import Document, Fact, session_scope
    from docintel.normalize import resolve_fund

    with session_scope() as s:
        doc = Document(source="t", source_id="d", name="d.pdf", mime_type="", content_hash="d", status="processed")
        s.add(doc)
        s.flush()
        fund = resolve_fund(s, "Larkspur Relative Value Fund")
        for m, v in ((1, 0.0042), (2, -0.0031), (3, 0.0061)):
            s.add(Fact(document=doc, fund_id=fund.id, metric="monthly_return", period_end=date(2026, m, 28 if m == 2 else 31),
                       value=v, value_as_printed=f"{v * 100:.2f}%", source_quote="q", page=1, status="accepted", checks={}))


def test_a_number_no_tool_returned_is_sent_back_once_and_fixed(db):
    from docintel import query

    _seed_larkspur()
    fake = DraftsAWrongNumber()
    llm.set_client(fake)
    try:
        ans = query.ask("What did Larkspur return in Q1 2026?")
    finally:
        llm.set_client(None)
    assert len(fake.notes) == 1 and "+4.87%" in fake.notes[0] and "19.48%" in fake.notes[0]
    assert ans.corrected and not ans.unverified and ans.numbers_checked == 1
    assert ("verify", "error") in [(n, s) for n, s, _ in ask_events()] and ask_events()[-1][:2] == ("answer", "ok")


def test_a_number_still_unsupported_after_the_retry_is_reported_not_hidden(db):
    from docintel import query

    _seed_larkspur()
    llm.set_client(DraftsAWrongNumber(fix=False))
    try:
        ans = query.ask("What did Larkspur return in Q1 2026?")
    finally:
        llm.set_client(None)
    assert ans.unverified == ["+4.87%", "19.48%"]
    assert ask_events()[-1][:2] == ("answer", "error")


def test_answer_claims_skip_dates_citations_years_and_counts():
    from docintel.query import answer_claims, verify_answer

    text = ("Cobalt returned -7.60% in September 2026 [F25, F17-F26], computed from 22 monthly returns, "
            "2025-01 to 2026-10, as at 31 October 2026. Assets were $1.3bn; the estimate was revised by 85 bp.")
    assert [c["text"] for c in answer_claims(text)] == ["-7.60%", "$1.3bn", "85 bp"]
    outputs = [{"display": "-7.60%"}, {"value": 1_284_500_000.0}, {"revision": -0.0085}]
    assert verify_answer(text, outputs) == (3, [])
    assert verify_answer(text.replace("85 bp", "58 bp"), outputs)[1] == ["58 bp"]


# --- more than one vendor ------------------------------------------------------------------------------------- #


def test_each_job_goes_to_the_provider_its_model_names(monkeypatch):
    """Reader on one vendor, judge on another: a line of configuration, and the adapter is one small class."""
    from pydantic import BaseModel

    from docintel import llm

    class Out(BaseModel):
        ok: bool

    class Fake:
        def __init__(self, name):
            self.name, self.models = name, []

        def parse(self, *, model, system, content, output, effort="medium"):
            self.models.append(model)
            return Out(ok=True), llm.CallStats(model, 1, 1_000_000, 0)

    house, other = Fake("house"), Fake("other")
    monkeypatch.setattr(llm, "_override", None)
    monkeypatch.setattr(llm, "_clients", {})
    monkeypatch.setitem(llm._PROVIDERS, "anthropic", lambda: house)
    llm.register_provider("other", lambda: other, prefixes=("reader-",), prices={"reader-pro": (1.5, 6.0)})
    try:
        _, a = llm.parse(model="claude-sonnet-5-5", system="", content=[], output=Out)
        _, b = llm.parse(model="reader-pro", system="", content=[], output=Out)  # implied by its prefix
        _, c = llm.parse(model="other:judge-small", system="", content=[], output=Out)  # named outright
        assert house.models == ["claude-sonnet-5-5"] and other.models == ["reader-pro", "judge-small"]
        assert b.cost_usd == 1.5 and a.cost_usd > 0 and c.cost_usd == 0  # an unpriced model reports no cost, never a guess
        with pytest.raises(llm.LLMError, match="no provider 'nobody'"):
            llm.parse(model="nobody:x", system="", content=[], output=Out)
    finally:
        llm._PROVIDERS.pop("other", None)
        llm._PREFIXES.pop("reader-", None)
        llm.PRICES.pop("reader-pro", None)
