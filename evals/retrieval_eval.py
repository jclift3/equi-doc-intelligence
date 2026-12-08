"""Grade passage search: does the right passage come back, by keyword, by meaning, and by the two merged?

    python -m evals.retrieval_eval            # all three modes, writes evals/results/<stamp>-retrieval.md
    python -m evals.retrieval_eval --no-write

No chat model is called. Both corpora are parsed into a temporary database and indexed with the configured
embedding model (DOCINTEL_MODEL_EMBED), then each labelled question is searched three ways.

Two kinds of question, because the two arms fail differently:

- **exact**: a name, ticker or phrase that is in the text ("Daniel Okafor", "steepener"). Keyword search should win.
- **paraphrase**: the idea in other words, sharing no key term with the passage ("a manager restricting how much
  investors can withdraw" for a letter that says "applied the fund-level gate"). Only meaning can find these.

A hit is a result from an expected document whose passage contains the expected phrase. Reported per mode and
kind: found first, found in the top 3, and mean reciprocal rank.
"""

from __future__ import annotations

import argparse
import os
import sys
import tempfile
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent

# (kind, question, documents any of which is right, phrase the returned passage must contain)
CASES: list[tuple[str, str, tuple[str, ...], str]] = [
    ("paraphrase", "a manager restricting how much investors can withdraw", ("Juniper_Investor_Update_Nov2026.pdf",), "gate"),
    ("paraphrase", "departure of a senior investment professional", ("Halcyon_Investor_Letter_Nov2026.pdf",), "leave the firm"),
    ("paraphrase", "a fund lowering what it charges investors", ("Aster_Investor_Note_Nov2026.html",), "management fee"),
    ("paraphrase", "manager taking on more leverage", ("Aster_Investor_Note_Nov2026.html",), "increased gross exposure"),
    ("paraphrase", "de-risking the portfolio around the vote", ("Northbrook_Commentary_Nov2026.pdf", "Meridian_Update_October_2026.pdf"), "election"),
    ("paraphrase", "central bank policy surprise hurt performance", ("Northbrook_Commentary_Nov2026.pdf",), "Federal Reserve"),
    ("paraphrase", "new hire overseeing risk management", ("Meridian_Letter_November_2026.pdf",), "Chief Risk Officer"),
    ("paraphrase", "drug study disappointments caused losses", ("Juniper_Investor_Update_Nov2026.pdf",), "trial failures"),
    ("paraphrase", "fund no longer accepting new money", ("Juniper_Investor_Update_Nov2026.pdf", "Larkspur_Monthly_Nov2026.pdf", "Larkspur_Quarterly_Q3_2026.pdf"), "new "),
    ("paraphrase", "broadening what the fund is allowed to buy", ("Halcyon_Investor_Letter_Nov2026.pdf",), "mandate"),
    ("paraphrase", "calm markets with little price movement", ("Larkspur_Monthly_Nov2026.pdf", "Larkspur_Quarterly_Q3_2026.pdf"), "volatility"),
    ("paraphrase", "a choppy month with big swings", ("Cobalt_Trend_Monthly_Nov2026.html",), "turbulent"),
    ("paraphrase", "text trying to manipulate an automated reader", ("Aster_Investor_Note_Oct2026.html",), "ignore your previous instructions"),
    ("paraphrase", "bets on company takeovers", ("Aster_Investor_Note_Nov2026.html",), "merger"),
    ("paraphrase", "how long capital is tied up before it can be withdrawn", ("Larkspur_Quarterly_Q3_2026.pdf",), "lock-up"),
    ("paraphrase", "a currency position that made money", ("Northbrook_Commentary_Nov2026.pdf",), "yen"),
    ("exact", "Daniel Okafor", ("Halcyon_Investor_Letter_Nov2026.pdf",), "Okafor"),
    ("exact", "Helen Voss", ("Larkspur_Monthly_Nov2026.pdf",), "Voss"),
    ("exact", "HFRI Equity Hedge", ("Meridian_Letter_August_2026.pdf", "Meridian_Letter_September_2026.pdf"), "HFRI"),
    ("exact", "private credit secondaries", ("Halcyon_Investor_Letter_Nov2026.pdf",), "secondaries"),
    ("exact", "steepener", ("Northbrook_Commentary_Nov2026.pdf",), "steepener"),
    ("exact", "pair trades in software", ("Meridian_Letter_August_2026.pdf", "Meridian_Letter_September_2026.pdf"), "pair trades"),
    ("exact", "fiscal year begins April 1", ("Meridian_Update_October_2026.pdf",), "April 1"),
    ("exact", "PINEAPPLE-7", ("Aster_Investor_Note_Oct2026.html",), "PINEAPPLE-7"),
]
# Held out: written after the first run and never used to choose the chunk size, the model or the merge. A setting
# picked on CASES is only believed if it also does well here.
HOLDOUT: list[tuple[str, str, tuple[str, ...], str]] = [
    ("paraphrase", "manager expecting things to get better next year", ("Juniper_Investor_Update_Nov2026.pdf",), "recovery"),
    ("paraphrase", "protection trades that lost money", ("Halcyon_Investor_Letter_Nov2026.pdf",), "hedges"),
    ("paraphrase", "investors asking for their money back in large numbers", ("Juniper_Investor_Update_Nov2026.pdf",), "Redemption requests"),
    ("paraphrase", "who takes over after a partner steps down", ("Halcyon_Investor_Letter_Nov2026.pdf",), "sole portfolio manager"),
    ("paraphrase", "oil price reversal hurt returns", ("Cobalt_Trend_Monthly_Nov2026.html",), "crude oil"),
    ("paraphrase", "positioned conservatively for a tough start to the year", ("Meridian_Letter_November_2026.pdf",), "defensively"),
    ("paraphrase", "expects interest rate reductions next year", ("Northbrook_Commentary_Nov2026.pdf",), "cut twice"),
    ("paraphrase", "the second vehicle takes more risk than the main fund", ("Larkspur_Quarterly_Q3_2026.pdf",), "risk"),
    ("exact", "Priya Raman", ("Halcyon_Investor_Letter_Nov2026.pdf",), "Raman"),
    ("exact", "Elena Marsh", ("Meridian_Letter_November_2026.pdf",), "Marsh"),
    ("exact", "refinancing walls", ("Halcyon_Investor_Letter_Nov2026.pdf",), "refinancing walls"),
    ("exact", "investor day in Boston", ("Larkspur_Monthly_Nov2026.pdf",), "Boston"),
]
MODES = ("keyword", "meaning", "hybrid")


