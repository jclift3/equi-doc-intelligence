"""Choose the passage size, the embedding model and the merge rule by measurement, not taste.

    python -m evals.retrieval_tune [--models local:BAAI/bge-small-en-v1.5,local:BAAI/bge-base-en-v1.5]

For each (passage size, model, document-name header on or off) the corpora are chunked and embedded once, then every
merge rule is scored on the tuning questions (CASES) and, separately, on the held-out ones (HOLDOUT). Prints one row
per combination: found first for exact / paraphrase questions, top 3, MRR. No chat model is called.

Merge rules:
- rrf            reciprocal rank fusion over everything each arm returns (the first implementation)
- rrf_cut(d)     the same, after each arm drops weak candidates: keyword below half its best BM25 score, meaning
                 more than d below its best cosine
- blend(w)       w x keyword score + (1 - w) x meaning score, each scaled to 0..1 for the question (keyword by its best
                 BM25 score; meaning from the corpus-average cosine up to the best)
"""

from __future__ import annotations

import argparse
import sqlite3
import sys
from pathlib import Path

import numpy as np

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))


def corpus() -> list[tuple[str, str]]:
    from docintel.parsing import parse

    out = []
    for folder in ("corpus", "corpus_narrative"):
        for p in sorted((HERE / folder).iterdir()):
            if p.suffix == ".json" or p.is_dir():
                continue
            d = parse(p.read_bytes(), p.name)
            out.append((p.name, d.full_text or "\n".join(d.ocr_pages or [])))
    return out


def bm25(passages: list[tuple[str, str]], questions: list[str]) -> np.ndarray:
    """(questions, passages) BM25 scores, 0 where the keyword arm does not return the passage."""
    from docintel.retrieve import _fts_query

    c = sqlite3.connect(":memory:")
    c.execute("CREATE VIRTUAL TABLE f USING fts5(name, body, i UNINDEXED, tokenize='porter unicode61')")
    c.executemany("INSERT INTO f VALUES (?, ?, ?)", [(n, t, i) for i, (n, t) in enumerate(passages)])
    out = np.zeros((len(questions), len(passages)), dtype=np.float32)
    for qi, q in enumerate(questions):
        expr = _fts_query(q)
        if expr:
            for i, s in c.execute("SELECT i, -bm25(f, 2.0, 1.0) FROM f WHERE f MATCH ?", (expr,)):
                out[qi, int(i)] = s
    return out


def order(kw: np.ndarray, cos: np.ndarray, rule: str, p: float) -> np.ndarray:
    """Passage indices best first for one question under a merge rule."""
    n = len(kw)
    kr = np.full(n, np.inf)
    cr = np.full(n, np.inf)
    kw_idx = [i for i in np.argsort(-kw) if kw[i] > 0]
    cos_idx = list(np.argsort(-cos))[:40]
    if rule == "keyword":
        return np.array(kw_idx, dtype=int)
    if rule == "meaning":
        return np.array(cos_idx, dtype=int)
    if rule == "rrf_cut":
        kw_idx = [i for i in kw_idx if kw[i] >= 0.5 * kw.max()]
        cos_idx = [i for i in cos_idx if cos[i] >= cos.max() - p]
    if rule in ("rrf", "rrf_cut"):
        for r, i in enumerate(kw_idx[:40], 1):
            kr[i] = r
        for r, i in enumerate(cos_idx, 1):
            cr[i] = r
        s = 1 / (60 + kr) + 1 / (60 + cr)
    else:  # blend
        k = kw / kw.max() if kw.max() > 0 else kw
        floor = cos.mean()
        m = np.clip((cos - floor) / max(cos.max() - floor, 1e-6), 0, 1)
        s = p * k + (1 - p) * m
    idx = np.argsort(-s)
    return np.array([i for i in idx if s[i] > 0], dtype=int)


def main() -> None:
    from docintel import llm, retrieve
    from evals.retrieval_eval import CASES, HOLDOUT, summarize

    ap = argparse.ArgumentParser()
    ap.add_argument("--models", default="local:BAAI/bge-small-en-v1.5,local:BAAI/bge-base-en-v1.5")
    ap.add_argument("--sizes", default="900,450,250")
    a = ap.parse_args()
    docs = corpus()
    rules = [("keyword", 0), ("meaning", 0), ("rrf", 0), ("rrf_cut", 0.03), ("rrf_cut", 0.06), ("rrf_cut", 0.10),
             ("blend", 0.3), ("blend", 0.5), ("blend", 0.7)]
    print("size | model | header | rule | TUNE exact1 para1 top3 mrr | HOLD exact1 para1 top3 mrr | passages")
    for size in [int(x) for x in a.sizes.split(",")]:
        retrieve.CHUNK_CHARS, retrieve.CHUNK_MIN = size, min(200, size // 3)
        passages = [(name, t) for name, body in docs for _, t in retrieve.chunk_text(body)]
        for spec in a.models.split(","):
            e = llm.LocalEmbedder(spec.split(":", 1)[1])
            for header in (True, False):
                mat = e.embed_documents([f"{n}\n{t}" if header else t for n, t in passages])
                cells = {}
                for label, cases in (("tune", CASES), ("hold", HOLDOUT)):
                    kw = bm25(passages, [c[1] for c in cases])
                    cos = np.vstack([mat @ e.embed_query(c[1]) for c in cases])
                    for rule, p in rules:
                        ranks = []
                        for qi, (kind, _q, want, phrase) in enumerate(cases):
                            # One hit per document, like the search itself; rank counts documents.
                            seen, rank, found = [], 0, None
                            for i in order(kw[qi], cos[qi], rule, p):
                                n, t = passages[int(i)]
                                if seen.count(n) >= 2:
                                    continue
                                seen.append(n)
                                rank += 1
                                if n in want and phrase.lower() in t.lower():
                                    found = rank
                                    break
                                if rank >= 5:
                                    break
                            ranks.append((kind, found))
                        ex = summarize([r for k, r in ranks if k == "exact"])
                        pa = summarize([r for k, r in ranks if k == "paraphrase"])
                        al = summarize([r for _, r in ranks])
                        cells[(rule, p, label)] = f"{ex['first']}/{ex['n']} {pa['first']}/{pa['n']} {al['top3']}/{al['n']} {al['mrr']}"
                for rule, p in rules:
                    if header is False and rule == "keyword":
                        continue
                    print(f"{size} | {spec.split('/')[-1]} | {'name' if header else '-'} | {rule}{'' if not p else f'({p})'} | "
                          f"{cells[(rule, p, 'tune')]} | {cells[(rule, p, 'hold')]} | {len(passages)}")


if __name__ == "__main__":
    main()
