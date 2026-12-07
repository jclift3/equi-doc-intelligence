"""Retrieval over document text: narrow by metadata, search two ways, merge the rankings.

A question about what a document *says* goes through three stages, each cheaper than reading everything:

1. **Filter** on what is already structured: fund, document type, date. "What did Meridian say in Q3" is a
   dozen documents before any text is searched.
2. **Retrieve** passages two ways over the documents that are left:
   - keyword: SQLite FTS5, BM25 ranking, stemmed. Exact names, tickers, figures.
   - meaning: embeddings, cosine similarity. "rate risk" finds "trimmed duration ahead of the central bank".
3. **Merge** the two: each arm's score is scaled 0..1 for the question and they are added, weighted toward
   meaning. A strong exact match still wins outright; a passage both arms like comes first. Every hit says
   which arm found it. (Rank fusion was tried first and measured worse: weak matches in both arms outvoted
   one strong match in one.)

Passages (chunks), not pages or documents, are the unit: two or three sentences, with the page they sit on.
The reader gets the passage plus its neighbours.

The embedding model is a setting (``DOCINTEL_MODEL_EMBED``, see llm.py), not a dependency of the design: the default runs
locally with no key; ``llm.register_embedder`` adds a hosted one. With no embedder available, search degrades to
keyword only and says so. Vectors are searched by brute force in memory, which is right up to roughly a
hundred thousand passages; past that the same interface sits on pgvector or a vector index (see README).
"""

from __future__ import annotations

import hashlib
import math
import os
import re
import threading
from datetime import date

import numpy as np
from sqlalchemy import delete, select, text

from .db import Chunk, Document, Fact, Fund, Signal, engine, init_db, session_scope
from .llm import Embedder, embedding_status, get_embedder

# Passage size, the merge rule and the default model were chosen by evals/retrieval_tune.py (three sizes, two models,
# nine merge rules, scored on 24 questions and checked on 12 held out). See evals/results/*-retrieval*.md.
CHUNK_CHARS = 250      # target passage size: two or three sentences. Smaller passages embed one idea each
CHUNK_MIN = 80         # a short trailing piece is folded into the passage before it
KEYWORD_WEIGHT = 0.3   # hybrid score = 0.3 x keyword + 0.7 x meaning, each scaled 0..1 for the question
MEANING_TAG = 0.6      # a hit is labelled "meaning" when it is this far from the average passage toward the best
ARM_DEPTH = 40         # how many candidates each arm contributes before the merge
# An absolute floor under any "meaning" candidate, so a question nothing in the corpus answers returns nothing
# instead of its nearest noise. Model-specific: for the default model unrelated passages score about 0.45 to 0.51
# and related ones 0.59 and up (evals/retrieval_eval.py prints the similarities of the right passages).
MIN_COVERAGE = float(os.getenv("DOCINTEL_MIN_COVERAGE", "0.15"))  # rarity-weighted share of the question's words a keyword hit must contain
MIN_COSINE = float(os.getenv("DOCINTEL_MIN_COSINE", "0.55"))
_PAGE = re.compile(r"=== Page (\d+) ===")

# --------------------------------------------------------------------------- #
# Chunking
# --------------------------------------------------------------------------- #


def _pages(body: str) -> list[tuple[int, str]]:
    parts = _PAGE.split(body or "")
    if len(parts) < 3:
        return [(1, body or "")]
    return [(int(parts[i]), parts[i + 1]) for i in range(1, len(parts) - 1, 2)]


def _pieces(page: str) -> list[str]:
    """Paragraphs; a paragraph longer than a passage is cut at line or sentence ends."""
    out = []
    for para in re.split(r"\n\s*\n", page):
        para = para.strip()
        if not para:
            continue
        if len(para) <= CHUNK_CHARS:
            out.append(para)
            continue
        cur = ""
        for part in re.split(r"(?<=[.!?])\s+|\n", para):
            if cur and len(cur) + len(part) + 1 > CHUNK_CHARS:
                out.append(cur)
                cur = ""
            cur = f"{cur} {part}".strip() if cur else part
            while len(cur) > CHUNK_CHARS * 2:  # a wall of text with no breaks
                out.append(cur[:CHUNK_CHARS])
                cur = cur[CHUNK_CHARS:]
        if cur:
            out.append(cur)
    return out


