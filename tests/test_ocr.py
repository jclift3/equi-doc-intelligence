"""OCR is a second witness for scans: it confirms what the model read, and is never the source of a value."""

from datetime import date

import pytest

from docintel import ocr
from docintel.parsing import parse
from docintel.validate import Candidate, check_value

needs_tesseract = pytest.mark.skipif(ocr.tesseract_path() is None, reason="tesseract not installed")
TODAY = date(2026, 12, 4)


def cand(metric, value, printed, raw, quote, period=date(2026, 9, 30)):
    return Candidate(fund_name="F", share_class=None, metric=metric, period_end=period, value=value, value_as_printed=printed,
                     raw_value=raw, source_quote=quote, page=1)


def checked(c, parsed):
    check_value(c, parsed.pages, parsed.has_text_layer, today=TODAY, ocr_pages=parsed.ocr_pages)
    return c.checks["quote_in_source"]


@needs_tesseract
def test_a_clean_scan_is_confirmed_and_a_made_up_number_is_not(corpus):
    name = "Meridian_Capital_Statement_Sep2026_scan.pdf"
    parsed = parse((corpus / name).read_bytes(), name)
    assert not parsed.has_text_layer and parsed.ocr_pages
    good = cand("contributions", 500000.0, "500,000.00", 500000.0, "Contributions 500,000.00")
    assert checked(good, parsed)["ok"] and good.passed
    made_up = cand("contributions", 900000.0, "900,000.00", 900000.0, "Contributions 900,000.00")
    assert not checked(made_up, parsed)["ok"]  # the line is there, the number is not


@needs_tesseract
def test_a_poor_scan_confirms_only_what_ocr_could_read(corpus):
    name = "Northbrook_Factsheet_Aug2026_scan.pdf"
    parsed = parse((corpus / name).read_bytes(), name)
    d = date(2026, 8, 31)
    assert checked(cand("fund_aum", 1.26e9, "$1.26bn", 1.26, "Fund assets: $1.26bn as at 31 August 2026", d), parsed)["ok"]
    # Tesseract cannot read this grid row at 110 dpi, so the model's (correct) reading stays unconfirmed and goes to review.
    row = "2026 0.70 (1.18) (1.94) (0.30) (2.41) 0.20 4.35 1.52 0.78"
    assert not checked(cand("ytd_return", 0.0078, "0.78", 0.78, row, d), parsed)["ok"]


def test_without_ocr_a_scan_still_goes_to_review():
    c = cand("contributions", 500000.0, "500,000.00", 500000.0, "Contributions 500,000.00")
    check_value(c, [""], False, today=TODAY, ocr_pages=None)
    assert not c.passed and "cannot verify" in c.checks["quote_in_source"]["detail"]


def test_a_fragment_of_a_line_does_not_confirm_a_term():
    c = Candidate(fund_name="F", share_class=None, metric="redemption_frequency", period_end=date(2026, 8, 31), value=0.0,
                  value_as_printed="monthly", raw_value=None, source_quote="Dealing Monthly, 30 days' notice", page=1,
                  text_value="monthly")
    check_value(c, [""], False, today=TODAY, ocr_pages=["Monthly\nIndex MTD YTD"])
    assert not c.checks["quote_in_source"]["ok"]
