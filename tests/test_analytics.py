"""Derived metrics: hand-checkable numbers, common windows, and the reported-vs-computed check."""

import math
from datetime import date

import pandas as pd
import pytest

from docintel import analytics as an


def _r(values, start="2025-01"):
    return pd.Series(values, index=pd.period_range(start, periods=len(values), freq="M"))


def test_stats_match_hand_computation():
    r = _r([0.02, -0.01, 0.03, -0.02, 0.01, 0.00])
    st = an.stats(r)
    wealth = 1.02 * 0.99 * 1.03 * 0.98 * 1.01 * 1.00
    assert st["cumulative_return"] == pytest.approx(wealth - 1)
    assert st["annualized_return"] == pytest.approx(wealth ** 2 - 1)
    mean = sum(r) / 6
    sd = math.sqrt(sum((x - mean) ** 2 for x in r) / 5)
    assert st["annualized_volatility"] == pytest.approx(sd * math.sqrt(12))
    assert st["sharpe_ratio"] == pytest.approx(mean * 12 / (sd * math.sqrt(12)))
    down = math.sqrt((0.01 ** 2 + 0.02 ** 2) / 6) * math.sqrt(12)
    assert st["sortino_ratio"] == pytest.approx(mean * 12 / down)
    # Peak after month 1 is 1.02; trough after month 2 is 1.02 * 0.99; the deepest fall is month 4.
    peak = 1.02 * 0.99 * 1.03
    assert st["max_drawdown"] == pytest.approx(0.98 - 1)
    assert peak > 1.02
    assert st["worst_month"] == -0.02 and st["best_month"] == 0.03
    assert st["pct_positive_months"] == pytest.approx(3 / 6)


def test_drawdown_counts_a_loss_in_the_first_month():
    assert an.stats(_r([-0.05, 0.01]))["max_drawdown"] == pytest.approx(-0.05)


def test_short_series_gets_no_annualized_statistics():
    st = an.stats(_r([0.01, 0.02, 0.03]))
    assert "annualized_return" not in st and "sharpe_ratio" not in st
    assert st["cumulative_return"] == pytest.approx(1.01 * 1.02 * 1.03 - 1)


def test_gaps_and_common_window():
    a = _r([0.01] * 12, "2025-01")
    b = _r([0.01] * 12, "2025-04")
    sa = an.Series("A", 1, "", a, a * 0)
    sb = an.Series("B", 2, "", b, b * 0)
    assert an.common_window([sa, sb]) == (pd.Period("2025-04", "M"), pd.Period("2025-12", "M"))
    holey = a.drop(pd.Period("2025-06", "M"))
    assert an.gaps(holey) == ["2025-06"]


def _seed(s, fund_returns: dict, reported=None):
    from docintel.db import Document, Fact
    from docintel.normalize import resolve_fund

    doc = Document(source="t", source_id="x", name="x.pdf", mime_type="", content_hash="x", status="processed",
                   as_of_date=date(2026, 12, 31))
    s.add(doc)
    s.flush()
    funds = {}
    for name, (start, vals) in fund_returns.items():
        f = funds[name] = resolve_fund(s, name)
        for p, v in zip(pd.period_range(start, periods=len(vals), freq="M"), vals):
            s.add(Fact(document=doc, fund_id=f.id, metric="monthly_return", period_end=p.end_time.date(), value=v,
                       value_as_printed=str(v), source_quote="q", page=1, status="accepted", checks={}))
    for name, metric, d, v in reported or []:
        s.add(Fact(document=doc, fund_id=funds[name].id, metric=metric, period_end=d, value=v,
                   value_as_printed=str(v), source_quote="q", page=1, status="accepted", checks={}))