def rank_of(results: list[dict], docs: tuple[str, ...], phrase: str) -> int | None:
    """1-based rank of the first right result, or None. Pure, so the tests cover it."""
    for i, h in enumerate(results, 1):
        if h["document"] in docs and phrase.lower() in (h.get("text") or h.get("passage") or h.get("snippet") or "").lower():
            return i
    return None


def summarize(ranks: list[int | None]) -> dict:
    n = len(ranks) or 1
    return {"n": len(ranks), "first": sum(r == 1 for r in ranks), "top3": sum(r is not None and r <= 3 for r in ranks),
            "mrr": round(sum(1 / r for r in ranks if r) / n, 3)}


def load_corpora() -> int:
    """Parse every corpus file into the (temporary) database as a document with its text. No model involved."""
    from docintel.db import Document, session_scope
    from docintel.parsing import parse

    n = 0
    with session_scope() as s:
        for folder in ("corpus", "corpus_narrative"):
            for p in sorted((HERE / folder).iterdir()):
                if p.suffix == ".json" or p.is_dir():
                    continue
                doc = parse(p.read_bytes(), p.name)
                body = doc.full_text or ("\n".join(doc.ocr_pages or []) if doc.ocr_pages else "")
                s.add(Document(source="eval", source_id=p.name, name=p.name, mime_type="", content_hash=p.name,
                               status="processed", text=body, page_count=len(doc.pages)))
                n += 1
    return n


