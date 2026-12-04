from datetime import date

from docintel.validate import Candidate, check_document, check_value

PAGES = ["The Meridian Equity Long/Short Fund lost 1.84% net of fees in August, bringing year-to-date performance to +6.12%."]


def cand(**kw):
    base = dict(fund_name="Meridian", share_class=None, metric="monthly_return", period_end=date(2026, 8, 31),
                value=-0.0184, value_as_printed="1.84%", raw_value=-1.84,
                source_quote="Fund lost 1.84% net of fees in August", page=1)
    base.update(kw)
    return Candidate(**base)


def test_grounded_value_passes_and_sign_from_words_is_noted():
    c = cand()
    check_value(c, PAGES, True, today=date(2026, 12, 3))
    assert c.passed, c.checks
    assert "sign" in c.checks["printed_matches"]["detail"]


def test_hallucinated_quote_fails():
    c = cand(source_quote="The Fund returned 2.10% in August", value_as_printed="2.10%", raw_value=2.10, value=0.021)
    check_value(c, PAGES, True, today=date(2026, 12, 3))
    assert not c.checks["quote_in_source"]["ok"]


def test_number_not_in_quote_fails():
    c = cand(value_as_printed="1.48%", raw_value=-1.48, value=-0.0148)
    check_value(c, PAGES, True, today=date(2026, 12, 3))
    assert not c.checks["number_in_quote"]["ok"]


def test_scanned_documents_always_need_review():
    c = cand()
    check_value(c, PAGES, False, today=date(2026, 12, 3))
    assert not c.passed


def test_implausible_value_fails_range():
    c = cand(value=-1.84)  # forgot to divide by 100
    check_value(c, PAGES, True, today=date(2026, 12, 3))
    assert not c.checks["in_range"]["ok"]


def test_ytd_compounding():
    months = [cand(period_end=date(2026, m, 28 if m == 2 else 30 if m in (4, 6, 9, 11) else 31), value=0.01) for m in range(1, 4)]
    good = cand(metric="ytd_return", period_end=date(2026, 3, 31), value=0.030301)
    bad = cand(metric="ytd_return", period_end=date(2026, 3, 31), value=0.05, fund_name="Other")
    bad_months = [cand(fund_name="Other", period_end=c.period_end, value=0.01) for c in months]
    check_document(months + [good] + bad_months + [bad])
    assert good.checks["ytd_compounding"]["ok"]
    assert not bad.checks["ytd_compounding"]["ok"]


def test_balance_roll_forward():
    d0, d1 = date(2026, 10, 1), date(2026, 10, 31)
    mk = lambda m, v, d: cand(metric=m, value=v, period_end=d)  # noqa: E731
    group = [mk("beginning_balance", 1000.0, d0), mk("contributions", 100.0, d1), mk("net_pnl", 10.0, d1), mk("ending_balance", 1110.0, d1)]
    check_document(group)
    assert group[-1].checks["balance_recon"]["ok"]
    group[-1].value = 1200.0
    check_document(group)
    assert not group[-1].checks["balance_recon"]["ok"]


def test_conflicting_values_in_one_document():
    a, b = cand(value=0.01), cand(value=0.02)
    check_document([a, b])
    assert not a.checks["no_conflict"]["ok"] and not b.checks["no_conflict"]["ok"]


def test_number_followed_by_punctuation_is_found():
    # "0.64," must read as 0.64, not as a decimal-comma 64 (regression: Cobalt Sharpe ratio).
    page = ["Annualised volatility 11.9%, Sharpe ratio 0.64, maximum drawdown (9.8)%."]
    c = cand(fund_name="Cobalt", metric="sharpe_ratio", period_end=date(2026, 10, 31), value=0.64,
             value_as_printed="0.64", raw_value=0.64, source_quote="Sharpe ratio 0.64,")
    check_value(c, page, True, today=date(2026, 12, 3))
    assert c.checks["number_in_quote"]["ok"], c.checks


def test_period_after_document_as_of_fails():
    # A YTD figure misread as a November monthly return in an October factsheet.
    c = cand(period_end=date(2026, 11, 30))
    check_value(c, PAGES, True, today=date(2026, 12, 3), as_of=date(2026, 10, 31))
    assert not c.checks["period_valid"]["ok"]
    assert "as-of" in c.checks["period_valid"]["detail"]

    ok = cand(period_end=date(2026, 8, 31))
    check_value(ok, PAGES, True, today=date(2026, 12, 3), as_of=date(2026, 8, 31))
    assert ok.passed, ok.checks


def test_a_fiscal_year_to_date_is_not_accepted_as_calendar_ytd():
    page = "For the fiscal year to date (our fiscal year begins April 1) the Fund is up 9.06%."
    c = cand(metric="ytd_return", period_end=date(2026, 10, 31), value=0.0906, value_as_printed="9.06%", raw_value=9.06,
             source_quote=page)
    check_value(c, [page], True, today=date(2026, 12, 3))
    assert not c.passed and not c.checks["calendar_ytd"]["ok"]
    assert all(v["ok"] for k, v in c.checks.items() if k != "calendar_ytd")