def chunk_text(body: str) -> list[tuple[int, str]]:
    """(page, passage) pairs. Passages never cross a page, so every hit has one page to open."""
    out: list[tuple[int, str]] = []
    for page, ptext in _pages(body):
        cur = ""
        for piece in _pieces(ptext):
            if cur and len(cur) + len(piece) + 2 > CHUNK_CHARS:
                out.append((page, cur))
                cur = ""
            cur = f"{cur}\n\n{piece}" if cur else piece
        if cur:
            if out and out[-1][0] == page and len(cur) < CHUNK_MIN:
                out[-1] = (page, out[-1][1] + "\n\n" + cur)
            else:
                out.append((page, cur))
    return out


# --------------------------------------------------------------------------- #
# Index: chunks + FTS rows + vectors, kept in step with the documents table
# --------------------------------------------------------------------------- #

_vectors: dict[str, tuple[np.ndarray, np.ndarray]] = {}  # embed model -> (chunk ids, matrix)
_index_lock = threading.Lock()


def _doc_sig(name: str, body: str | None) -> str:
    return hashlib.sha1(f"{CHUNK_CHARS}|{name}|{body or ''}".encode()).hexdigest()[:16]


def sync_index(embed: bool = True) -> dict:
    """Bring passages, the keyword index and the vectors up to date with the documents. Idempotent and incremental:
    only new or changed documents are re-chunked, only passages without a vector for the current model are embedded."""
    with _index_lock:
        init_db()  # a database made before a table existed gains it here
        changed = 0
        with session_scope() as s:
            docs = s.execute(select(Document.id, Document.name, Document.text).where(Document.status != "superseded")).all()
            have = dict(s.execute(select(Chunk.document_id, Chunk.doc_sig).distinct()).all())
            live = {d.id for d in docs}
            gone = [i for i in have if i not in live]
            if gone:
                s.execute(delete(Chunk).where(Chunk.document_id.in_(gone)))
                changed += len(gone)
            for doc_id, name, body in docs:
                sig = _doc_sig(name, body)
                if have.get(doc_id) == sig:
                    continue
                s.execute(delete(Chunk).where(Chunk.document_id == doc_id))
                for seq, (page, passage) in enumerate(chunk_text(body or "")):
                    s.add(Chunk(document_id=doc_id, doc_sig=sig, page=page, seq=seq, text=passage))
                changed += 1
        if changed or not _fts_ready():  # noqa: SIM102
            _rebuild_fts()
            _vectors.clear()
        embedded = 0
        e = get_embedder() if embed else None
        if e is not None:
            with session_scope() as s:
                todo = s.execute(select(Chunk.id, Chunk.text, Document.name).join(Document, Chunk.document_id == Document.id)
                                 .where((Chunk.embedding.is_(None)) | (Chunk.embed_model != e.name))).all()
                for i in range(0, len(todo), 64):
                    batch = todo[i:i + 64]
                    # The document's name travels with each passage, so "the Meridian letter" can match on meaning too.
                    vecs = e.embed_documents([f"{name}\n{t}" for _, t, name in batch])
                    for (cid, _, _), v in zip(batch, vecs):
                        s.execute(text("UPDATE chunks SET embedding = :v, embed_model = :m WHERE id = :i"),
                                  {"v": np.asarray(v, dtype=np.float32).tobytes(), "m": e.name, "i": cid})
                    embedded += len(batch)
            if embedded:
                _vectors.clear()
        return {"documents_rechunked": changed, "passages_embedded": embedded, **embedding_status()}


def _fts_ready() -> bool:
    if engine.dialect.name != "sqlite":
        return False
    try:
        with engine.connect() as c:
            n_fts = c.execute(text("SELECT count(*) FROM chunks_fts")).scalar()
            n = c.execute(text("SELECT count(*) FROM chunks")).scalar()
        return n_fts == n
    except Exception:
        return False


