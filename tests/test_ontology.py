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
        assert exposure[0]["fund_id"] == fid and exposure[0]["mention_id"] and exposure[0]["person_id"]  # the map can open each end
        assert f["links"]["people"][0]["state"] == "departed"  # one word a drawing can colour by
        n = ontology.counts(s)
        assert n["Person"] == 2 and n["Manager"] == 1 and n["Fund"] >= 1 and n["Trait"] == len(ontology.schema()["traits"])
        g = ontology.graph(s)
        ids = {x["id"] for x in g["nodes"]}
        assert all(l["source"] in ids and l["target"] in ids for l in g["links"])  # no dangling links
        okafor = [x for x in g["nodes"] if x["type"] == "PersonMention"]
        assert len(okafor) == 1 and okafor[0]["state"] == "departed" and okafor[0]["quote"]  # only the checked mention, with its line
        assert {"Person:%d" % exposure[0]["person_id"], f"Fund:{fid}"} <= ids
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


def test_merging_funds_moves_every_row_keeps_the_names_and_is_logged(seeded):
    """A merge used to crash on a foreign key when the dropped fund had statements or people, and wrote no log."""
    from fastapi.testclient import TestClient

    from api.server import app
    from docintel.db import ActionLog, Document, Fact, Fund, FundAlias, PersonLink, Signal, session_scope
    from docintel.signals import check_people, store_people

    with session_scope() as s:
        keep, drop = list(s.scalars(select(Fund).order_by(Fund.id)))[:2]
        doc = s.scalar(select(Document).where(Document.id.in_(select(Fact.document_id).where(Fact.fund_id == drop.id))))
        people = check_people([{"name": "Daniel Okafor", "relation": "key_person", "event": "departed", "page": 1,
                                "quote": "Mr Okafor is a named key person under the partnership agreement."}], PAGES, True)
        store_people(s, doc, people, None, {drop.id: drop}, PAGES[0])
        s.add(Signal(document=doc, fund_id=drop.id, key="team_change", answer="yes", quote="q", status="accepted"))
        s.add(FundAlias(alias_key="merge test alias", raw_name="Merge Test Alias", fund=drop))
        keep_id, drop_id = keep.id, drop.id
    r = TestClient(app).post("/api/funds/merge", json={"keep": keep_id, "drop": drop_id})
    assert r.status_code == 200, r.text
    with session_scope() as s:
        assert s.get(Fund, drop_id) is None
        for model in (Fact, Signal, PersonLink):
            assert not s.scalars(select(model).where(model.fund_id == drop_id)).first()
        assert s.scalar(select(FundAlias).where(FundAlias.alias_key == "merge test alias")).fund_id == keep_id
        assert [(l.action, l.object_id, l.params) for l in s.scalars(select(ActionLog))] == [("merge_fund", drop_id, {"into": keep_id})]
    assert TestClient(app).post("/api/funds/merge", json={"keep": keep_id, "drop": keep_id}).status_code == 422


def test_a_fund_shows_the_statements_of_its_own_letters_but_not_of_superseded_ones(seeded):
    """Most letters cover one fund, so their statements carry no fund of their own; they still belong to it."""
    from docintel.db import Document, Fact, Fund, Signal, session_scope

    with session_scope() as s:
        fund = s.scalar(select(Fund).where(Fund.id.in_(select(Fact.fund_id))))
        doc = s.scalar(select(Document).where(Document.id.in_(select(Fact.document_id).where(Fact.fund_id == fund.id))))
        g = Signal(document=doc, fund_id=None, key="outlook_tone", answer="cautious", quote="q", status="accepted")
        s.add(g)
        s.flush()
        fid, did, gid = fund.id, doc.id, g.id
    with session_scope() as s:
        assert gid in {x["id"] for x in ontology.get_object(s, "Fund", fid)["links"]["statements"]}
        s.get(Document, did).status = "superseded"
    with session_scope() as s:
        assert gid not in {x["id"] for x in ontology.get_object(s, "Fund", fid)["links"]["statements"]}


def test_a_correction_is_read_in_the_units_shown_and_an_implausible_one_is_refused():
    """The review box used to take the stored form: "1.5%" became NaN and was dropped, and "1.5" became +150%."""
    import pytest

    from docintel.normalize import parse_entered

    assert parse_entered("monthly_return", "1.5%") == pytest.approx(0.015)
    assert parse_entered("monthly_return", "1.5") == pytest.approx(0.015)
    assert parse_entered("monthly_return", "-0.85%") == pytest.approx(-0.0085)
    assert parse_entered("monthly_return", "(0.85)%") == pytest.approx(-0.0085)
    assert parse_entered("management_fee_rate", "150 bps") == pytest.approx(0.015)
    assert parse_entered("ending_balance", "4,032,100") == 4_032_100
    with pytest.raises(ValueError):
        parse_entered("monthly_return", "n/a")


def test_accepting_a_held_value_with_a_correction_checks_it(seeded):
    from fastapi.testclient import TestClient

    from api.server import app
    from docintel.db import Fact, session_scope

    with session_scope() as s:
        f = s.scalar(select(Fact).where(Fact.metric == "monthly_return"))
        f.status = "needs_review"
        fid = f.id
    c = TestClient(app)
    assert c.post(f"/api/review/{fid}", json={"action": "accept", "entered": "150%"}).status_code == 422
    assert c.post(f"/api/review/{fid}", json={"action": "accept", "entered": "abc"}).status_code == 422
    assert c.post(f"/api/review/{fid}", json={"action": "accept", "entered": "1.5%"}).status_code == 200
    with session_scope() as s:
        f = s.get(Fact, fid)
        assert f.status == "accepted" and abs(f.value - 0.015) < 1e-12
