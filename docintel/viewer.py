"""Open a document at the line something rests on: its pages, and where each checked passage sits on them.

Display only, like highlight.py: nothing here decides whether a quote is in the source. It places the quotes that
already passed (or were held by) the checks, so a person can go from any object to the page and read around it.
"""

from __future__ import annotations

import re
from functools import lru_cache
from pathlib import Path

from sqlalchemy import select
from sqlalchemy.orm import Session

from . import db, ontology
from .highlight import locate
from .parsing import split_pages
from .taxonomy import NOT_MENTIONED


def _is_pdf(d: db.Document) -> bool:
    return bool(d.raw_bytes_path and d.name.lower().endswith(".pdf") and Path(d.raw_bytes_path).exists())


def _is_table(d: db.Document) -> bool:
    return d.name.lower().endswith(".csv")


def passages(s: Session, d: db.Document) -> list[dict]:
    """Every line of this document that a statement, a mention of a person or a reported value rests on."""
    out = []

    def add(type_name, obj, quote, page):
        if quote:
            # A table's "page" is its row; the table itself is one page.
            row = page if _is_table(d) else None
            out.append({**ontology.ref(type_name, obj), "key": f"{type_name}:{obj.id}", "quote": quote,
                        "page": 1 if row else page, "row": row})

    for g in d.signals:
        if g.status == "rejected" or g.answer == NOT_MENTIONED:
            continue
        # "keyword" passages are related mentions found by code, not what the answer rests on.
        support = [e for e in g.evidence or [] if e.get("source") != "keyword" and e.get("quote")]
        for e in support or [{"quote": g.quote, "page": g.page}]:
            add("Statement", g, e["quote"], e.get("page") or g.page)
    for m in s.scalars(select(db.PersonLink).where(db.PersonLink.document_id == d.id, db.PersonLink.status == "accepted")):
        add("PersonMention", m, m.quote, m.page)
    for f in d.facts:
        if f.status != "rejected":
            add("ReportedValue", f, f.source_quote, f.page)
    return out


def view(s: Session, d: db.Document) -> dict:
    pdf = _is_pdf(d)
    return {"id": d.id, "name": d.name, "doc_type": d.doc_type, "as_of": d.as_of_date, "status": d.status,
            "kind": "pages" if pdf else "text", "pages": (d.page_count if pdf else len(split_pages(d.text or ""))) or 1,
            "text_layer": d.has_text_layer, "passages": passages(s, d)}


@lru_cache(maxsize=64)
def _page_words(path: str, page: int) -> tuple[list[dict], float, float]:
    import pdfplumber

    with pdfplumber.open(path) as pdf:
        pg = pdf.pages[page - 1]
        x, y = pg.bbox[:2]
        words = [{"text": w["text"], "x0": w["x0"] - x, "x1": w["x1"] - x, "top": w["top"] - y, "bottom": w["bottom"] - y}
                 for w in pg.extract_words(keep_blank_chars=False, use_text_flow=False)]
        return words, float(pg.width), float(pg.height)


def _boxes(words: list[dict], idx: list[int], w: float, h: float) -> list[list[float]]:
    """One box per printed line of the match, as fractions of the page."""
    lines: list[list[float]] = []
    for i in idx:
        x0, top, x1, bottom = (words[i][k] for k in ("x0", "top", "x1", "bottom"))
        last = lines[-1] if lines else None
        if last and abs(last[1] - top) < (bottom - top) / 2 and x0 >= last[0]:
            last[2], last[3] = max(last[2], x1), max(last[3], bottom)
        else:
            lines.append([x0, top, x1, bottom])
    return [[round(x0 / w, 4), round(top / h, 4), round(x1 / w, 4), round(bottom / h, 4)] for x0, top, x1, bottom in lines]


def _span(text: str, words: list[dict], quote: str, row: int | None) -> list[int] | None:
    """Start and end of a quote in plain text. A table row is found by its number."""
    if row:
        lines = text.split("\n")
        if not 1 <= row <= len(lines):
            return None
        start = sum(len(x) + 1 for x in lines[:row - 1])
        return [start, start + len(lines[row - 1])]
    idx = locate(words, quote)
    return [words[idx[0]]["at"], words[idx[-1]]["end"]] if idx else None


def page(s: Session, d: db.Document, n: int, quote: str = "") -> dict | None:
    """One page: where each passage on it sits, as boxes on the page image or as spans of its text.

    ``quote`` adds one more line to find, for a search hit that no object rests on. A passage that can't be placed
    (a scan has no words to match) comes back with neither, and the app says so rather than guessing."""
    want = [p for p in passages(s, d) if (p["page"] or 1) == n]
    if quote:
        want.append({"key": "search", "quote": quote, "row": None})
    marks, text = [], None
    if _is_pdf(d):
        if not 1 <= n <= (d.page_count or 1):
            return None
        words, w, h = _page_words(d.raw_bytes_path, n)
        marks = [{"key": p["key"], "quote": p["quote"], "boxes": _boxes(words, locate(words, p["quote"]), w, h)} for p in want]
    else:
        pages = split_pages(d.text or "") or [""]
        if not 1 <= n <= len(pages):
            return None
        text = pages[n - 1]
        words = [{"text": m.group(), "at": m.start(), "end": m.end()} for m in re.finditer(r"\S+", text)]
        marks = [{"key": p["key"], "quote": p["quote"], "span": _span(text, words, p["quote"], p["row"])} for p in want]
    return {"page": n, "text": text, "marks": marks}
