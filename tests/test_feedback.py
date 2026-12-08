"""Feedback: a person flags an item, the cause is traced in code, settling corrects it through logged actions, keeps an
eval case, and a systematic cause proposes a rule that changes nothing until a person approves it."""

from fastapi.testclient import TestClient
from sqlalchemy import select

from tests.test_statements import seeded  # noqa: F401  (fixture)


def _client():
    from api.server import app

    return TestClient(app)


def _accepted(model):
    from docintel.db import session_scope

    with session_scope() as s:
        return s.scalar(select(model).where(model.status == "accepted").order_by(model.id)).id


def test_a_flagged_value_is_held_traced_corrected_through_logged_actions_and_kept_as_an_eval_case(seeded):
    from docintel import feedback
    from docintel.db import ActionLog, EvalCase, Fact, Lesson, session_scope

    c = _client()
    fid = _accepted(Fact)
    with session_scope() as s:
        s.get(Fact, fid).source_quote = "Net return November 1.00% | Gross 1.25%"
    r = c.post("/api/flags", json={"object_type": "ReportedValue", "object_id": fid, "problem": "wrong_value",
                                   "note": "the factsheet says 1.25%", "suggested": "1.25%"})
    assert r.status_code == 200, r.text
    flag = r.json()
    assert flag["status"] == "open" and flag["before"] == "+1.00%"
    t = flag["trace"]
    assert t["guess"]["cause"] == "reading" and "quoted line" in t["guess"]["why"]  # 1.25 is printed in the same line
    assert t["same_pattern"]["count"] == 3 and t["rule_key"] == "metric:monthly_return"
    assert any(ch["check"] == feedback.FLAG_CHECK and not ch["ok"] for ch in t["item"]["checks"])
    assert c.get(f"/api/facts/{fid}").json()["open_flag"] == flag["id"]
    with session_scope() as s:
        assert s.get(Fact, fid).status == "needs_review"  # out of answers, statistics and alerts until settled
    assert c.post("/api/flags", json={"object_type": "ReportedValue", "object_id": fid, "problem": "wrong_value"}).status_code == 422

    # A rule needs a cause that can be learned from.
    bad = c.post(f"/api/flags/{flag['id']}/settle", json={"outcome": "corrected", "corrected": "1.25", "cause": "source", "rule": "x"})
    assert bad.status_code == 422
    done = c.post(f"/api/flags/{flag['id']}/settle", json={
        "outcome": "corrected", "corrected": "1.25", "cause": "reading",
        "rule": "Where a line shows net and gross, the monthly return is the net figure."}).json()
    assert done["status"] == "settled" and done["after"] == "+1.25%" and done["rule"]["status"] == "proposed"
    assert c.post(f"/api/flags/{flag['id']}/settle", json={"outcome": "removed", "cause": "reading"}).status_code == 422  # settled once

    with session_scope() as s:
        f = s.get(Fact, fid)
        assert f.status == "accepted" and abs(f.value - 0.0125) < 1e-12 and f.checks[feedback.FLAG_CHECK]["ok"]
        assert [a.action for a in s.scalars(select(ActionLog).order_by(ActionLog.id))] == ["flag_value", "accept_value", "settle_flag"]
        case = s.get(EvalCase, done["eval_case_id"])
        assert case.decision == "corrected" and float(case.expected) == 0.0125 and float(case.proposed) == 0.01
        assert "flagged by a person" in case.reason_held and case.decided_by == "person (flag)"
        rule = s.get(Lesson, done["rule"]["id"])
        assert rule.source == "person_flag" and rule.target == "guide" and rule.flag_id == flag["id"]
        assert feedback.extraction_notes(s) == []  # proposed changes nothing


