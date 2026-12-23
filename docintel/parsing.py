"""Deterministic file parsing: bytes in, page-addressable text (or a DataFrame) out.

No LLM here. The text produced is what the LLM reads *and* what every extracted
quote is checked against, so it is the single source of truth for grounding.
"""

from __future__ import annotations

import csv
import io
import re
from dataclasses import dataclass, field
from email import policy
from email.parser import BytesParser

import pandas as pd
import pdfplumber
from bs4 import BeautifulSoup

PAGE_MARKER = "=== Page {n} ==="
MIN_TEXT_CHARS_PER_PAGE = 40  # below this a PDF page is treated as scanned


@dataclass
class ParsedDocument:
    kind: str  # pdf | html | csv | text | unsupported
    pages: list[str] = field(default_factory=list)
    table: pd.DataFrame | None = None
    has_text_layer: bool = True
    title: str | None = None
    ocr_pages: list[str] | None = None  # scans only: Tesseract's independent read, used to confirm, never to extract

    @property
    def full_text(self) -> str:
        return "\n\n".join(PAGE_MARKER.format(n=i + 1) + "\n" + p for i, p in enumerate(self.pages))


def split_pages(text: str) -> list[str]:
    """``full_text`` back into its pages, for a stored document whose file isn't being parsed again."""
    parts = re.split(r"(?:\n\n)?=== Page \d+ ===\n", "\n\n" + text)
    return [p for p in parts[1:]] or ([text] if text else [])


def detect_kind(name: str, mime_type: str) -> str:
    n = name.lower()
    if mime_type == "application/pdf" or n.endswith(".pdf"):
        return "pdf"
    if mime_type in {"text/html", "message/rfc822"} or n.endswith((".html", ".htm", ".eml")):
        return "html"
    if mime_type in {"text/csv", "application/vnd.ms-excel"} or n.endswith(".csv"):
        return "csv"
    if mime_type.startswith("text/") or n.endswith((".txt", ".md")):
        return "text"
    return "unsupported"


def parse(data: bytes, name: str, mime_type: str = "") -> ParsedDocument:
    kind = detect_kind(name, mime_type)
    if kind == "pdf":
        return parse_pdf(data)
    if kind == "html":
        return parse_html(data, is_eml=name.lower().endswith(".eml") or mime_type == "message/rfc822")
    if kind == "csv":
        return parse_csv(data)
    if kind == "text":
        return ParsedDocument(kind="text", pages=[_decode(data)])
    return ParsedDocument(kind="unsupported")


def parse_pdf(data: bytes) -> ParsedDocument:
    pages: list[str] = []
    with pdfplumber.open(io.BytesIO(data)) as pdf:
        for page in pdf.pages:
            text = page.extract_text(layout=False) or ""
            # Plain text collapses blank cells, so a value can slide into the wrong
            # column (a YTD figure read as November). Append each detected table as
            # pipe-delimited rows that keep empty cells, so column positions survive.
            tables = []
            for table in page.extract_tables() or []:
                rows = [" | ".join((cell or "").replace("\n", " ").strip() for cell in row) for row in table]
                if len(rows) > 1:
                    tables.append("\n".join(rows))
            if tables:
                text += "\n\n[Tables on this page, blank cells kept]\n" + "\n\n".join(tables)
            pages.append(text)
    text_chars = sum(len(p.strip()) for p in pages)
    has_text = bool(pages) and text_chars >= MIN_TEXT_CHARS_PER_PAGE * len(pages) / 2
    ocr = None
    if pages and not has_text:
        from .ocr import ocr_pages

        ocr = ocr_pages(data)
    return ParsedDocument(kind="pdf", pages=pages, has_text_layer=has_text, ocr_pages=ocr)


def parse_html(data: bytes, is_eml: bool = False) -> ParsedDocument:
    title = None
    if is_eml:
        msg = BytesParser(policy=policy.default).parsebytes(data)
        title = msg.get("subject")
        body = msg.get_body(preferencelist=("html", "plain"))
        html = body.get_content() if body else ""
    else:
        html = _decode(data)
    soup = BeautifulSoup(html, "html.parser")
    for tag in soup(["script", "style", "head"]):
        if tag.name == "head" and title is None and soup.title:
            title = soup.title.get_text(strip=True)
        tag.decompose()
    # Render tables as pipe-delimited rows so row/column structure survives.
    for table in soup.find_all("table"):
        rows = []
        for tr in table.find_all("tr"):
            cells = [c.get_text(" ", strip=True) for c in tr.find_all(["td", "th"])]
            rows.append(" | ".join(cells))
        table.replace_with("\n" + "\n".join(rows) + "\n")
    text = soup.get_text("\n")
    text = re.sub(r"[ \t\xa0]+", " ", text)
    text = re.sub(r"\n\s*\n+", "\n", text).strip()
    if title:
        text = f"Subject: {title}\n{text}"
    return ParsedDocument(kind="html", pages=[text], title=title)


def parse_csv(data: bytes) -> ParsedDocument:
    raw = _decode(data)
    try:
        dialect = csv.Sniffer().sniff(raw[:4096], delimiters=",;\t|")
        sep = dialect.delimiter
    except csv.Error:
        sep = ","
    df = pd.read_csv(io.StringIO(raw), sep=sep, dtype=str, skip_blank_lines=True)
    df.columns = [str(c).strip() for c in df.columns]
    df = df.dropna(how="all")
    return ParsedDocument(kind="csv", pages=[raw], table=df)


def _decode(data: bytes) -> str:
    for enc in ("utf-8-sig", "cp1252", "latin-1"):
        try:
            return data.decode(enc)
        except UnicodeDecodeError:
            continue
    return data.decode("utf-8", errors="replace")
