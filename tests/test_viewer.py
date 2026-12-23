"""Opening a document at the line something rests on: pages, and where each passage sits on them."""

import json
from datetime import date

import pytest

from docintel.parsing import ParsedDocument, split_pages


def test_split_pages_undoes_full_text():
    pages = ["One\n\ntwo", "", "three\n"]
    assert split_pages(ParsedDocument(kind="pdf", pages=pages).full_text) == pages
    assert split_pages("") == [] and split_pages("no marker") == ["no marker"]


@pytest.fixture()
def client(db, corpus):
    from fastapi.testclient import TestClient

    from api.server import app
    from docintel.db import Document, session_scope
    from evals.run_evals import seed_truth

    seed_truth(json.loads((corpus / "ground_truth.json").read_text()))
    with session_scope() as s:
        for name, text in (("Northbrook_GM_Factsheet_Oct2026.pdf", "x"), ("Northbrook_Factsheet_Aug2026_scan.pdf", "")):
            s.add(Document(source="t", source_id=name, name=name, mime_type="application/pdf", content_hash=name, status="processed",
                           page_count=1, text=text, raw_bytes_path=str(corpus / name)))
        s.add(Document(source="t", source_id="n", name="note.html", mime_type="text/html", content_hash="n", status="processed",
                       page_count=1, text="=== Page 1 ===\nWe cut gross exposure in May.\nMr Okafor will leave the firm.", raw_bytes_path=None))
        s.add(Document(source="t", source_id="c", name="r.csv", mime_type="text/csv", content_hash="c", status="processed",
                       page_count=1, text="=== Page 1 ===\ndate,fund,ret\n2026-01-31,A,0.01\n2026-02-28,A,0.02"))
    return TestClient(app)


def _id(name, source="t"):
    from sqlalchemy import select

    from docintel.db import Document, session_scope

    with session_scope() as s:
        return s.scalars(select(Document.id).where(Document.name == name, Document.source == source)).one()


def test_a_pdf_passage_is_boxed_on_its_page(client):
    i = _id("Northbrook_GM_Factsheet_Oct2026.pdf")
    v = client.get(f"/api/documents/{i}/view").json()
    assert v["kind"] == "pages" and v["pages"] == 1
    p = client.get(f"/api/documents/{i}/pages/1", params={"quote": "Dealing Monthly, 60 days' notice"}).json()
    boxes = p["marks"][0]["boxes"]
    assert boxes and all(0 <= x0 < x1 <= 1 and 0 <= y0 < y1 <= 1 for x0, y0, x1, y1 in boxes)
    assert client.get(f"/api/documents/{i}/pages/1/image.png").content[:4] == b"\x89PNG"
    assert client.get(f"/api/documents/{i}/original.pdf").content[:4] == b"%PDF"
    assert client.get(f"/api/documents/{i}/pages/9").status_code == 404
    assert client.get("/api/documents/99999/view").status_code == 404


def test_a_scan_opens_but_nothing_is_marked(client):
    p = client.get(f"/api/documents/{_id('Northbrook_Factsheet_Aug2026_scan.pdf')}/pages/1", params={"quote": "Dealing Monthly"}).json()
    assert p["marks"][0]["boxes"] == []


def test_text_documents_mark_a_span_and_are_never_served_as_a_page(client):
    from docintel.db import Fact, Fund, Signal, session_scope

    html, table = _id("note.html"), _id("r.csv")
    with session_scope() as s:
        fund = s.query(Fund).first()
        s.add(Signal(document_id=html, key="risk_reduced", answer="yes", quote="We cut gross exposure in May.", page=1, status="accepted",
                     evidence=[{"quote": "We cut gross exposure in May.", "page": 1, "source": "reader"},
                               {"quote": "Mr Okafor will leave the firm.", "page": 1, "source": "keyword"}]))
        s.add(Signal(document_id=html, key="gross_exposure", answer="x", quote="Mr Okafor", page=1, status="rejected"))
        s.add(Fact(document_id=table, fund_id=fund.id, metric="monthly_return", period_end=date(2026, 2, 28), value=0.02, value_as_printed="0.02", page=3,
                   source_quote="row 3: 2026-02-28, A | ret = 0.02", status="accepted"))
    got = client.get(f"/api/documents/{html}/view").json()["passages"]
    assert [p["quote"] for p in got] == ["We cut gross exposure in May."]  # support only: no related mentions, nothing rejected
    p = client.get(f"/api/documents/{html}/pages/1").json()
    a, b = p["marks"][0]["span"]
    assert p["text"][a:b] == "We cut gross exposure in May."
    assert client.get(f"/api/documents/{html}/original.pdf").status_code == 404
    p = client.get(f"/api/documents/{table}/pages/1").json()
    a, b = p["marks"][0]["span"]
    assert p["text"][a:b] == "2026-02-28,A,0.02"