def _rebuild_fts() -> None:
    if engine.dialect.name != "sqlite":
        return
    try:
        with engine.begin() as c:
            c.execute(text("DROP TABLE IF EXISTS chunks_fts"))
            c.execute(text("CREATE VIRTUAL TABLE chunks_fts USING fts5(name, body, chunk_id UNINDEXED, "
                           "tokenize='porter unicode61')"))
            c.execute(text("INSERT INTO chunks_fts(name, body, chunk_id) SELECT d.name, c.text, c.id "
                           "FROM chunks c JOIN documents d ON d.id = c.document_id"))
    except Exception:  # an SQLite build without FTS5: the keyword arm is skipped
        pass


def _matrix(e: Embedder) -> tuple[np.ndarray, np.ndarray]:
    if e.name not in _vectors:
        with session_scope() as s:
            rows = s.execute(select(Chunk.id, Chunk.embedding).where(Chunk.embed_model == e.name,
                                                                     Chunk.embedding.is_not(None))).all()
        ids = np.array([r[0] for r in rows], dtype=np.int64)
        mat = (np.vstack([np.frombuffer(r[1], dtype=np.float32) for r in rows]) if rows
               else np.zeros((0, 1), dtype=np.float32))
        _vectors[e.name] = (ids, mat)
    return _vectors[e.name]


# --------------------------------------------------------------------------- #
# Search
# --------------------------------------------------------------------------- #

_STOP = {"the", "and", "for", "what", "which", "did", "does", "about", "with", "from", "their", "this", "that", "say",
         "says", "said", "any", "are", "was", "were", "has", "have", "how", "who", "why", "there", "they", "them",
         "on", "in", "of", "to", "at", "by", "as", "is", "it", "its", "an", "or", "be", "do", "if", "so", "we", "our",
         "out", "up", "off", "into", "over", "than", "then", "when", "where", "can", "could", "would", "should", "will",
         "been", "being", "had", "not", "no", "but", "all", "some", "more", "most", "much", "many", "get", "getting"}


def _terms(q: str) -> list[str]:
    terms = [t for t in re.findall(r"\w+", q.lower()) if len(t) > 1]
    return ([t for t in terms if t not in _STOP] or terms)[:12]


def _fts_query(q: str) -> str:
    return " OR ".join(f'"{t}"*' for t in _terms(q))


def _coverage(terms: list[str], snippet: str, weight: dict[str, float] | None = None) -> float:
    """Share of the question's words the passage matched, each word weighted by how rare it is in the index. One
    shared word out of five is a weak keyword match however well BM25 scores it against the other passages, and
    weaker still when the word is one every document uses ("manager"), so the keyword score is scaled by this."""
    if not terms:
        return 0.0
    hit = {m.lower() for m in re.findall(r"\[\[(.+?)\]\]", snippet)}
    w = weight or {}
    got = sum(w.get(t, 1.0) for t in terms if any(h.startswith(t[:4]) or t.startswith(h[:4]) for h in hit))
    return got / (sum(w.get(t, 1.0) for t in terms) or 1.0)


def _rarity(c, terms: list[str]) -> dict[str, float]:
    """Weight per question word: high when few passages contain it. A word no passage contains is the rarest of all."""
    n = c.execute(text("SELECT count(*) FROM chunks_fts")).scalar() or 1
    out = {}
    for t in terms:
        try:
            df = c.execute(text("SELECT count(*) FROM chunks_fts WHERE chunks_fts MATCH :q"), {"q": f'"{t}"*'}).scalar() or 0
        except Exception:
            df = 0
        out[t] = math.log(1 + n / (df + 1))
    return out


def _period_bounds(start: str | None, end: str | None) -> tuple[date | None, date | None]:
    def one(v, last):
        if not v:
            return None
        m = re.fullmatch(r"(\d{4})-(\d{2})(?:-(\d{2}))?", v.strip())
        if not m:
            return None
        y, mo, d = int(m.group(1)), int(m.group(2)), m.group(3)
        if d:
            return date(y, mo, int(d))
        if not last:
            return date(y, mo, 1)
        return date(y + (mo == 12), mo % 12 + 1, 1).fromordinal(date(y + (mo == 12), mo % 12 + 1, 1).toordinal() - 1)
    return one(start, False), one(end, True)


