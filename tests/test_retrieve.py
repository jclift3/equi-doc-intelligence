"""Passage retrieval: chunking, the metadata filter, the keyword and meaning arms, and how their rankings merge."""

import hashlib
from datetime import date

import numpy as np
import pytest

from docintel import llm

CONCEPTS = {  # a stand-in embedder: words that mean the same thing share a dimension
    "rates": ["rate", "rates", "duration", "central bank", "yield"],
    "people": ["portfolio manager", "departed", "left the firm", "key person", "staff"],
    "japan": ["japan", "japanese", "tokyo", "nikkei"],
    "credit": ["credit", "spreads", "distressed"],
}


class ConceptEmbedder:
    name = "fake:concepts"

    def _v(self, t: str) -> np.ndarray:
        t = t.lower()
        v = np.zeros(len(CONCEPTS) + 64, dtype=np.float32)
        v[:len(CONCEPTS)] = [float(any(w in t for w in ws)) for ws in CONCEPTS.values()]
        # A text about none of the concepts gets its own direction, so two unrelated texts are not "similar".
        v[len(CONCEPTS) + int(hashlib.md5(t.encode()).hexdigest(), 16) % 64] = 0.01
        return v / np.linalg.norm(v)

    def embed_documents(self, texts):
        return np.vstack([self._v(t) for t in texts])

    def embed_query(self, text):
        return self._v(text)


@pytest.fixture()
def embedder():
    llm.set_embedder(ConceptEmbedder())
    yield
    llm.set_embedder(None)


def _seed():
    from docintel.db import Document, Fact, session_scope
    from docintel.normalize import resolve_fund

    with session_scope() as s:
        d1 = Document(source="t", source_id="1", name="alpha_letter_sep.pdf", mime_type="", content_hash="1", status="processed",
                      doc_type="investor_letter", as_of_date=date(2026, 9, 30),
                      text="=== Page 1 ===\nAlpha Fund monthly letter. The fund returned 1.2%.\n\n=== Page 2 ===\n"
                           "We trimmed duration ahead of the central bank meeting.\n\nOur senior portfolio manager departed in August.")
        d2 = Document(source="t", source_id="2", name="beta_factsheet.pdf", mime_type="", content_hash="2", status="processed",
                      doc_type="fund_factsheet", as_of_date=date(2026, 10, 31),
                      text="=== Page 1 ===\nBeta Credit Fund factsheet. Spreads tightened in distressed telecom. Rates were not a factor.")
        d3 = Document(source="t", source_id="3", name="alpha_letter_jun.pdf", mime_type="", content_hash="3", status="processed",
                      doc_type="investor_letter", as_of_date=date(2026, 6, 30),
                      text="=== Page 1 ===\nAlpha Fund letter. We added to Tokyo-listed exporters.")
        s.add_all([d1, d2, d3])
        s.flush()
        a, b = resolve_fund(s, "Alpha Fund"), resolve_fund(s, "Beta Credit Fund")
        for doc, fund in ((d1, a), (d2, b), (d3, a)):
            s.add(Fact(document=doc, fund_id=fund.id, metric="monthly_return", period_end=doc.as_of_date, value=0.01,
                       value_as_printed="1%", source_quote="q", page=1, status="accepted", checks={}))


def test_passages_stay_on_one_page_and_long_text_is_cut_at_sentence_ends():
    from docintel.retrieve import CHUNK_CHARS, chunk_text

    body = "=== Page 1 ===\nShort intro.\n\n" + " ".join(f"Sentence number {i} is here." for i in range(120)) + "\n\n=== Page 2 ===\nTail."
    chunks = chunk_text(body)
    assert chunks[-1] == (2, "Tail.") and {p for p, _ in chunks} == {1, 2}
    assert all(len(t) <= CHUNK_CHARS + 40 for _, t in chunks) and len(chunks) > 3
    assert all(t.endswith(".") for _, t in chunks)


def test_meaning_finds_what_keywords_miss_and_the_merge_puts_agreement_first(db, embedder):
    from docintel.retrieve import search

    _seed()
    # No word of the question is in the passage; only the meaning arm can find it.
    r = search("Did a key person leave the firm?", mode="hybrid")
    top = r["results"][0]
    assert top["document"] == "alpha_letter_sep.pdf" and top["page"] == 2 and top["matched_by"] == ["meaning"]
    assert search("key person left the firm", mode="keyword")["results"] == []
    # "rates": the factsheet has the word, the letter has the meaning ("duration", "central bank"). Hybrid returns both,
    # and each says which arm found it.
    r = search("rates", mode="hybrid")
    by_doc = {h["document"]: h["matched_by"] for h in r["results"]}
    assert by_doc["beta_factsheet.pdf"] == ["keyword", "meaning"] and by_doc["alpha_letter_sep.pdf"] == ["meaning"]
    assert r["results"][0]["document"] == "beta_factsheet.pdf" and r["arms"] == ["keyword", "meaning"]


