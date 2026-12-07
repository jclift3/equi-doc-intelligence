"""What is built on the checked taxonomy answers: the Ask tool, the alerts and the API. No model is involved."""

import os
from datetime import date

from docintel.taxonomy import SIGNALS

import pytest

os.environ["DOCINTEL_NO_SYNC"] = "1"

NOV, OCT = date(2026, 11, 30), date(2026, 10, 31)
SEED = [  # document, fund, period, [(question, answer, quote, status)]
    ("Northbrook_Oct.pdf", "Northbrook Global Macro Fund", OCT, [
        ("risk_reduced", "yes", "We trimmed risk into month end.", "accepted")]),
    ("Northbrook_Nov.pdf", "Northbrook Global Macro Fund", NOV, [
        ("risk_reduced", "yes", "We cut gross exposure from 310% to 240% ahead of the election.", "accepted"),
        ("elections_politics", "yes", "ahead of the election", "accepted"),
        ("outlook_tone", "cautious", "We expect a difficult few months.", "accepted")]),
    ("Halcyon_Nov.pdf", "Halcyon Credit Opportunities Fund", NOV, [
        ("team_change", "yes", "Our co-portfolio manager will leave the firm in January.", "accepted"),
        ("liquidity_restriction", "yes", "the gate has been applied", "needs_review")]),
    ("Cobalt_Nov.html", "Cobalt Trend Fund", NOV, [
        ("team_change", "no", "There are no changes to the investment team.", "accepted")]),
]


@pytest.fixture()
def seeded(db):
    from docintel.db import Document, Fact, Signal, session_scope
    from docintel.normalize import resolve_fund

    with session_scope() as s:
        for name, fund, period, answers in SEED:
            doc = Document(source="truth", source_id=name, name=name, mime_type="", content_hash=name, status="processed",
                           signals_status="done")
            s.add(doc)
            s.flush()
            f = resolve_fund(s, fund)
            s.add(Fact(document=doc, fund_id=f.id, metric="monthly_return", period_end=period, value=0.01,
                       value_as_printed="1.00%", share_class="", source_quote="truth", page=1, status="accepted", checks={}))
            for key, answer, quote, status in answers:
                s.add(Signal(document=doc, fund_id=f.id, key=key, answer=answer, quote=quote, page=1, period_end=period,
                             status=status, checks={}))


def test_which_managers_cut_risk_is_a_query_with_the_count_done_in_code(seeded):
    from docintel.query import TOOLS

    out = TOOLS["manager_statements"](topics=["risk_reduced", "team_change"]).data
    assert out["funds_by_answer"]["risk_reduced=yes"] == {"count": 1, "funds": ["Northbrook Global Macro Fund"]}
    assert out["funds_by_answer"]["team_change=yes"]["funds"] == ["Halcyon Credit Opportunities Fund"]
    assert out["funds_by_answer"]["team_change=no"]["funds"] == ["Cobalt Trend Fund"]
    cut = [s for s in out["statements"] if s["topic"] == "risk_reduced"]
    assert len(cut) == 1 and cut[0]["period_end"] == "2026-11-30" and cut[0]["cite"].startswith("[S")  # latest letter only
    assert "310%" in cut[0]["quote"] and cut[0]["document"] == "Northbrook_Nov.pdf"


def test_history_fund_and_answer_filters_and_held_answers_stay_out(seeded):
    from docintel.query import TOOLS

    tool = TOOLS["manager_statements"]
    assert len(tool(topics=["risk_reduced"], latest_only=False).data["statements"]) == 2
    assert len(tool(topics=["risk_reduced"], latest_only=False, since="2026-11").data["statements"]) == 1
    only = tool(funds=["Halcyon"]).data["statements"]
    assert [s["topic"] for s in only] == ["team_change"]  # the unchecked gate answer is not offered as a fact
    held = tool(funds=["Halcyon"], include_unreviewed=True).data["statements"]
    assert any(s.get("held_for_review") and s["topic"] == "liquidity_restriction" for s in held)
    assert [s["answer"] for s in tool(answers=["cautious"]).data["statements"]] == ["cautious"]
    assert "error" in tool(topics=["dogs"]).data
    assert tool(funds=["Nonexistent Partners"]).data["unmatched_funds"] == ["Nonexistent Partners"]


