"""Every model call can be inspected, replayed and tied to cost; an outage moves a job; a review decision becomes a test case."""

import pytest
from sqlalchemy import select

from docintel import llm
from docintel.llm import CallStats, TransientLLMError
from tests.test_harness import DOC, FaultyLLM, harness  # noqa: F401  (fixture)


def calls():
    from docintel.db import ModelCall, session_scope

    with session_scope() as s:
        return [{"id": c.id, "trace": c.trace_id, "step": c.step, "model": c.model, "status": c.status, "request": c.request,
                 "response": c.response, "cost": c.cost_usd, "workflow": c.workflow, "replay_of": c.replay_of}
                for c in s.scalars(select(ModelCall).order_by(ModelCall.id))]


def test_every_model_call_is_stored_with_its_full_input_and_the_file_is_kept_once(harness):
    run, _ = harness
    run(FaultyLLM(faults=1, error=TransientLLMError("overloaded")))
    cs = calls()
    assert [c["status"] for c in cs] == ["ok", "retry", "ok"] and [c["step"] for c in cs] == ["classify", "extract", "extract"]
    assert len({c["trace"] for c in cs}) == 1 and all(c["workflow"] == "ingest" for c in cs)
    ex = cs[2]
    assert ex["request"]["output"] == "docintel.schemas:DocumentExtraction" and ex["request"]["system"]
    assert ex["response"]["funds"][0]["values"][0]["value_as_printed"] == "1.56%" and ex["cost"] > 0


def test_a_file_in_a_request_is_stored_once_by_hash_and_put_back_for_replay():
    doc = {"type": "document", "source": {"type": "base64", "media_type": "application/pdf", "data": "QUJD" * 5000}}
    kw = {"model": "m", "system": "s", "content": [doc, {"type": "text", "text": "read this"}], "output": CallStats}
    one, two = llm._record(kw), llm._record(kw)
    sha = one["content"][0]["source"]["blob"]
    assert one == two and "data" not in one["content"][0]["source"] and len(str(one)) < 500
    assert len(list(llm._blob_dir().iterdir())) == 1 and (llm._blob_dir() / sha).exists()
    assert llm.restore(one) == kw  # bytes and the output schema are back exactly as sent


def test_the_audit_record_of_a_call_points_at_its_trace(harness):
    from docintel.db import ExtractionRun, TraceEvent, session_scope

    run, _ = harness
    run(FaultyLLM())
    with session_scope() as s:
        tids = {r.trace_id for r in s.scalars(select(ExtractionRun))}
        assert len(tids) == 1 and s.scalar(select(TraceEvent).where(TraceEvent.trace_id == tids.pop())) is not None


def test_a_stored_call_replays_exactly_and_on_another_model(harness):
    from docintel import replay

    run, _ = harness
    fake = FaultyLLM()
    run(fake)
    ex = next(c for c in calls() if c["step"] == "extract")
    sent = []
    real = fake.parse
    fake.parse = lambda **kw: (sent.append(kw), real(**kw))[1]
    same = replay.replay(ex["id"])
    assert same["same_output"] and same["differences"] == []
    assert sent[0]["output"].__name__ == "DocumentExtraction" and sent[0]["content"] == ex["request"]["content"]
    other = replay.replay(ex["id"], model="claude-haiku-5-5")
    assert other["now"]["model"] == "claude-haiku-5-5" and other["now"]["cost_usd"] < other["before"]["cost_usd"]
    stored = [c for c in calls() if c["replay_of"] == ex["id"]]
    assert len(stored) == 2 and all(c["workflow"] == "replay" for c in stored)  # a replay is itself on the record


def test_replay_reports_what_changed():
    from docintel.replay import diff

    a = {"answers": [{"key": "rates", "answer": "yes"}, {"key": "tone", "answer": "cautious"}]}
    b = {"answers": [{"key": "rates", "answer": "no"}, {"key": "tone", "answer": "cautious"}]}
    assert diff(a, a) == [] and diff(a, b) == ['answers[0].answer: "yes" -> "no"']


def test_an_outage_moves_the_job_to_its_stand_in_and_the_trace_says_so(harness, monkeypatch):
    from docintel.config import settings
    from docintel.db import TraceEvent, session_scope

    run, _ = harness
    primary = settings.models.extract
    monkeypatch.setenv("DOCINTEL_FALLBACKS", f"{primary}=other:stand-in")
    fake = FaultyLLM(faults=99, error=TransientLLMError("503"), only_model=primary)
    run(fake)
    ex = [c for c in calls() if c["step"] == "extract"]
    assert [c["status"] for c in ex] == ["retry", "retry", "error", "ok"] and ex[-1]["model"] == "other:stand-in"
    with session_scope() as s:
        ev = s.scalar(select(TraceEvent).where(TraceEvent.name == "llm.failover"))
        assert ev.detail["model"] == primary and ev.detail["to"] == "other:stand-in"


def test_a_refusal_is_not_an_outage_and_does_not_fail_over(monkeypatch):
    from pydantic import BaseModel

    class Out(BaseModel):
        ok: bool

    class Declines:
        def parse(self, **kw):
            raise llm.ModelOutputError("declined")

    monkeypatch.setenv("DOCINTEL_FALLBACKS", "m=n")
    llm.set_client(Declines())
    try:
        with pytest.raises(llm.ModelOutputError):
            llm.parse(model="m", system="", content=[], output=Out)
    finally:
        llm.set_client(None)


def test_cost_is_reported_per_workflow_and_per_step(harness):
    from docintel import observe

    run, _ = harness
    run(FaultyLLM())
    w = observe.workflows()
    assert w[0]["workflow"] == "ingest" and w[0]["runs"] == 1 and w[0]["cost_per_run"] == pytest.approx(w[0]["cost_usd"]) and w[0]["cost_usd"] > 0
    st = {d["step"]: d for d in observe.steps()}
    assert set(st) == {"classify", "extract"} and st["extract"]["cost_usd"] > st["classify"]["cost_usd"]
    assert sum(d["cost_usd"] for d in st.values()) == pytest.approx(w[0]["cost_usd"], abs=1e-4)


def test_the_judge_is_scored_against_hand_labels_and_a_weak_run_fails_the_gate():
    import json
    from pathlib import Path

    from evals.signals_eval import calibrate, gate

    truth = {"a.pdf": {"truth": {"risk_reduced": ["yes"]}, "skip": ["terms_change"]}}
    fine = {"a.pdf": {"risk_reduced": {"yes"}}}
    judged = [("a.pdf", "risk_reduced", "yes", True), ("a.pdf", "outlook_tone", "cautious", True),
              ("a.pdf", "terms_change", "changed", False)]  # the last one is not scored
    c = calibrate(judged, truth, fine, {"judge": {"saw": 8, "supported": 1}})
    assert (c["right_supported"], c["wrong_supported"], c["wrong_rejected"], c["judged"]) == (1, 2, 7, 10)
    assert c["agreement"] == 0.8 and c["wrong_answers_stopped"] == pytest.approx(7 / 9, abs=1e-3)

    floors = json.loads((Path(__file__).parent.parent / "evals" / "gate.json").read_text())
    good = {"totals": {"found": 82, "labelled": 82, "accepted": 84, "accepted_correct": 83},
            "planted": {"share": 0.95, "second_review": {"released_wrong": 0}}}
    assert gate(good, floors) == []
    bad = {"totals": {"found": 70, "labelled": 82, "accepted": 84, "accepted_correct": 80},
           "planted": {"share": 0.80, "second_review": {"released_wrong": 1}}}
    assert len(gate(bad, floors)) == 4