def test_compare_funds_uses_one_window_and_excludes_short_histories(db):
    from docintel.db import session_scope
    from docintel.query import tool_compare_funds

    with session_scope() as s:
        _seed(s, {
            "Alpha Fund": ("2025-01", [0.01, 0.02, -0.01, 0.03, 0.00, 0.01, 0.02, -0.02, 0.01, 0.01, 0.00, 0.02]),
            "Beta Fund": ("2025-04", [0.00, 0.01, 0.01, -0.03, 0.02, 0.01, 0.00, 0.01, 0.01]),
            "Gamma Fund II": ("2025-10", [0.05, 0.05, 0.05]),
        })
    r = tool_compare_funds()
    d = r.data
    assert d["window"] == ["2025-04", "2025-12"] and d["months"] == 9
    assert {f["fund"] for f in d["funds"]} == {"Alpha Fund", "Beta Fund"}
    assert d["excluded"][0]["fund"] == "Gamma Fund II"
    alpha = next(f for f in d["funds"] if f["fund"] == "Alpha Fund")
    expected = an.stats(_r([0.03, 0.00, 0.01, 0.02, -0.02, 0.01, 0.01, 0.00, 0.02], "2025-04"))
    assert alpha["sharpe_ratio"] == pytest.approx(expected["sharpe_ratio"], abs=1e-4)
    assert len(r.fact_ids) == 18  # nine months for each compared fund


def test_reported_vs_computed_flags_a_mismatch(db):
    from docintel.db import session_scope
    from docintel.query import tool_reported_vs_computed

    vals = [0.01, -0.02, 0.03, 0.01, -0.01, 0.02, 0.00, 0.01]
    true_dd = an.stats(_r(vals))["max_drawdown"]
    with session_scope() as s:
        _seed(s, {"Alpha Fund": ("2025-01", vals)}, reported=[
            ("Alpha Fund", "max_drawdown", date(2025, 8, 31), true_dd),  # agrees
            ("Alpha Fund", "annualized_volatility", date(2025, 8, 31), 0.30),  # far off
        ])
    checks = {c["metric"]: c for c in tool_reported_vs_computed().data["checks"]}
    assert checks["max_drawdown"]["consistent"]
    assert not checks["annualized_volatility"]["consistent"]
    assert checks["annualized_volatility"]["months_used"] == 8


def test_scorecard_uses_latest_unbroken_run(db):
    from docintel.db import session_scope
    from docintel.query import tool_fund_scorecard

    with session_scope() as s:
        _seed(s, {"Alpha Fund": ("2025-01", [0.01] * 3), "Alpha Fund ": ("2025-05", [0.02] * 7)})
    d = tool_fund_scorecard("Alpha").data
    assert d["window"] == ["2025-05", "2025-11"] and d["months"] == 7
    assert d["gaps_before_window"] == ["2025-04"]


def test_compare_funds_keeps_a_requested_window_and_excludes_funds_that_miss_it(db):
    from docintel.db import session_scope
    from docintel.query import tool_compare_funds

    with session_scope() as s:
        _seed(s, {"Alpha Fund": ("2025-01", [0.01] * 12), "Beta Fund": ("2025-04", [0.01] * 9)})
    d = tool_compare_funds(start="2025-01").data
    assert d["window"] == ["2025-01", "2025-12"]
    assert [f["fund"] for f in d["funds"]] == ["Alpha Fund"]
    assert d["excluded"][0]["missing_months"] == ["2025-01", "2025-02", "2025-03"]


def test_derived_metrics_match_ground_truth_end_to_end(db):
    """Load the eval corpus's ground truth and check every derived statistic the tools report."""
    import json
    from pathlib import Path

    from evals.run_evals import score_derived, seed_truth

    gt = json.loads((Path(__file__).parent.parent / "evals" / "corpus" / "ground_truth.json").read_text())
    seed_truth(gt)
    d = score_derived(gt)["summary"]
    assert d["checks"] > 100 and d["correct"] == d["checks"]
    assert d["funds_missing_from_compare"] == []


def test_cite_strings_list_only_contiguous_runs_and_parse_back():
    from docintel.query import cite, cited_ids

    ids = [15, 16, 17, 24, 262, 263, 300]
    s = cite(ids)
    assert s == "[F15-F17, F24, F262-F263, F300]"
    assert cited_ids(f"computed {s}, reported [F26]") == set(ids) | {26}