def test_the_answer_check_accepts_a_number_the_manager_wrote_and_rejects_one_they_did_not(seeded):
    from docintel.query import TOOLS, verify_answer

    out = TOOLS["manager_statements"](topics=["risk_reduced"]).data
    cite = out["statements"][0]["cite"]
    ok, bad = verify_answer(f"Northbrook cut gross exposure from 310% to 240% {cite}.", [out])
    assert ok == 2 and not bad
    assert verify_answer(f"Northbrook cut gross exposure to 200% {cite}.", [out])[1] == ["200%"]


def test_statements_that_matter_become_alerts_and_the_number_rules_are_untouched(seeded):
    from docintel import monitor

    said = monitor.statement_alerts()
    got = {(a.fund.split()[0], a.detail["signal"]): a for a in said}
    assert set(got) == {("Northbrook", "risk_reduced"), ("Northbrook", "outlook_tone"), ("Halcyon", "team_change")}
    team = got[("Halcyon", "team_change")]
    assert team.severity == "high" and "leave the firm" in team.detail["quote"] and team.to_dict()["cite"].startswith("[S")
    assert got[("Northbrook", "risk_reduced")].period == "2026-11-30"  # the October letter does not alert again
    assert all(a.rule != "manager_statement" for a in monitor.run_rules())
    assert monitor.all_alerts()[0].severity == "high"


def test_the_api_serves_the_grid_the_themes_and_a_person_can_decide_a_held_answer(seeded):
    from fastapi.testclient import TestClient

    from api.server import app

    c = TestClient(app)
    d = c.get("/api/signals").json()
    assert len(d["questions"]) == len(SIGNALS) and d["counts"] == {"accepted": 6, "held": 1, "documents_read": 4, "second_review": 0}
    north = next(f for f in d["funds"] if f["fund"].startswith("Northbrook"))
    assert north["period"] == "2026-11-30" and north["answers"]["outlook_tone"][0]["answer"] == "cautious"
    assert any(t["key"] == "team_change" and t["answer"] == "yes" and len(t["funds"]) == 1 for t in d["themes"])
    held = d["held"][0]
    assert held["key"] == "liquidity_restriction"
    alerts = c.get("/api/alerts").json()
    assert "manager_statement" in alerts["rules"] and not any(a.get("detail", {}).get("signal") == "liquidity_restriction" for a in alerts["alerts"])
    assert c.post(f"/api/signals/{held['id']}", json={"action": "accept", "text": "maybe"}).status_code == 422
    assert c.post(f"/api/signals/{held['id']}", json={"action": "accept"}).status_code == 200
    after = c.get("/api/alerts").json()["alerts"]
    assert after[0]["detail"]["signal"] in ("liquidity_restriction", "team_change") and after[0]["severity"] == "high"
    assert any(a["detail"].get("signal") == "liquidity_restriction" for a in after if a["rule"] == "manager_statement")
    assert c.get("/api/signals").json()["counts"]["held"] == 0
    case = c.get("/api/eval-cases").json()  # the decision is kept as a labelled case for the next eval
    assert len(case) == 1 and case[0]["key"] == "liquidity_restriction" and case[0]["decision"] == "accepted"
    assert case[0]["expected"] == case[0]["proposed"] and case[0]["content_hash"]
    from evals import cases

    assert cases.score([dict(case[0])]) == {"cases": 1, "match": 1, "differ": [], "document_gone": 0}
    assert cases.score([{**case[0], "expected": "no"}])["differ"][0]["key"] == "liquidity_restriction"


def test_a_person_approves_or_rejects_a_proposed_rule(seeded):
    from fastapi.testclient import TestClient

    from api.server import app
    from docintel import signals
    from docintel.db import Lesson, session_scope

    with session_scope() as s:
        s.add(Lesson(key="risk_reduced", text="Trimming a hedge is not cutting risk.", document_name="Northbrook_Nov.pdf"))
    c = TestClient(app)
    l = c.get("/api/signals").json()["lessons"][0]
    assert l["status"] == "proposed"
    with session_scope() as s:
        assert signals.approved_lessons(s) == {}
    assert c.post(f"/api/lessons/{l['id']}", json={"action": "accept"}).status_code == 200
    with session_scope() as s:
        assert signals.approved_lessons(s) == {"risk_reduced": ["Trimming a hedge is not cutting risk."]}
