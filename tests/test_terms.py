"""Fund terms: closed vocabularies, quote-backed categorical values, exact unit conversion, the terms tool."""

from datetime import date

import pytest

from docintel.normalize import format_value, to_canonical
from docintel.validate import Candidate, check_document, check_value

PAGE = ("Both classes: incentive fee 15% over a 5% annual hurdle, with a high-water mark. Quarterly redemptions "
        "on 90 days' notice after a 1-year lock-up. Base currency USD. Strategy: opportunistic credit.")
TODAY = date(2026, 12, 3)


def term(metric, value, quote, **kw):
    base = dict(fund_name="Halcyon", share_class=None, metric=metric, period_end=date(2026, 10, 31), value=0.0,
                text_value=value, value_as_printed=value, raw_value=None, source_quote=quote, page=1)
    base.update(kw)
    return Candidate(**base)


@pytest.mark.parametrize("metric,value,quote", [
    ("redemption_frequency", "quarterly", "Quarterly redemptions on 90 days' notice"),
    ("base_currency", "USD", "Base currency USD."),
    ("high_water_mark", "yes", "incentive fee 15% over a 5% annual hurdle, with a high-water mark"),
    ("strategy", "credit", "Strategy: opportunistic credit."),
])
def test_stated_terms_pass(metric, value, quote):
    c = term(metric, value, quote)
    check_value(c, [PAGE], True, today=TODAY)
    assert c.passed, c.checks


def test_term_outside_the_closed_list_goes_to_review():
    c = term("redemption_frequency", "bi-monthly", "Quarterly redemptions on 90 days' notice")
    check_value(c, [PAGE], True, today=TODAY)
    assert not c.checks["value_allowed"]["ok"]


def test_term_the_quote_does_not_state_goes_to_review():
    c = term("redemption_frequency", "monthly", "Quarterly redemptions on 90 days' notice")
    check_value(c, [PAGE], True, today=TODAY)
    assert not c.checks["term_in_quote"]["ok"]
    hwm = term("high_water_mark", "no", "incentive fee 15% over a 5% annual hurdle, with a high-water mark")
    check_value(hwm, [PAGE], True, today=TODAY)
    assert not hwm.checks["term_in_quote"]["ok"]


def test_two_different_values_for_one_term_conflict():
    a = term("base_currency", "USD", "Base currency USD.")
    b = term("base_currency", "EUR", "Base currency USD.")
    check_document([a, b])
    assert not a.checks["no_conflict"]["ok"] and not b.checks["no_conflict"]["ok"]


def test_durations_convert_only_when_exact():
    assert to_canonical("lockup_months", 1, "years") == 12
    assert to_canonical("lockup_months", 18, "months") == 18
    assert to_canonical("redemption_notice_days", 90, "days") == 90
    assert to_canonical("redemption_notice_days", 3, "months") is None  # 3 months is not a fixed number of days
    c = Candidate(fund_name="X", share_class=None, metric="redemption_notice_days", period_end=date(2026, 10, 31),
                  value=None, value_as_printed="3", raw_value=3, source_quote="3 months' notice", page=1)
    check_value(c, ["Redemptions on 3 months' notice."], True, today=TODAY)
    assert not c.passed and "no exact conversion" in c.checks["in_range"]["detail"]
    assert format_value("lockup_months", 24) == "24 months"
    assert format_value("strategy", 0.0, "global_macro") == "global macro"


def test_fund_terms_tool_inherits_fund_wide_terms_and_estimates_liquidity(db):
    from docintel.db import Document, Fact, session_scope
    from docintel.normalize import resolve_fund
    from docintel.query import tool_fund_terms

    with session_scope() as s:
        doc = Document(source="t", source_id="t", name="t.pdf", mime_type="", content_hash="t", status="processed",
                       as_of_date=date(2026, 10, 31))
        s.add(doc)
        s.flush()
        f = resolve_fund(s, "Halcyon Credit Opportunities Fund")
        d = date(2026, 10, 31)
        for cls, metric, value, text in [
            ("Class A", "management_fee_rate", 0.0175, None), ("Class I", "management_fee_rate", 0.0125, None),
            (None, "redemption_frequency", 0.0, "quarterly"), (None, "redemption_notice_days", 90, None),
            (None, "lockup_months", 12, None),
        ]:
            s.add(Fact(document=doc, fund_id=f.id, share_class=cls, metric=metric, period_end=d, value=value, text_value=text,
                       value_as_printed=str(text or value), source_quote="q", page=1, status="accepted", checks={}))
    r = tool_fund_terms()
    rows = {e["share_class"]: e for e in r.data["funds"]}
    assert set(rows) == {"Class A", "Class I"}
    assert rows["Class I"]["terms"]["management_fee_rate"]["display"] == "1.25%"
    assert rows["Class I"]["terms"]["redemption_frequency"]["applies_to"] == "whole fund"
    liq = rows["Class A"]["liquidity"]
    assert liq["max_days_from_request_to_dealing_date"] == 90 + 91 and liq["after_lockup_of_months"] == 12
    assert len(r.fact_ids) == 8  # 4 terms per class, fund-wide ones listed under each class
    assert r.data["funds_with_a_stated_lockup"] == {"count": 1, "funds": ["Halcyon Credit Opportunities Fund"]}  # two classes, one fund


def test_terms_ground_truth_round_trips_through_scoring(db):
    """Seed ground truth as if it were extracted; terms must score perfectly."""
    import json
    from pathlib import Path

    from evals.run_evals import score_extraction, seed_truth

    gt = json.loads((Path(__file__).parent.parent / "evals" / "corpus" / "ground_truth.json").read_text())
    seed_truth(gt)
    t = score_extraction(gt)["summary"]["terms"]
    assert t["truth"] > 50 and t["precision"] == 1.0 and t["recall"] == 1.0


def test_grader_rejects_a_wrong_count_of_listed_funds():
    from evals.run_evals import grade

    g = {"text_all": ["halcyon", "juniper", "larkspur", "fund ii"], "count": 3}
    names = "Halcyon Credit, Juniper Healthcare and Larkspur Relative Value Fund II."
    assert grade(g, f"Three funds have a lock-up: {names}")
    assert grade(g, f"Of the eight funds, these have a lock-up: {names}")
    assert not grade(g, f"Four funds have a stated lock-up: {names}")


def test_grader_accepts_a_refusal_however_it_is_worded():
    from evals.run_evals import grade

    g = {"missing": True}
    assert grade(g, "Aster’s beta to the S&P 500 isn’t available: the table holds no S&P 500 return series.")
    assert not grade(g, "Aster's beta to the S&P 500 is 0.42.")
