"""A second, independent read of scanned pages (Tesseract), used only to confirm what the model read.

A scanned PDF has no text layer, so a quote cannot be checked against the document and every value used to go to
review. OCR gives a second witness. It is never a source of values: on a poor scan it misreads digits ("30 days"
as "20 days"), so a value is confirmed only when the model and the OCR engine, reading the same pixels separately,
agree on the number. Where they disagree, or OCR is not installed, the value goes to review exactly as before.
"""

from __future__ import annotations

import csv
import functools
import hashlib
import io
import shutil
import subprocess
import tempfile
from pathlib import Path

DPI = 300
_FALLBACK_PATHS = ("/opt/homebrew/bin/tesseract", "/usr/local/bin/tesseract", "/usr/bin/tesseract")


def tesseract_path() -> str | None:
    return shutil.which("tesseract") or next((p for p in _FALLBACK_PATHS if Path(p).exists()), None)


def _lines(tsv: str) -> list[str]:
    """Words regrouped into visual lines by vertical position: sparse mode finds table cells but not their rows."""
    words = []
    for r in csv.DictReader(io.StringIO(tsv), delimiter="\t", quoting=csv.QUOTE_NONE):
        try:
            if r["text"].strip() and float(r["conf"]) >= 0:
                words.append((int(r["top"]) + int(r["height"]) / 2, int(r["left"]), int(r["height"]), r["text"].strip()))
        except (KeyError, TypeError, ValueError):
            continue
    words.sort()
    lines: list[tuple[float, list[tuple[int, str]]]] = []
    for cy, left, height, text in words:
        if lines and abs(lines[-1][0] - cy) < height * 0.6:
            lines[-1][1].append((left, text))
        else:
            lines.append((cy, [(left, text)]))
    return [" ".join(t for _, t in sorted(ws)) for _, ws in lines]


GOOD_SCAN_WIDTH_PX = 1500  # about 175 dpi on a letter page
TARGET_WIDTH_PX = 2550  # 300 dpi on a letter page


def _render_scale(page) -> float:
    """Points-to-pixels scale that reproduces the scan's own pixels when the scan is good enough. Resampling a decent
    scan makes Tesseract misread digits (a 200 dpi "500,000.00" came back as "900,000.00" when enlarged); only a
    poor scan gains from being enlarged."""
    import pypdfium2.raw as raw

    best_px, best_scale = 0, 0.0
    for obj in page.get_objects(filter=[raw.FPDF_PAGEOBJ_IMAGE]):
        try:
            px_w, _ = obj.get_px_size()
            left, _, right, _ = obj.get_bounds()
        except Exception:
            continue
        if right > left and px_w > best_px:
            best_px, best_scale = px_w, px_w / (right - left)
    if not best_px:
        return DPI / 72
    return best_scale if best_px >= GOOD_SCAN_WIDTH_PX else best_scale * TARGET_WIDTH_PX / best_px


@functools.lru_cache(maxsize=16)
def _ocr(digest: str, data: bytes) -> tuple[str, ...] | None:
    exe = tesseract_path()
    if not exe:
        return None
    import pypdfium2 as pdfium

    pages = []
    try:
        pdf = pdfium.PdfDocument(data)
        with tempfile.TemporaryDirectory() as tmp:
            for i in range(len(pdf)):
                png = Path(tmp) / f"p{i}.png"
                pdf[i].render(scale=_render_scale(pdf[i])).to_pil().convert("L").save(png)
                lines: list[str] = []
                # Two layouts: "4" reads running text and simple tables, "11" finds the cells of ruled tables.
                # Their lines are pooled: a value is only ever confirmed by agreement with the model's own read.
                for psm in ("4", "11"):
                    out = subprocess.run([exe, str(png), "stdout", "--psm", psm, "tsv"], capture_output=True, text=True, timeout=120)
                    if out.returncode == 0:
                        lines += [l for l in _lines(out.stdout) if l not in lines]
                pages.append("\n".join(lines))
    except Exception:  # OCR is optional: any failure means "no second read", never a crash
        return None
    return tuple(pages)


def ocr_pages(data: bytes) -> list[str] | None:
    """One string per page, or None when Tesseract is not installed or fails."""
    pages = _ocr(hashlib.sha256(data).hexdigest(), data)
    return list(pages) if pages is not None else None
