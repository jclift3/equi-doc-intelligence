from datetime import date

import pytest

from docintel.normalize import alias_key, parse_number, parse_period, to_canonical


@pytest.mark.parametrize(
    "text,expected",
    [
        ("1.23", 1.23),
        ("(1.23)", -1.23),
        ("(3.98)%", -3.98),
        ("-0.8%", -0.8),
        ("−2.41", -2.41),
        ("+2.30%", 2.30),
        ("1,234.56", 1234.56),
        ("2.345.678,90", 2345678.90),
        ("-0,59 %", -0.59),
        ("0,00", 0.0),
        ("250.000,00", 250000.0),
        ("1,234", 1234.0),
        ("87 bps", 87.0),
        ("$1.30bn", 1.30),
        ("n/a", None),
    ],
)
def test_parse_number(text, expected):
    assert parse_number(text) == expected


def test_units():
    assert to_canonical("monthly_return", 1.23, "percent") == pytest.approx(0.0123)
    assert to_canonical("monthly_return", 87, "bps") == pytest.approx(0.0087)
    assert to_canonical("monthly_return", 0.0123, "decimal_fraction") == pytest.approx(0.0123)
    assert to_canonical("fund_aum", 412.5, "currency", "millions") == pytest.approx(412_500_000)
    assert to_canonical("management_fee_rate", 1.5, "percent") == pytest.approx(0.015)


def test_periods():
    assert parse_period("monthly_return", "2026-02") == date(2026, 2, 28)
    assert parse_period("monthly_return", "31/01/2026", dayfirst=True) == date(2026, 1, 31)
    assert parse_period("monthly_return", "Mar-25") == date(2025, 3, 31)
    assert parse_period("monthly_return", "2026-09-15") == date(2026, 9, 30)  # monthly -> month end
    assert parse_period("beginning_balance", "2026-10-01") == date(2026, 10, 1)  # point stays
    assert parse_period("monthly_return", "2026-13") is None


def test_alias_key_strips_legal_noise():
    assert alias_key("Northbrook Global Macro Fund Ltd - Class A USD") == "northbrook global macro"
    assert alias_key("Northbrook Global Macro Fund") == "northbrook global macro"
    assert alias_key("Larkspur Relative Value Fund LP") == alias_key("Larkspur Relative Value Fund")


def test_resolve_fund_merges_variants_but_not_siblings(db):
    from docintel.db import session_scope
    from docintel.normalize import resolve_fund

    with session_scope() as s:
        a = resolve_fund(s, "Northbrook Global Macro Fund Ltd - Class A USD")
        b = resolve_fund(s, "Northbrook Global Macro Fund")
        c = resolve_fund(s, "Halcyon Credit Opportunities Fund")
        d = resolve_fund(s, "Halcyon Equity Opportunities Fund")
        assert a.id == b.id
        assert c.id != d.id


@pytest.mark.parametrize(
    "a,b,same",
    [
        ("Halcyon Credit Opp. (A)", "Halcyon Credit Opportunities Fund", True),
        ("Meridian L/S", "Meridian Equity Long/Short Fund", True),
        ("Aster Multi-Strat", "Aster Multi-Strategy Fund", True),
        ("Juniper Healthcare Opps", "Juniper Healthcare Opportunities Fund", True),
        ("Larkspur RV", "Larkspur Relative Value Fund", True),
        ("Cobalt Trend", "Cobalt Systematic Trend Program", True),
        ("Northbrook GM Fund", "Northbrook Global Macro Fund", True),
        ("Halcyon Equity Opportunities Fund", "Halcyon Credit Opportunities Fund", False),
        ("Aster Credit Fund", "Aster Multi-Strategy Fund", False),
        ("Juniper Healthcare", "Larkspur Healthcare", False),
    ],
)
def test_names_match(a, b, same):
    from docintel.normalize import names_match

    assert names_match(alias_key(a), alias_key(b)) is same


@pytest.mark.parametrize(
    "raw,clean",
    [
        ("Northbrook Global Macro Fund Ltd - Class A USD", "Northbrook Global Macro Fund"),
        ("Larkspur Relative Value Fund LP", "Larkspur Relative Value Fund"),
        ("Halcyon Credit Opp. (A)", "Halcyon Credit Opp."),
        ("Halcyon Credit Opportunities Fund, L.P.", "Halcyon Credit Opportunities Fund"),
        ("Aster Multi-Strategy Fund (Cayman) Ltd", "Aster Multi-Strategy Fund (Cayman)"),
    ],
)
def test_display_name(raw, clean):
    from docintel.normalize import display_name

    assert display_name(raw) == clean


def test_canonical_name_prefers_unabbreviated(db):
    from docintel.db import session_scope
    from docintel.normalize import resolve_fund

    with session_scope() as s:
        f = resolve_fund(s, "Aster Multi-Strat")
        resolve_fund(s, "Aster Multi-Strategy Fund")
        assert f.name == "Aster Multi-Strategy Fund"


def test_pdf_tables_keep_blank_cells(corpus):
    from docintel.parsing import parse

    path = corpus / "Northbrook_GM_Factsheet_Oct2026.pdf"
    doc = parse(path.read_bytes(), path.name, "application/pdf")
    row = next(line for line in doc.pages[0].splitlines() if line.startswith("2026 |"))
    cells = [c.strip() for c in row.split("|")]
    assert cells[11:14] == ["", "", "(3.02)"]  # Nov and Dec blank, YTD in its own column


def test_numbered_sibling_funds_stay_apart():
    from docintel.normalize import alias_key, names_match

    one, two = alias_key("Larkspur Relative Value Fund, L.P."), alias_key("Larkspur Relative Value Fund II, L.P.")
    assert not names_match(one, two)
    assert not names_match(alias_key("Larkspur RV"), two)
    assert names_match(alias_key("Larkspur RV II"), two)
    assert names_match(alias_key("Larkspur Relative Value Fund LP"), one)
    assert not names_match(alias_key("Fund Two 2"), alias_key("Fund Two"))


def test_share_class_labels_collapse_to_one_form():
    from docintel.normalize import canonical_share_class

    assert canonical_share_class("Class I (Institutional)") == canonical_share_class("class i") == "Class I"
    assert canonical_share_class("Class A USD") == "Class A USD"
    assert canonical_share_class("  ") is None


def test_flows_are_stored_as_sizes():
    from docintel.normalize import to_canonical

    assert to_canonical("withdrawals", -250.0, "units", "thousands") == 250_000.0
    assert to_canonical("net_pnl", -230.2, "units", "thousands") == -230_200.0