def candidate_documents(funds: list[str] | None = None, doc_type: str | None = None, start: str | None = None,
                        end: str | None = None) -> tuple[set[int] | None, dict]:
    """Stage 1: the documents a search may look in, from structured metadata. None means no filter was asked for."""
    if not (funds or doc_type or start or end):
        return None, {}
    note: dict = {}
    with session_scope() as s:
        q = select(Document.id).where(Document.status != "superseded")
        if doc_type:
            q = q.where(Document.doc_type == doc_type)
        lo, hi = _period_bounds(start, end)
        if lo:
            q = q.where(Document.as_of_date >= lo)
        if hi:
            q = q.where(Document.as_of_date <= hi)
        ids = set(s.scalars(q))
        if funds:
            from rapidfuzz import fuzz, process
            from rapidfuzz.utils import default_process

            names = dict(s.execute(select(Fund.id, Fund.name)).all())
            want, unmatched = set(), []
            for f in funds:
                hit = process.extractOne(f, names, scorer=fuzz.WRatio, processor=default_process)
                if hit and hit[1] >= 80:
                    want.add(hit[2])
                else:
                    unmatched.append(f)
            by_fact = set(s.scalars(select(Fact.document_id).where(Fact.fund_id.in_(want)).distinct())) if want else set()
            by_signal = set(s.scalars(select(Signal.document_id).where(Signal.fund_id.in_(want)).distinct())) if want else set()
            ids &= by_fact | by_signal
            note = {"funds": sorted(names[i] for i in want), "unmatched_funds": unmatched}
    return ids, note


def _keyword_arm(query: str, allowed: set[int] | None, depth: int) -> list[tuple[int, float, str]]:
    """(chunk id, keyword score 0..1, snippet), best first."""
    expr = _fts_query(query)
    if not expr or engine.dialect.name != "sqlite":
        return []
    try:
        with engine.connect() as c:
            rows = c.execute(text(
                "SELECT f.chunk_id, -bm25(chunks_fts, 2.0, 1.0), snippet(chunks_fts, 1, '[[', ']]', ' … ', 40), c.document_id, "
                "highlight(chunks_fts, 0, '[[', ']]') || ' ' || highlight(chunks_fts, 1, '[[', ']]') "
                "FROM chunks_fts f JOIN chunks c ON c.id = f.chunk_id "
                "WHERE chunks_fts MATCH :q ORDER BY bm25(chunks_fts, 2.0, 1.0) LIMIT :n"),
                {"q": expr, "n": depth * (6 if allowed is not None else 1)}).all()
            terms = _terms(query)
            rarity = _rarity(c, terms)
    except Exception:
        return []
    # Relative BM25 (0..1 against the best passage) x coverage (0..1, absolute), so a lone weak match stays weak.
    rows = [r for r in rows if allowed is None or r[3] in allowed]
    top = max((float(r[1]) for r in rows), default=0.0)
    out = []
    for cid, sc, snip, _doc, marked in rows:
        cov = _coverage(terms, marked, rarity)
        if cov >= MIN_COVERAGE:  # one generic word out of four ("manager") is not a match worth showing
            out.append((int(cid), (float(sc) / top if top > 0 else 0.0) * cov, snip))
    return sorted(out, key=lambda r: -r[1])[:depth]


def _meaning_arm(query: str, allowed_chunks: set[int] | None, depth: int) -> list[tuple[int, float, float]]:
    """(chunk id, cosine, relative score 0..1), best first.

    The relative score runs from the average passage (0) to the best passage (1) for this question. Raw cosines from
    an embedding model sit in a narrow band, so the average is the useful zero, not 0."""
    e = get_embedder()
    if e is None:
        return []
    ids, mat = _matrix(e)
    if not len(ids):
        return []
    sims = mat @ e.embed_query(query)
    if allowed_chunks is not None:
        mask = np.isin(ids, np.fromiter(allowed_chunks, dtype=np.int64, count=len(allowed_chunks)))
        if not mask.any():
            return []
        ids, sims = ids[mask], sims[mask]
    floor, best = float(sims.mean()), float(sims.max())
    rel = np.clip((sims - floor) / max(best - floor, 1e-6), 0, 1)
    top = np.argsort(-sims)[:depth]
    return [(int(ids[i]), float(sims[i]), float(rel[i])) for i in top if sims[i] >= MIN_COSINE]


