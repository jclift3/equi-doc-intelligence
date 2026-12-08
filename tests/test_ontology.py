"""The ontology: objects with links, people as first-class objects with their proof, and actions that are declared and logged."""

from sqlalchemy import select

from docintel import ontology
from tests.test_statements import seeded  # noqa: F401  (fixture)

PAGES = ["Team update. After eleven years, Daniel Okafor, co-portfolio manager, will leave the firm at the end of January 2027. "
         "Priya Raman becomes sole portfolio manager. Mr Okafor is a named key person under the partnership agreement."]


def test_a_person_is_accepted_only_on_a_line_that_is_in_the_document_and_names_them():
    from docintel.signals import check_people

    people = [
        {"name": "Daniel Okafor", "relation": "key_person", "event": "departed", "page": 1,
         "quote": "Mr Okafor is a named key person under the partnership agreement."},
        {"name": "Priya Raman", "relation": "portfolio_manager", "event": "promoted", "page": 1,
         "quote": "Daniel Okafor, co-portfolio manager, will leave the firm at the end of January 2027."},  # real line, wrong person
        {"name": "Helen Voss", "relation": "key_person", "event": "none", "page": 1, "quote": "Helen Voss is our founder."},  # invented line
        {"name": "Okafor", "relation": "other", "event": "none", "page": 1, "quote": "Mr Okafor is a named key person under the partnership agreement."},
    ]
    out = check_people(people, PAGES, True)
    assert [p["passed"] for p in out] == [True, False, False, False]
    assert not out[1]["checks"]["name_in_quote"]["ok"] and not out[2]["checks"]["quote_in_source"]["ok"] and "full_name" in out[3]["checks"]
    assert not check_people(people[:1], PAGES, False)[0]["passed"]  # a scan: nothing can be checked, so nothing is accepted


def test_people_and_managers_become_objects_linked_to_funds_and_the_key_person_question_is_a_query(seeded):
    from docintel.db import Document, Fund, session_scope
    from docintel.signals import check_people, store_people

    with session_scope() as s:
        doc = s.scalars(select(Document)).first()
        fund = s.scalars(select(Fund)).first()
        people = check_people([
            {"name": "Daniel Okafor", "role": "co-portfolio manager", "relation": "key_person", "event": "departed", "page": 1,
             "quote": "Mr Okafor is a named key person under the partnership agreement."},
            {"name": "Helen Voss", "relation": "key_person", "event": "none", "page": 1, "quote": "Helen Voss is our founder."}], PAGES, True)
        store_people(s, doc, people, "Halcyon Partners", {fund.id: fund}, "Halcyon Partners LLP. " + PAGES[0])
        store_people(s, doc, people, "Made Up Capital", {fund.id: fund}, PAGES[0])  # again: no duplicates, and an unprinted manager is ignored
        fid = fund.id
    with session_scope() as s:
        f = ontology.get_object(s, "Fund", fid)
        assert [m["title"] for m in f["links"]["run by"]] == ["Halcyon Partners"]
        assert [p["title"] for p in f["links"]["people"]] == ["Daniel Okafor: key person, departed"]  # the unproven mention is held, not linked
        assert f["links"]["statements"] and f["links"]["values"] and "scorecard" in f["functions"]
        mgr = ontology.get_object(s, "Manager", f["links"]["run by"][0]["id"])
        assert mgr["links"]["runs"][0]["id"] == fid
        exposure = ontology.key_person_exposure(s)
        assert len(exposure) == 1 and exposure[0]["person"] == "Daniel Okafor" and exposure[0]["event"] == "departed" and exposure[0]["quote"]
        assert len(ontology.list_objects(s, "Person")) == 2 and len(ontology.list_objects(s, "Manager")) == 1


def test_an_action_is_declared_validated_and_logged_with_before_and_after(seeded):
    from fastapi.testclient import TestClient

    from api.server import app
    from docintel.db import ActionLog, Signal, session_scope

    c = TestClient(app)
    sch = c.get("/api/ontology").json()
    assert {o["name"] for o in sch["objects"]} >= {"Manager", "Fund", "Person", "Document", "ReportedValue", "Statement", "Rule"}
    assert len(sch["traits"]) >= 19 and any(a["name"] == "accept_statement" and a["on"] == "Statement" for a in sch["actions"])
    with session_scope() as s:
        held = s.scalar(select(Signal).where(Signal.status == "needs_review")).id
        done = s.scalar(select(Signal).where(Signal.status == "accepted")).id
    view = c.get(f"/api/objects/Statement/{held}").json()
    assert view["actions"] == ["accept_statement", "reject_statement"] and "Evidenced" in view["interfaces"] and view["links"]["said in"]
    assert c.get(f"/api/objects/Statement/{done}").json()["actions"] == ["flag_statement"]  # settled: a person can only flag it
    assert c.post(f"/api/objects/Statement/{done}/actions/reject_statement", json={}).status_code == 422
    assert c.post(f"/api/objects/Statement/{held}/actions/accept_statement", json={"params": {"answer": "maybe"}}).status_code == 422
    assert c.post(f"/api/objects/Fund/{held}/actions/accept_statement", json={}).status_code == 404  # an action belongs to its type
    after = c.post(f"/api/objects/Statement/{held}/actions/accept_statement", json={}).json()
    assert after["properties"]["status"] == "accepted" and after["actions"] == ["flag_statement"]
    h = after["history"][0]
    assert h["action"] == "accept_statement" and h["before"]["status"] == "needs_review" and h["after"] == {**h["before"], "status": "accepted", "settled_by": "person"}
    with session_scope() as s:
        assert [(l.action, l.actor) for l in s.scalars(select(ActionLog))] == [("accept_statement", "reviewer")]  # refused attempts change nothing


def test_a_person_named_in_a_letter_that_covers_two_funds_is_linked_to_both(seeded):
    from docintel.db import Document, Fund, session_scope
    from docintel.signals import check_people, store_people

    with session_scope() as s:
        doc = s.scalars(select(Document)).first()
        funds = {f.id: f for f in s.scalars(select(Fund)).all()[:2]}
        people = check_people([{"name": "Daniel Okafor", "relation": "key_person", "event": "none", "page": 1,
                                "quote": "Mr Okafor is a named key person under the partnership agreement."}], PAGES, True)
        store_people(s, doc, people, None, funds, PAGES[0])
    with session_scope() as s:
        assert sorted(r["fund"] for r in ontology.key_person_exposure(s)) == sorted(f.name for f in s.scalars(select(Fund)).all()[:2])
        assert len(ontology.list_objects(s, "Person")) == 1
