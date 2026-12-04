"""Return grids: code finds them and reads the cells; the model only says whose they are."""

import json
import pytest
from datetime import date
from pathlib import Path

from docintel import llm
from docintel.grids import find_grids, grid_candidates
from docintel.llm import CallStats
from docintel.parsing import ParsedDocument, parse
from docintel.schemas import DocumentClassification, DocumentExtraction, ExtractedFund, ExtractedGrid, ExtractedValue

# The layout of a real public factsheet: years newest first, abbreviated and full month names, six years deep.
ROWS = {2025: "-0.21 -0.23 -0.06 0.58 0.24 0.12 -0.81 -1.10 -0.41 0.76 -0.40 0.76 -0.82",
        2024: "0.91 0.72 1.06 0.49 0.86 0.18 0.43 0.20 0.14 0.72 1.03 0.04 6.99",
        2023: "0.33 0.13 0.19 -0.03 0.14 0.08 0.52 0.64 0.91 0.24 0.34 0.75 4.31"}
HEAD = "In % Jan. Feb. March April May June July Aug. Sept. Oct. Nov. Dec. YTD"


def page(table: bool) -> ParsedDocument:
    text = "Returns\n" + HEAD + "\n" + "\n".join(f"{y} {r}" for y, r in ROWS.items()) + "\nAnnualized return 3.80%"
    if table:
        text += "\n\n[Tables on this page, blank cells kept]\n" + " | ".join(HEAD.replace("In %", "In%").split()) + "\n"
        text += "\n".join(" | ".join([str(y), *r.split()]) for y, r in ROWS.items())
    return ParsedDocument(kind="pdf", pages=["cover page", text])


def test_grid_is_found_from_the_table_and_from_plain_text():
    for table in (True, False):
        (g,) = find_grids(page(table))
        assert (g.page, g.cells, sorted(r.year for r in g.rows)) == (2, 36, [2023, 2024, 2025])
        cands = {(c.metric, c.period_end): c for c in grid_candidates(g, "Market Neutral", None, "percent")}
        assert len(cands) == 39  # 36 months and 3 full-year figures
        assert cands[("monthly_return", date(2024, 3, 31))].value == pytest.approx(0.0106)
        assert cands[("monthly_return", date(2025, 8, 31))].value == pytest.approx(-0.011)
        assert cands[("ytd_return", date(2025, 12, 31))].value == pytest.approx(-0.0082)
        assert "2024" in cands[("monthly_return", date(2024, 3, 31))].source_quote


def test_part_years_keep_their_columns():
    table = ("Year | Jan | Feb | Mar | Apr | May | Jun | Jul | Aug | Sep | Oct | Nov | Dec | YTD\n"
             "2025 |  |  |  |  |  |  |  |  |  | 1.10 | (0.40) | 0.30 | 1.00\n"
             "2026 | 0.70 | (1.18) |  |  |  |  |  |  |  |  |  |  | (0.49)")
    (g,) = find_grids(ParsedDocument(kind="pdf", pages=["x\n\n[Tables on this page, blank cells kept]\n" + table]))
    got = {(c.metric, c.period_end): c.value for c in grid_candidates(g, "F", None, "percent")}
    assert got[("monthly_return", date(2025, 10, 31))] == pytest.approx(0.011) and got[("monthly_return", date(2026, 2, 28))] == pytest.approx(-0.0118)
    assert got[("ytd_return", date(2026, 2, 28))] == -0.0049  # dated at the last filled month, not December
    assert ("monthly_return", date(2026, 3, 31)) not in got
    plain = "Year Jan Feb Mar Apr May Jun Jul Aug Sep Oct Nov Dec YTD\n2025 1.10 (0.40) 0.30 1.00\n2026 0.70 (1.18) (0.49)"
    (g,) = find_grids(ParsedDocument(kind="pdf", pages=[plain]))  # first year ends in December, last starts in January
    assert {(c.metric, c.period_end): c.value for c in grid_candidates(g, "F", None, "percent")} == got


def test_ambiguous_layouts_are_left_to_the_model(corpus):
    two_series = ("Year | Jan | Feb | Mar | Apr | May | Jun | Jul | Aug | Sep | Oct | Nov | Dec\n"
                  + "2026 | " + " | ".join(["1.0"] * 12) + "\n2026 | " + " | ".join(["2.0"] * 12))
    assert find_grids(ParsedDocument(kind="pdf", pages=["x\n\n[Tables on this page, blank cells kept]\n" + two_series])) == []
    for name in ("Juniper_HCO_Factsheet_Oct2026.pdf", "Halcyon_COF_ClassI_Track_Record.pdf", "Northbrook_Factsheet_Aug2026_scan.pdf"):
        assert find_grids(parse((corpus / name).read_bytes(), name)) == []  # months down the side; a scan


