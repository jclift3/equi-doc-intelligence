"""The source highlight finds a quote among a PDF page's words."""

from docintel.highlight import locate, page_png


def words(text):
    return [{"text": t} for t in text.split()]


def test_locate_matches_a_table_row_quoted_with_pipes_and_blank_cells():
    page = words("Year Jan Feb YTD 2025 1.19 0.25 8.52 2026 0.70 (1.18) (3.02) Benchmark 1.12")
    assert locate(page, "2026 | 0.70 | (1.18) | | | (3.02)") == [8, 9, 10, 11]


def test_locate_gives_nothing_when_the_quote_is_not_on_the_page():
    assert locate(words("Dear Partners, the fund returned 1.56% in September"), "Management fee 2.00% and incentive fee 20%") == []


def test_page_png_highlights_a_real_corpus_page(corpus):
    full = page_png(str(corpus / "Northbrook_GM_Factsheet_Oct2026.pdf"), 1, "Dealing Monthly, 60 days' notice", "60", crop=False)
    band = page_png(str(corpus / "Northbrook_GM_Factsheet_Oct2026.pdf"), 1, "Dealing Monthly, 60 days' notice", "60")
    assert full[1] and band[1] and band[0][:4] == b"\x89PNG" and len(band[0]) < len(full[0])
    scan = page_png(str(corpus / "Northbrook_Factsheet_Aug2026_scan.pdf"), 1, "Dealing Monthly, 30 days' notice", "30")
    assert scan is not None and scan[1] is False  # no text layer: the page is shown, nothing is highlighted
    assert page_png(str(corpus / "Northbrook_GM_Factsheet_Oct2026.pdf"), 9, "x") is None