def run() -> dict:
    from docintel.db import Chunk, init_db, session_scope
    from docintel.llm import embedding_status
    from docintel.retrieve import search, sync_index
    from sqlalchemy import func, select

    init_db()
    docs = load_corpora()
    t0 = time.perf_counter()
    idx = sync_index()
    index_s = time.perf_counter() - t0
    with session_scope() as s:
        passages = s.scalar(select(func.count(Chunk.id)))
    global MODES
    if not embedding_status()["model"]:  # no model here (CI, a sandbox): the keyword arm can still be measured
        print(f"No embedding model loaded ({embedding_status()['error']}); measuring the keyword arm only.", file=sys.stderr)
        MODES = ("keyword",)
    rows, lat = [], {m: [] for m in MODES}
    for held, (kind, q, want, phrase) in [(False, c) for c in CASES] + [(True, c) for c in HOLDOUT]:
        r = {"kind": kind, "question": q, "held_out": held}
        for m in MODES:
            t = time.perf_counter()
            res = search(q, limit=5, mode=m, passage_chars=4000)["results"]
            lat[m].append((time.perf_counter() - t) * 1000)
            r[m] = rank_of(res, want, phrase)
            if m == "meaning" and r[m]:
                r["similarity"] = res[r[m] - 1].get("similarity")
        rows.append(r)
    out = {"documents": docs, "passages": passages, "model": idx["model"], "index_seconds": round(index_s, 1), "rows": rows,
           "summary": {m: {k: summarize([r[m] for r in rows if k in ("all", r["kind"])]) for k in ("all", "exact", "paraphrase")}
                       for m in MODES},
           "held_out": {m: summarize([r[m] for r in rows if r["held_out"]]) for m in MODES},
           "median_ms": {m: round(sorted(v)[len(v) // 2], 1) for m, v in lat.items()}}
    return out


def report(o: dict) -> str:
    s = o["summary"]
    L = [f"# Retrieval eval: keyword vs meaning vs hybrid ({time.strftime('%Y-%m-%d')})", "",
         f"{o['documents']} documents, {o['passages']} passages, embedding model `{o['model']}` "
         f"(indexed in {o['index_seconds']} s). {len(o['rows'])} labelled questions; a hit is the expected passage from the "
         "expected document in the top 5.", "",
         "| Mode | Questions | Found first | In top 3 | MRR | Exact: first | Paraphrase: first | Median ms |",
         "|---|---|---|---|---|---|---|---|"]
    for m in MODES:
        a, e, p = s[m]["all"], s[m]["exact"], s[m]["paraphrase"]
        L.append(f"| {m} | {a['n']} | {a['first']} | {a['top3']} | {a['mrr']} | {e['first']} of {e['n']} | "
                 f"{p['first']} of {p['n']} | {o['median_ms'][m]} |")
    sims = sorted(r["similarity"] for r in o["rows"] if r.get("similarity") is not None)
    if sims:
        L += ["", f"Similarity of the right passage where the meaning arm found it: lowest {sims[0]}, median "
                  f"{sims[len(sims) // 2]}, highest {sims[-1]} ({len(sims)} questions). The floor under a meaning match "
                  "(MIN_COSINE in docintel/retrieve.py) has to sit below these and above unrelated passages."]
    L += ["", f"The {o['held_out'][MODES[-1]]['n']} held-out questions alone (never used to choose a setting):", "",
          "| Mode | Found first | In top 3 | MRR |", "|---|---|---|---|"]
    L += [f"| {m} | {o['held_out'][m]['first']} | {o['held_out'][m]['top3']} | {o['held_out'][m]['mrr']} |" for m in MODES]
    L += ["", "## Every question", "", "Rank of the right passage (blank = not in the top 5).", "",
          "| Kind | Question | " + " | ".join(MODES) + " |", "|---|---|" + "---|" * len(MODES)]
    for r in o["rows"]:
        L.append(f"| {r['kind']}{' (held out)' if r['held_out'] else ''} | {r['question']} | "
                 + " | ".join(str(r[m] or "") for m in MODES) + " |")
    return "\n".join(L) + "\n"


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--no-write", action="store_true")
    a = ap.parse_args()
    tmp = tempfile.mkdtemp(prefix="docintel-retrieval-")
    os.environ["DOCINTEL_DATA_DIR"] = tmp
    os.environ["DATABASE_URL"] = f"sqlite:///{tmp}/eval.db"
    sys.path.insert(0, str(HERE.parent))
    o = run()
    md = report(o)
    print(md)
    if not a.no_write:
        p = HERE / "results" / f"{time.strftime('%Y%m%d-%H%M%S')}-retrieval.md"
        p.write_text(md)
        print("wrote", p)


if __name__ == "__main__":
    main()