class GridLLM:
    """Does what the prompt asks: names the grid, lists nothing from inside it."""

    def __init__(self, claim: bool, role: str = "net"):
        self.claim, self.role, self.note = claim, role, ""

    def parse(self, *, model, system, content, output, effort="medium"):
        stats = CallStats(model, 5, 1000, 200)
        if output is DocumentClassification:
            return DocumentClassification(doc_type="fund_factsheet", is_financial=True, reason="factsheet"), stats
        self.note = content[-1]["text"].split("</document>")[-1]
        aum = ExtractedValue(metric="fund_aum", period="2026-10-31", value_as_printed="$1.30bn", value=1.30, unit="currency",
                             scale="billions", source_quote="Fund assets: $1.30bn as at 31 October 2026", page=1)
        grids = [ExtractedGrid(grid_id="G1", role=self.role)] if self.claim else []
        return DocumentExtraction(doc_type="fund_factsheet", as_of_date="2026-10-31", funds=[
            ExtractedFund(fund_name="Northbrook Global Macro Fund", share_class="Class A USD", values=[aum], grids=grids)]), stats


def _ingest(corpus, fake):
    from sqlalchemy import select

    from docintel.db import Fact, session_scope
    from docintel.pipeline import ingest_bytes

    name = "Northbrook_GM_Factsheet_Oct2026.pdf"
    llm.set_client(fake)
    try:
        doc_id = ingest_bytes(source="local", source_id=name, name=name, data=(corpus / name).read_bytes(), mime_type="application/pdf")
    finally:
        llm.set_client(None)
    with session_scope() as s:
        return [(f.metric, f.period_end.isoformat(), round(f.value, 6), f.status, dict(f.checks)) for f in
                s.scalars(select(Fact).where(Fact.document_id == doc_id))]


def test_pipeline_reads_every_grid_cell_in_code_and_matches_ground_truth(db, corpus):
    fake = GridLLM(claim=True)
    facts = _ingest(corpus, fake)
    assert "G1: page 1, years 2025-2026, 22 monthly cells" in fake.note
    truth = json.loads((Path(corpus) / "ground_truth.json").read_text())["documents"]["Northbrook_GM_Factsheet_Oct2026.pdf"]["facts"]
    want = {(t["metric"], t["period_end"]): t["value"] for t in truth if t["metric"] in ("monthly_return", "ytd_return")}
    got = {(m, p): v for m, p, v, status, _ in facts if m in want and status == "accepted" or (m, p) in want}
    assert got == {k: round(v, 6) for k, v in want.items()} and len(want) == 24
    assert all(status == "accepted" for _, _, _, status, _ in facts)


def test_unclaimed_grid_goes_to_review_and_a_gross_grid_is_not_stored(db, corpus):
    facts = _ingest(corpus, GridLLM(claim=False))
    months = [f for f in facts if f[0] == "monthly_return"]
    assert len(months) == 22 and all(f[3] == "needs_review" and not f[4]["grid_assigned"]["ok"] for f in months)


def test_gross_grid_is_recognised_but_not_stored_as_the_funds_returns(db, corpus):
    assert [f[0] for f in _ingest(corpus, GridLLM(claim=True, role="gross"))] == ["fund_aum"]


def test_placeholders_hold_their_column_but_are_not_values():
    text = ("Year Jan Feb Mar Apr May Jun Jul Aug Sep Oct Nov Dec Fund YTD\n"
            "2025 -0.55% -2.90% -1.05% -4.65% -1.78% 2.38% 0.44% 1.47% 5.40% 1.80% 2.73% 3.02% 6.02%\n"
            "2026 6.19% 1.54% -2.26% 1.41% 0.94% -0.81% 0.53% 1.54% 3.24% -0.51% n/a n/a 12.20%")
    (g,) = find_grids(ParsedDocument(kind="pdf", pages=[text]))
    got = {(c.metric, c.period_end): c.value for c in grid_candidates(g, "F", None, "percent")}
    assert got[("monthly_return", date(2026, 10, 31))] == pytest.approx(-0.0051)
    assert ("monthly_return", date(2026, 11, 30)) not in got
    assert got[("ytd_return", date(2026, 10, 31))] == pytest.approx(0.1220)


def test_a_model_value_for_a_month_the_grid_covers_is_not_stored_twice():
    from docintel.extract import extraction_to_candidates

    text = ("Year Jan Feb Mar Apr May Jun Jul Aug Sep Oct Nov Dec Fund YTD\n"
            "2026 6.19% 1.54% -2.26% 1.41% 0.94% -0.81% 0.53% 1.54% 3.24% -0.51% n/a n/a 12.20%")
    grids = find_grids(ParsedDocument(kind="pdf", pages=[text]))
    ytd = ExtractedValue(metric="ytd_return", period="2026-10-30", value_as_printed="12.20%", value=12.20, unit="percent",
                         source_quote="YTD return : 12.20%", page=1)  # dated at the report date, a Friday
    ex = DocumentExtraction(doc_type="fund_factsheet", as_of_date="2026-10-30", funds=[ExtractedFund(
        fund_name="F", values=[ytd], grids=[ExtractedGrid(grid_id=grids[0].grid_id, role="net", unit="percent")])])
    got = [c.period_end for c in extraction_to_candidates(ex, grids) if c.metric == "ytd_return"]
    assert got == [date(2026, 10, 31)]