def test_metadata_narrows_the_documents_before_any_text_is_searched(db, embedder):
    from docintel.retrieve import search

    _seed()
    r = search("rates", funds=["Alpha"])
    assert {h["document"] for h in r["results"]} == {"alpha_letter_sep.pdf"} and r["filter"]["documents_searched"] == 2
    assert r["filter"]["funds"] == ["Alpha Fund"]
    assert search("Alpha Fund letter", doc_type="investor_letter", start="2026-09")["results"][0]["document"] == "alpha_letter_sep.pdf"
    assert {h["document"] for h in search("Alpha Fund letter", end="2026-06")["results"]} == {"alpha_letter_jun.pdf"}
    assert search("rates", funds=["No Such Fund"])["results"] == []


def test_the_index_follows_the_documents(db, embedder):
    from docintel.db import Chunk, Document, session_scope
    from docintel.retrieve import search, sync_index
    from sqlalchemy import func, select

    _seed()
    first = sync_index()
    assert first["documents_rechunked"] == 3 and first["passages_embedded"] >= 3 and first["model"] == "fake:concepts"
    assert sync_index()["passages_embedded"] == 0  # nothing changed, nothing redone
    with session_scope() as s:
        d = s.scalar(select(Document).where(Document.name == "alpha_letter_jun.pdf"))
        d.text = "=== Page 1 ===\nAlpha Fund letter. We bought Nikkei futures."
        s.scalar(select(Document).where(Document.name == "beta_factsheet.pdf")).status = "superseded"
    assert search("japan", mode="meaning")["results"][0]["snippet"].endswith("Nikkei futures.")
    assert search("spreads")["results"] == []  # a superseded document leaves the index
    with session_scope() as s:
        assert s.scalar(select(func.count(Chunk.id)).where(Chunk.embedding.is_(None))) == 0


def test_without_an_embedder_search_is_keyword_only_and_says_so(db):
    from docintel.retrieve import search

    _seed()
    r = search("duration")
    assert r["arms"] == ["keyword"] and "keyword search" in r["note"] and r["results"][0]["page"] == 2


def test_ask_tool_and_api_pass_filters_through(db, embedder):
    from fastapi.testclient import TestClient

    from api.server import app
    from docintel.query import tool_search_documents

    _seed()
    r = tool_search_documents("key person departure", funds=["Alpha"], doc_type="investor_letter").data
    assert r["searched_by"] == ["keyword", "meaning"] and "departed in August" in r["results"][0]["passage"]
    c = TestClient(app)
    api = c.get("/api/search", params={"q": "rates"}).json()
    assert api["searched_by"] == ["keyword", "meaning"] and len({d["document_id"] for d in api["documents"]}) == len(api["documents"])
    st = c.get("/api/search/status").json()
    assert st["passages"] == st["embedded"] > 0 and st["model"] == "fake:concepts"


def test_retrieval_eval_scoring_and_its_labels_point_at_real_text():
    from pathlib import Path

    from docintel.parsing import parse
    from evals.retrieval_eval import CASES, HERE, HOLDOUT, rank_of, summarize

    res = [{"document": "a.pdf", "passage": "nothing"}, {"document": "b.pdf", "passage": "The Gate was applied"}]
    assert rank_of(res, ("b.pdf",), "gate") == 2 and rank_of(res, ("a.pdf",), "gate") is None
    assert summarize([1, 2, None, 4]) == {"n": 4, "first": 1, "top3": 2, "mrr": round((1 + 0.5 + 0.25) / 4, 3)}
    # Every label names a real file whose text contains the phrase, so a miss is the search's fault, not the label's.
    for _kind, q, docs, phrase in CASES + HOLDOUT:
        for name in docs:
            p = next(Path(HERE / f).joinpath(name) for f in ("corpus", "corpus_narrative") if (HERE / f / name).exists())
            assert phrase.lower() in parse(p.read_bytes(), name).full_text.lower(), (q, name)


def test_the_configured_embedder_loads_once_and_a_weak_keyword_match_stays_weak(db, monkeypatch):
    from docintel.retrieve import _coverage, _terms, search

    made = []
    llm.register_embedder("fake", lambda model: made.append(model) or ConceptEmbedder())
    monkeypatch.setattr(llm, "embed_model", lambda: "fake:concepts")
    llm.set_embedder(None)
    try:
        _seed()
        assert search("rates")["arms"] == ["keyword", "meaning"] and llm.embedding_status()["error"] is None
        search("credit")
        assert made == ["concepts"]
        # One of the question's four content words matched: the keyword arm alone must not carry the passage to the top.
        assert _coverage(_terms("which managers talk about people leaving"), "office [[manager]]") == 0.25
        r = search("did a key person or portfolio manager depart")["results"]
        assert r[0]["document"] == "alpha_letter_sep.pdf" and r[0]["page"] == 2
    finally:
        llm.set_embedder(None)
        llm._embedder = None


def test_a_question_nothing_answers_returns_nothing_not_its_nearest_noise(db, embedder):
    from docintel.retrieve import search

    _seed()
    assert search("Okafor")["results"] == []  # no such word, and no passage close in meaning
    assert search("what is on the menu")["results"] == []  # only stopwords would have matched


def test_one_common_word_is_not_a_keyword_match(db):
    from docintel.retrieve import search

    _seed()
    # "fund" is in most passages here and nothing mentions a picnic or sandwiches: no result beats a noisy one.
    assert search("fund picnic sandwiches umbrella", mode="keyword")["results"] == []
    assert search("central bank meeting", mode="keyword")["results"]