def search(query: str, limit: int = 8, mode: str = "hybrid", funds: list[str] | None = None, doc_type: str | None = None,
           start: str | None = None, end: str | None = None, per_document: int = 2, passage_chars: int = 0) -> dict:
    """Filter, retrieve two ways, merge. Returns {"results": [...], "mode", "arms", "filter"}.

    mode: "hybrid" (default), "keyword" or "meaning". Each result has the document, page, a snippet, which arms
    matched it (``matched_by``) and, when passage_chars > 0, ``text`` (the passage that matched) and ``passage``
    (the same with the passages before and after it, so the reader has the surrounding sentences)."""
    query = (query or "").strip()
    if not query:
        return {"results": [], "mode": mode, "arms": [], "filter": {}}
    sync_index()
    allowed_docs, note = candidate_documents(funds, doc_type, start, end)
    allowed_chunks = None
    if allowed_docs is not None:
        with session_scope() as s:
            allowed_chunks = set(s.scalars(select(Chunk.id).where(Chunk.document_id.in_(allowed_docs)))) if allowed_docs else set()
        note["documents_searched"] = len(allowed_docs)

    # chunk id -> [keyword score 0..1, meaning score 0..1, cosine, snippet]
    cands: dict[int, list] = {}
    arms = []
    if mode in ("hybrid", "keyword"):
        arms.append("keyword")
        for cid, sc, snip in _keyword_arm(query, allowed_docs, ARM_DEPTH):
            cands[cid] = [sc, 0.0, None, snip]
    if mode in ("hybrid", "meaning") and get_embedder() is not None:
        arms.append("meaning")
        for cid, cos, rel in _meaning_arm(query, allowed_chunks, ARM_DEPTH):
            c = cands.setdefault(cid, [0.0, 0.0, None, None])
            c[1], c[2] = rel, cos
    w = {"keyword": 1.0, "meaning": 0.0}.get(mode, KEYWORD_WEIGHT) if "meaning" in arms else 1.0
    ranked = sorted(((w * c[0] + (1 - w) * c[1], cid) for cid, c in cands.items()), reverse=True)
    ranked = [(sc, cid) for sc, cid in ranked if sc > 0]

    out, per_doc = [], {}
    if ranked:
        with session_scope() as s:
            meta = {r.id: r for r in s.execute(
                select(Chunk.id, Chunk.document_id, Chunk.page, Chunk.seq, Chunk.text, Document.name, Document.doc_type,
                       Document.as_of_date)
                .join(Document, Chunk.document_id == Document.id).where(Chunk.id.in_([cid for _, cid in ranked]))).all()}
            for sc, cid in ranked:
                m = meta.get(cid)
                if m is None or per_doc.get(m.document_id, 0) >= per_document:
                    continue
                per_doc[m.document_id] = per_doc.get(m.document_id, 0) + 1
                k, rel, cos, snip = cands[cid]
                flat = re.sub(r"\s+", " ", m.text).strip()
                by = (["keyword"] if k > 0 else []) + (["meaning"] if rel >= MEANING_TAG else [])
                hit = {"document_id": int(m.document_id), "document": m.name, "page": m.page,
                       "doc_type": m.doc_type, "as_of": m.as_of_date.isoformat() if m.as_of_date else None,
                       "snippet": snip.strip() if snip else flat[:260] + (" …" if len(flat) > 260 else ""),
                       "matched_by": by or ["meaning"], "score": round(sc, 4)}
                if cos is not None:
                    hit["similarity"] = round(cos, 3)
                if passage_chars:
                    near = s.execute(select(Chunk.seq, Chunk.text).where(
                        Chunk.document_id == m.document_id, Chunk.seq.between(m.seq - 1, m.seq + 1)).order_by(Chunk.seq)).all()
                    hit["text"] = m.text.strip()
                    hit["passage"] = "\n\n".join(t.strip() for _, t in near)[:passage_chars]
                out.append(hit)
                if len(out) >= limit:
                    break
    res = {"results": out, "mode": mode if "meaning" in arms or mode == "keyword" else "keyword", "arms": arms, "filter": note}
    if mode != "keyword" and "meaning" not in arms:
        err = embedding_status()["error"]
        res["note"] = "embeddings are not available, so this is a keyword search" + (f" ({err})" if err else "")
    return res
