"""Show a value where it was printed: render the PDF page and highlight the quote on it.

This is display only. Whether a quote is really in the source is decided by the
checks in validate.py, on the document text; here the same quote is located among
the page's words so a person can see it in place.
"""

from __future__ import annotations

import io
import re
from functools import lru_cache

_TOKEN = re.compile(r"[^\W_]+(?:[.,][^\W_]+)*|[%$€£()+\-−]")


def _tokens(text: str) -> list[str]:
    return [t.lower().replace("−", "-") for t in _TOKEN.findall(text or "")]


def locate(words: list[dict], quote: str) -> list[int]:
    """Indexes of the page words that best match the quote, in order. Empty if under half the quote is found."""
    want = _tokens(quote)
    if not want:
        return []
    have = [(i, t) for i, w in enumerate(words) for t in _tokens(w["text"])]
    best: list[int] = []
    starts = [k for k, (_, t) in enumerate(have) if t == want[0]] or [k for k, (_, t) in enumerate(have) if t in want[:3]]
    for k in starts:
        hits, j = [], k
        for t in want:
            # Look a little ahead for each token, so a skipped blank cell or a stray symbol doesn't break the run.
            for step in range(6):
                if j + step < len(have) and have[j + step][1] == t:
                    hits.append(have[j + step][0])
                    j += step + 1
                    break
        if len(hits) > len(best):
            best = hits
    return sorted(set(best)) if len(best) >= max(1, len(want) // 2) else []


@lru_cache(maxsize=64)
def page_png(path: str, page: int, quote: str, printed: str = "", resolution: int = 130, crop: bool = True) -> tuple[bytes, bool] | None:
    """PNG of one PDF page with the quote highlighted and the printed value outlined, plus whether the quote was found.

    With ``crop``, only the band of the page around the quote is returned. None if the page can't be drawn.
    A scanned page has no words to match, so it comes back whole and unhighlighted.
    """
    try:
        import pdfplumber
        from PIL import Image, ImageDraw

        with pdfplumber.open(path) as pdf:
            if not 1 <= page <= len(pdf.pages):
                return None
            pg = pdf.pages[page - 1]
            words = pg.extract_words(keep_blank_chars=False, use_text_flow=False)
            img = pg.to_image(resolution=resolution).original.convert("RGBA")
        scale = resolution / 72
        overlay = Image.new("RGBA", img.size, (0, 0, 0, 0))
        draw = ImageDraw.Draw(overlay)
        idx = locate(words, quote)
        for i in idx:
            w = words[i]
            draw.rectangle([w["x0"] * scale - 2, w["top"] * scale - 2, w["x1"] * scale + 2, w["bottom"] * scale + 2],
                           fill=(255, 221, 51, 110))
        value = set(_tokens(printed)) - {"%", "(", ")", "+", "-", "$"}
        for i in idx:
            w = words[i]
            if value and set(_tokens(w["text"])) & value:
                draw.rectangle([w["x0"] * scale - 3, w["top"] * scale - 3, w["x1"] * scale + 3, w["bottom"] * scale + 3],
                               outline=(220, 38, 38, 255), width=2)
        img = Image.alpha_composite(img, overlay).convert("RGB")
        if crop and idx:
            pad = 70 * scale
            top = max(0, min(words[i]["top"] for i in idx) * scale - pad)
            bottom = min(img.height, max(words[i]["bottom"] for i in idx) * scale + pad)
            img = img.crop((0, int(top), img.width, int(bottom)))
        out = io.BytesIO()
        img.save(out, format="PNG")
        return out.getvalue(), bool(idx)
    except Exception:
        return None