def test_an_approved_number_rule_reaches_the_number_reader_only_and_a_check_request_reaches_no_reader(seeded):
    from docintel import extract, feedback
    from docintel.db import Fact, Lesson, session_scope
    from docintel.signals import approved_lessons

    c = _client()
    fid = _accepted(Fact)
    flag = c.post("/api/flags", json={"object_type": "ReportedValue", "object_id": fid, "problem": "wrong_value", "suggested": "100"}).json()
    assert flag["trace"]["guess"]["cause"] == "reading" and "factor of 100" in flag["trace"]["guess"]["why"]
    done = c.post(f"/api/flags/{flag['id']}/settle", json={"outcome": "corrected", "corrected": "1.10", "cause": "reading",
                                                         "rule": "A grid cell of 1.00 under a % header is 1.00%, not 100%."}).json()
    assert c.post(f"/api/lessons/{done['rule']['id']}", json={"action": "accept"}).status_code == 200
    with session_scope() as s:
        s.add(Lesson(key="metric:monthly_return", text="Stop values over 50% a month.", status="approved", source="person_flag", target="check"))
        notes = feedback.extraction_notes(s)
        assert notes == ["monthly_return: A grid cell of 1.00 under a % header is 1.00%, not 100%."]
        assert "monthly_return" not in str(approved_lessons(s))  # the statement reader never sees number notes
    assert notes[0] in extract.extract_system(notes) and extract.extract_system([]) == extract.EXTRACT_SYSTEM


def test_a_flagged_statement_can_be_corrected_removed_or_kept_and_its_rule_feeds_the_question_guide(seeded):
    from docintel.db import EvalCase, Signal, session_scope
    from docintel.signals import approved_lessons
    from docintel.taxonomy import BY_KEY

    c = _client()
    with session_scope() as s:
        acc = list(s.scalars(select(Signal).where(Signal.status == "accepted").order_by(Signal.id)))
        tone = next(g for g in acc if g.key == "outlook_tone")
        ids = [tone.id] + [g.id for g in acc if g.id != tone.id][:2]
        key, answer = tone.key, tone.answer
    other = next(a for a in BY_KEY[key].allowed if a not in (answer, "not_mentioned"))  # cautious -> constructive

    f1 = c.post("/api/flags", json={"object_type": "Statement", "object_id": ids[0], "problem": "wrong_answer", "suggested": other}).json()
    assert f1["trace"]["guess"]["cause"] == "reading" and f1["trace"]["item"]["passages"]
    assert c.post(f"/api/flags/{f1['id']}/settle", json={"outcome": "corrected", "corrected": "maybe", "cause": "reading"}).status_code == 422
    done = c.post(f"/api/flags/{f1['id']}/settle", json={"outcome": "corrected", "corrected": other, "cause": "reading",
                                                       "rule": "Read the whole paragraph before answering."}).json()
    assert done["after"] == other
    c.post(f"/api/lessons/{done['rule']['id']}", json={"action": "accept"})

    f2 = c.post("/api/flags", json={"object_type": "Statement", "object_id": ids[1], "problem": "not_supported"}).json()
    assert f2["trace"]["guess"]["cause"] == "checks"
    c.post(f"/api/flags/{f2['id']}/settle", json={"outcome": "removed", "cause": "checks"})
    f3 = c.post("/api/flags", json={"object_type": "Statement", "object_id": ids[2], "problem": "other"}).json()
    kept = c.post(f"/api/flags/{f3['id']}/settle", json={"outcome": "correct_as_is"}).json()
    assert kept["cause"] == "not_an_error"

    with session_scope() as s:
        assert [s.get(Signal, i).status for i in ids] == ["accepted", "rejected", "accepted"]
        assert approved_lessons(s)[key] == ["Read the whole paragraph before answering."]
        assert [e.decision for e in s.scalars(select(EvalCase).order_by(EvalCase.id))] == ["corrected", "rejected", "accepted"]
    listing = c.get("/api/flags").json()
    assert listing["summary"] == {"open": 0, "settled": 3, "rules_proposed": 1,
                                  "by_cause": {"reading": 1, "checks": 1, "source": 0, "setup": 0, "not_an_error": 1}}
    sch = c.get("/api/ontology").json()
    assert "Flag" in {o["name"] for o in sch["objects"]} and {"flag_value", "flag_statement", "settle_flag"} <= {a["name"] for a in sch["actions"]}


def test_a_correction_is_typed_as_shown_so_a_percent_is_never_stored_a_hundred_times_too_big():
    from docintel.feedback import read_correction

    assert read_correction("monthly_return", "-1.23%") == -0.0123
    assert read_correction("monthly_return", "(0.5)") == -0.005
    assert read_correction("fund_aum", "412,500,000") == 412_500_000
    assert read_correction("monthly_return", "n/a") is None
