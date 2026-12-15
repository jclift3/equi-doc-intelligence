"""The web API is a thin layer over docintel: every read endpoint answers on an empty and on a seeded database."""

import json
import os

import pytest

os.environ["DOCINTEL_NO_SYNC"] = "1"

READS = ["/api/overview", "/api/metrics", "/api/facts", "/api/compare", "/api/alerts", "/api/review", "/api/documents",
         "/api/runs", "/api/evals"]


@pytest.fixture()
def client(db):
    from fastapi.testclient import TestClient

    from api.server import app

    return TestClient(app)


def test_every_read_endpoint_answers_on_an_empty_database(client):
    for url in READS:
        assert client.get(url).status_code == 200, url
    assert client.get("/api/overview").json()["counts"]["documents"] == 0


def test_seeded_database_round_trip_and_review_decision(client, corpus):
    from docintel.db import Fact, session_scope
    from evals.run_evals import seed_truth

    seed_truth(json.loads((corpus / "ground_truth.json").read_text()))
    ov = client.get("/api/overview").json()
    assert ov["counts"]["funds"] == 8 and ov["alert_count"] >= 3 and len(ov["funds"]) >= 8
    rows = client.get("/api/facts?metric=monthly_return").json()["rows"]
    fact = client.get(f"/api/facts/{rows[0]['id']}").json()
    assert fact["fund"] == rows[0]["fund"] and fact["quote"]
    assert client.get("/api/compare").json()["scorecard"]["funds"]
    assert all(a["evidence"] for a in client.get("/api/alerts").json()["alerts"] if a["fact_ids"])

    with session_scope() as s:
        s.get(Fact, rows[0]["id"]).status = "needs_review"
    assert [i["id"] for i in client.get("/api/review").json()["items"]] == [rows[0]["id"]]
    assert client.post(f"/api/review/{rows[0]['id']}", json={"action": "accept", "value": 0.5}).status_code == 200
    with session_scope() as s:
        f = s.get(Fact, rows[0]["id"])
        assert (f.status, f.value, f.reviewed_by_human) == ("accepted", 0.5, True)
    assert client.post("/api/review/999999", json={"action": "accept"}).status_code == 404


def test_overview_survives_funds_with_no_strategy_or_currency_on_file(client, corpus):
    """Live data has gaps the seeded truth does not: a fund with no stated strategy must not break the page."""
    from sqlalchemy import update

    from docintel.db import Fact, Fund, session_scope
    from evals.run_evals import seed_truth

    seed_truth(json.loads((corpus / "ground_truth.json").read_text()))
    with session_scope() as s:
        s.execute(update(Fund).values(strategy=None))
        s.execute(update(Fact).values(currency=None))
        for f in s.query(Fact).filter(Fact.metric == "strategy"):
            s.delete(f)
    r = client.get("/api/overview")
    assert r.status_code == 200 and all(f["strategy"] == "" for f in r.json()["funds"])


def test_a_share_class_that_repeats_the_fund_level_returns_is_shown_once():
    import pandas as pd

    from docintel.views import glance_frame

    def row(sc, m, v):
        return {"fund": "Halcyon", "fund_id": 1, "strategy": None, "share_class": sc, "metric": "monthly_return",
                "period_end": pd.Period(m, "M").end_time.date(), "value": v, "text_value": None, "currency": None}

    cur = pd.DataFrame([row("", "2026-09", 0.02), row("", "2026-10", 0.0136), row("Class A", "2026-10", 0.0136),
                        row("Class I", "2026-09", 0.021), row("Class I", "2026-10", 0.014)])
    glance, _ = glance_frame(cur)
    assert sorted(glance["Fund"]) == ["Halcyon", "Halcyon (Class I)"]


def test_a_class_with_extra_months_is_folded_into_the_fund_row_when_shared_months_agree():
    import pandas as pd

    from docintel.views import glance_frame

    def row(sc, m, v):
        return {"fund": "Northbrook", "fund_id": 1, "strategy": None, "share_class": sc, "metric": "monthly_return",
                "period_end": pd.Period(m, "M").end_time.date(), "value": v, "text_value": None, "currency": None}

    cur = pd.DataFrame([row("", "2026-09", 0.01), row("", "2026-10", 0.0234), row("Class A USD", "2026-08", 0.004),
                        row("Class A USD", "2026-10", 0.0234)])
    glance, _ = glance_frame(cur)
    assert list(glance["Fund"]) == ["Northbrook"]
    assert glance["Last 12 months"].iloc[0][-3:] == [0.4, 1.0, 2.34]


def test_the_app_shows_model_tiers_not_model_names():
    from api.server import clean
    from docintel.config import hide_model_names, model_tier, settings

    assert model_tier(settings.models.extract) == "mid model" and model_tier(settings.models.escalate) == "large model"
    assert model_tier("local:BAAI/bge-base-en-v1.5") == "open embedding model"
    shown = clean({"calls": [{"model": settings.models.judge}], "md": f"Models: {settings.models.read} then {settings.models.resolve}"})
    assert shown == {"calls": [{"model": "small model"}], "md": "Models: mid model then large model"}
    assert clean({"model": settings.models.judge}, raw=True) == {"model": settings.models.judge}  # replay needs the real id
    assert hide_model_names("Claude Monet, a fund called Gemini Partners") == "Claude Monet, a fund called Gemini Partners"


def test_review_reports_held_statements_and_run_calls_expose_tier(client):
    from datetime import date

    from docintel.config import settings
    from docintel.db import Document, ModelCall, Signal, session_scope

    with session_scope() as s:
        doc = Document(source="local", source_id="m1", name="letter.pdf", mime_type="application/pdf",
                       content_hash="h1", status="needs_review", as_of_date=date(2026, 10, 31))
        s.add(doc)
        s.flush()
        sig = Signal(document_id=doc.id, key="risk_reduced", answer="not_mentioned", status="needs_review",
                     checks={"absence_confirmed": {"ok": False, "detail": "possible miss"}})
        call = ModelCall(trace_id="tr123", workflow="ingest", step="signals.read", document_id=doc.id, seq=1,
                         kind="parse", model=settings.models.read, attempt=1, status="ok", latency_ms=420,
                         input_tokens=100, output_tokens=50, cost_usd=0.001, request={"kind": "parse"}, response={"ok": 1})
        s.add_all([sig, call])
        s.flush()
        sig_id = sig.id

    rev = client.get("/api/review").json()
    assert rev["held_statements"] == 1
    assert client.post(f"/api/signals/{sig_id}", json={"action": "accept", "text": "yes"}).status_code == 200
    assert client.get("/api/review").json()["held_statements"] == 0

    calls = client.get("/api/runs/tr123/calls").json()
    assert len(calls) == 1 and calls[0]["tier"] == "mid model"
