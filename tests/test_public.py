"""Real public documents: kept apart from the demo corpus, labelled in the API, and listed with where they came from."""

import os

os.environ["DOCINTEL_NO_SYNC"] = "1"


def _manifest(tmp_path, monkeypatch, corpus):
    import json

    from docintel import public

    folder = tmp_path / "public"
    folder.mkdir()
    (folder / "real.pdf").write_bytes((corpus / "Meridian_Letter_September_2026.pdf").read_bytes())
    m = tmp_path / "sources.json"
    m.write_text(json.dumps({"documents": [
        {"file": "real.pdf", "url": "https://example.org/real.pdf", "publisher": "Example", "manager": "Meridian",
         "fund": "Meridian Equity Long/Short Fund", "kind": "Monthly letter"},
        {"file": "not_downloaded.pdf", "url": "https://example.org/missing.pdf", "manager": "Other", "fund": "Other"}]}))
    monkeypatch.setattr(public, "MANIFEST", m)
    return public.PublicDocs(folder)


def test_public_documents_are_their_own_source_and_do_not_retire_the_demo(db, corpus, tmp_path, monkeypatch):
    from fastapi.testclient import TestClient
    from sqlalchemy import select

    from api.server import app
    from docintel import llm
    from docintel.db import Document, session_scope
    from docintel.pipeline import ingest_bytes
    from docintel.sync import sync_once
    from tests.test_pipeline import ScriptedLLM

    conn = _manifest(tmp_path, monkeypatch, corpus)
    assert [f.source_id for f in conn.list_files()] == ["https://example.org/real.pdf"]  # only what was downloaded
    llm.set_client(ScriptedLLM())
    try:
        demo = (corpus / "Meridian_Letter_August_2026.pdf").read_bytes()
        ingest_bytes(source="local", source_id="demo.pdf", name="demo.pdf", data=demo, mime_type="application/pdf")
        rep = sync_once(conn)
        assert rep.ingested == ["real.pdf"] and rep.removed == []
        assert sync_once(conn).ingested == []  # unchanged file: nothing to do
    finally:
        llm.set_client(None)
    with session_scope() as s:
        assert {d.source: d.status for d in s.scalars(select(Document))} == {"local": "processed", "public": "processed"}

    docs = {d["name"]: d for d in TestClient(app).get("/api/documents").json()}
    assert docs["demo.pdf"]["public"] is None
    assert docs["real.pdf"]["public"] == {"url": "https://example.org/real.pdf", "publisher": "Example", "manager": "Meridian",
                                          "fund": "Meridian Equity Long/Short Fund", "strategy": None, "kind": "Monthly letter"}
    assert TestClient(app).get(f"/api/documents/{docs['real.pdf']['id']}").json()["public"]["url"] == "https://example.org/real.pdf"
    assert any(f["public"] for f in TestClient(app).get("/api/overview").json()["funds"])


def test_the_manifest_names_every_document_once_with_its_source(monkeypatch):
    from docintel import public

    docs = public.manifest()
    assert 10 <= len(docs) <= 20
    assert len({d["file"] for d in docs}) == len({d["url"] for d in docs}) == len(docs)
    assert all(d["url"].startswith("https://") and d["publisher"] and d["manager"] and d["kind"] for d in docs)
