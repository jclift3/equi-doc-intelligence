"""The deterministic half of CSV ingestion: given a correct mapping, every cell must land exactly."""

import json

import pytest

from docintel.extract import MappingError, apply_csv_mapping
from docintel.normalize import alias_key, names_match
from docintel.parsing import parse
from docintel.schemas import ColumnMetric, CsvMapping
from docintel.validate import check_document, check_value

MAPPINGS = {
    "admin_returns_export.csv": CsvMapping(
        layout="long", fund_column="fund_name", date_column="as_of_date",
        metric_columns=[ColumnMetric(column="net_return", metric="monthly_return", unit="decimal_fraction"),
                        ColumnMetric(column="aum_usd", metric="fund_aum", unit="currency")],
        currency="USD",
    ),
    "peer_monthly_returns_2026.csv": CsvMapping(
        layout="wide_funds_as_columns", date_column="Month", dayfirst=True,
        wide_metric="monthly_return", wide_unit="percent",
    ),
    "manager_summary_2025.csv": CsvMapping(
        layout="wide_months_as_columns", fund_column="Fund", wide_metric="monthly_return",
        wide_unit="percent", ignored_columns=["2025"],
    ),
}


def _canon(name, funds):
    hits = [f for f in funds if names_match(alias_key(name), alias_key(f))]
    return hits[0] if len(hits) == 1 else name


@pytest.mark.parametrize("fname", list(MAPPINGS))
def test_mapping_reproduces_ground_truth(corpus, fname):
    gt = json.loads((corpus / "ground_truth.json").read_text())
    parsed = parse((corpus / fname).read_bytes(), fname)
    cands = apply_csv_mapping(MAPPINGS[fname], parsed.table)
    for c in cands:
        check_value(c, [], True)
    check_document(cands)
    got = {(_canon(c.fund_name, gt["funds"]), c.metric, c.period_end.isoformat(), round(c.value, 8)) for c in cands}
    want = {(f["fund"], f["metric"], f["period_end"], round(f["value"], 8)) for f in gt["documents"][fname]["facts"]}
    assert got == want
    assert all(c.passed for c in cands)


def test_unmapped_ytd_column_is_caught_by_validation(corpus):
    """If the model maps the full-year column as a month, the conflict check flags it."""
    fname = "manager_summary_2025.csv"
    parsed = parse((corpus / fname).read_bytes(), fname)
    bad = MAPPINGS[fname].model_copy(update={"ignored_columns": []})
    cands = apply_csv_mapping(bad, parsed.table)
    for c in cands:
        check_value(c, [], True)
    check_document(cands)
    assert any(not c.passed for c in cands)


def test_mapping_with_invented_column_is_rejected(corpus):
    fname = "admin_returns_export.csv"
    parsed = parse((corpus / fname).read_bytes(), fname)
    bad = MAPPINGS[fname].model_copy(update={"fund_column": "Fund Name"})
    with pytest.raises(MappingError):
        apply_csv_mapping(bad, parsed.table)


def test_mapping_that_drops_most_numbers_is_rejected():
    import pandas as pd
    import pytest

    from docintel.extract import MappingError, apply_csv_mapping, check_coverage
    from docintel.schemas import CsvMapping

    df = pd.DataFrame({"Month": ["31/01/2026", "28/02/2026"], "Fund A": ["1.00%", "2.00%"], "Fund B": ["0.50%", "0.10%"]})
    lazy = CsvMapping(layout="wide_funds_as_columns", date_column="Month", dayfirst=True, metric_columns=[],
                      wide_metric="monthly_return", wide_unit="percent", ignored_columns=["Fund A", "Fund B"])
    with pytest.raises(MappingError):
        check_coverage(lazy, df, apply_csv_mapping(lazy, df))
    good = lazy.model_copy(update={"ignored_columns": []})
    check_coverage(good, df, apply_csv_mapping(good, df))
