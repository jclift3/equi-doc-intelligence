"""Deterministic normalization: numbers, units, periods and fund identity."""

from __future__ import annotations

import calendar
import re
from datetime import date, datetime

import pandas as pd
from sqlalchemy import select
from sqlalchemy.orm import Session

from .db import Fund, FundAlias
from .schemas import METRICS, MetricKind, PeriodType

# --------------------------------------------------------------------------- #
# Numbers
# --------------------------------------------------------------------------- #

_NUM_RE = re.compile(r"[-+−–]?\(?\s*[-+−–]?\d[\d.,'\s]*\)?")


def parse_number(text: str) -> float | None:
    """Parse a number as printed in a financial document.

    Handles accounting negatives "(1.23)", unicode minus, thousands separators in
    either convention ("1,234.56" and "1.234,56"), and trailing units ("%", "bps").
    Returns None if no number is present.
    """
    if text is None:
        return None
    s = str(text).strip()
    m = _NUM_RE.search(s)
    if not m:
        return None
    token = m.group(0).strip()
    negative = token.startswith(("-", "−", "–")) or ("(" in token and ")" in token)
    # Also catch "(1.23)%": the closing paren may follow the match.
    if not negative and s.startswith("(") and ")" in s:
        negative = True
    digits = re.sub(r"[^\d.,]", "", token)
    if not digits:
        return None
    if "," in digits and "." in digits:
        # Whichever separator comes last is the decimal mark.
        if digits.rfind(",") > digits.rfind("."):
            digits = digits.replace(".", "").replace(",", ".")
        else:
            digits = digits.replace(",", "")
    elif "," in digits:
        head, _, tail = digits.rpartition(",")
        # "1,234" is thousands; "1,23" or "0,5" is a decimal comma.
        if len(tail) == 3 and digits.count(",") >= 1 and head and not head.startswith("0"):
            digits = digits.replace(",", "")
        else:
            digits = digits.replace(",", ".")
    elif digits.count(".") > 1:
        digits = digits.replace(".", "")  # "1.234.567" thousands dots
    try:
        value = float(digits)
    except ValueError:
        return None
    return -value if negative else value


_FLOWS = {"contributions", "withdrawals"}
_SCALE = {"units": 1.0, "thousands": 1e3, "millions": 1e6, "billions": 1e9}


_DURATION = {  # (metric, unit) -> multiplier. Anything else (e.g. notice given in months) has no exact
    # conversion, so it returns None and the value goes to review instead of being guessed.
    ("lockup_months", "months"): 1.0, ("lockup_months", "years"): 12.0,
    ("redemption_notice_days", "days"): 1.0,
}


def to_canonical(metric: str, value: float, unit: str, scale: str = "units") -> float | None:
    """Convert a value in the document's unit into the stored representation."""
    kind = METRICS[metric].kind
    if kind == MetricKind.DURATION:
        mult = _DURATION.get((metric, unit))
        return None if mult is None else value * mult
    if kind in (MetricKind.RETURN, MetricKind.RATE):
        if unit == "percent":
            return value / 100.0
        if unit == "bps":
            return value / 10_000.0
        return value  # decimal_fraction
    if kind in (MetricKind.AMOUNT, MetricKind.PRICE):
        if metric in _FLOWS:
            value = abs(value)  # "(250.0)" withdrawals: the metric carries the direction, the value is a size
        return value * _SCALE.get(scale or "units", 1.0)
    return value


def format_value(metric: str, value: float, text: str | None = None) -> str:
    kind = METRICS[metric].kind
    if kind == MetricKind.TEXT:
        return (text or "").replace("_", " ")
    if kind == MetricKind.DURATION:
        return f"{value:g} " + ("months" if metric == "lockup_months" else "days")
    if kind in (MetricKind.RETURN, MetricKind.RATE):
        signed = kind == MetricKind.RETURN and metric != "annualized_volatility"
        return f"{value * 100:+.2f}%" if signed else f"{value * 100:.2f}%"
    if kind == MetricKind.AMOUNT:
        return f"{value:,.0f}"
    return f"{value:,.4g}"


def parse_entered(metric: str, text: str) -> float:
    """A correction typed by a person, in the form the app shows it ("1.5%", "-0.85%", "25 bps", "4,032,100",
    "60 days"), turned into the stored form. A return or rate typed without a unit is read as a percentage,
    because that is how the app displays it: "1.5" means 1.5%, never 150%."""
    kind = METRICS[metric].kind
    t = (text or "").strip().replace(",", "").replace("\u2212", "-")
    neg = t.startswith("(") and ")" in t  # (0.85)% is how statements print a loss
    m = re.search(r"[-+]?\d*\.?\d+", t)
    if not m:
        raise ValueError(f"no number in {text!r}")
    v = float(m.group()) * (-1 if neg else 1)
    if kind in (MetricKind.RETURN, MetricKind.RATE):
        low = t.lower()
        v = v / 10_000 if "bp" in low else v / 100
    return v


_CLASS_RE = re.compile(r"\bclass\s+([a-z0-9]{1,4})\b(?:\s+(usd|eur|gbp|chf|jpy)\b)?", re.IGNORECASE)


def canonical_share_class(raw: str | None) -> str | None:
    """'Class I (Institutional)', 'class i', 'CLASS I SHARES' -> 'Class I'. Anything else is kept as written."""
    if not raw or not str(raw).strip():
        return None
    m = _CLASS_RE.search(str(raw))
    if not m:
        return str(raw).strip()
    return f"Class {m.group(1).upper()}" + (f" {m.group(2).upper()}" if m.group(2) else "")


# --------------------------------------------------------------------------- #
# Periods
# --------------------------------------------------------------------------- #


def month_end(year: int, month: int) -> date:
    return date(year, month, calendar.monthrange(year, month)[1])


def parse_period(metric: str, period: str, dayfirst: bool = False) -> date | None:
    """Map an LLM- or CSV-supplied period string to the stored period_end date."""
    if not period:
        return None
    period = str(period).strip()
    m = re.fullmatch(r"(\d{4})-(\d{1,2})", period)
    if m:
        y, mo = int(m.group(1)), int(m.group(2))
        if not 1 <= mo <= 12:
            return None
        return month_end(y, mo)
    for fmt in ("%b-%y", "%b %y", "%b-%Y", "%b %Y", "%B %Y", "%B-%Y", "%m/%Y", "%Y/%m", "%Y%m"):
        try:
            d = datetime.strptime(period, fmt).date()
        except ValueError:
            continue
        return month_end(d.year, d.month)
    try:
        ts = pd.to_datetime(period, dayfirst=dayfirst, errors="raise")
    except (ValueError, TypeError, OverflowError):
        return None
    d = ts.date()
    if METRICS[metric].period_type == PeriodType.MONTH:
        return month_end(d.year, d.month)
    return d


# --------------------------------------------------------------------------- #
# Fund identity
# --------------------------------------------------------------------------- #

_NOISE = re.compile(
    r"\b(the|fund|funds|lp|l\.p\.|ltd|limited|llc|inc|plc|offshore|onshore|master|feeder|"
    r"program|programme|portfolio|class\s+[a-z0-9]+|series\s+[a-z0-9]+|usd|eur|gbp|"
    r"spc|sicav|icav|cayman|delaware)\b",
    re.IGNORECASE,
)


def alias_key(name: str) -> str:
    s = name.lower().replace("&", " and ").replace("/", " ")
    s = _NOISE.sub(" ", s)
    s = re.sub(r"[^a-z0-9 ]+", " ", s)
    s = " ".join(t for t in s.split() if len(t) > 1 or t.isdigit())  # drop stray share-class letters like "(A)"
    return s.strip()


def _is_subsequence(short: str, long: str) -> bool:
    it = iter(long)
    return all(ch in it for ch in short)


def _token_covered(tok: str, others: list[str]) -> bool:
    """Does a token from the shorter name appear in the longer one (exactly or as an abbreviation)?"""
    for i, o in enumerate(others):
        if tok == o:
            return True
        if len(tok) >= 3 and tok[0] == o[0] and (o.startswith(tok) or _is_subsequence(tok, o)):
            return True  # "opp" / "opps" -> "opportunities", "strat" -> "strategy"
        # initials of consecutive tokens: "rv" -> "relative value", "gm" -> "global macro"
        if 2 <= len(tok) <= 4 and "".join(x[0] for x in others[i : i + len(tok)]) == tok:
            return True
    return False


_SEQUENCE = {"ii", "iii", "iv", "v", "vi", "vii", "viii", "ix", "x", "2", "3", "4", "5", "6", "7", "8", "9", "10"}


def names_match(a: str, b: str) -> bool:
    """Token-level match on normalized names.

    Same fund only if every token of the shorter name is covered by the longer one
    and the first (house-name) token is identical. Character-level similarity is
    deliberately avoided: "Halcyon Credit Opportunities" and "Halcyon Equity
    Opportunities" are 89% similar as strings but are different funds.
    """
    ta, tb = a.split(), b.split()
    if not ta or not tb or ta[0] != tb[0]:
        return False
    # "Fund" and "Fund II" are siblings, not abbreviations of each other.
    if {t for t in ta if t in _SEQUENCE} != {t for t in tb if t in _SEQUENCE}:
        return False
    def covers(short: list[str], long: list[str]) -> bool:
        return all(_token_covered(t, long) for t in short[1:])

    if len(ta) == len(tb):  # either may be the abbreviated one
        return covers(ta, tb) or covers(tb, ta)
    return covers(ta, tb) if len(ta) < len(tb) else covers(tb, ta)


def resolve_fund(session: Session, raw_name: str, **attrs) -> Fund:
    """Find or create the canonical fund for a raw name.

    1. Exact alias hit (includes reviewer-confirmed merges).
    2. Token-level match against known funds, accepted only if exactly one fund matches.
    3. Otherwise a new fund. A false split is cheap to merge in review;
       a false merge silently corrupts data, so ambiguity creates a new fund.
    """
    key = alias_key(raw_name) or raw_name.lower().strip()
    alias = session.scalar(select(FundAlias).where(FundAlias.alias_key == key))
    if alias:
        return _fill(alias.fund, attrs)

    candidates = {a.fund_id for a in session.scalars(select(FundAlias)) if names_match(key, a.alias_key)}
    fund = session.get(Fund, candidates.pop()) if len(candidates) == 1 else None
    if fund is None:
        fund = session.scalar(select(Fund).where(Fund.name == display_name(raw_name)))
    if fund is None:
        fund = Fund(name=display_name(raw_name))
        session.add(fund)
        session.flush()
    session.add(FundAlias(alias_key=key, raw_name=raw_name.strip(), fund_id=fund.id))
    _maybe_rename(session, fund, raw_name.strip(), key)
    session.flush()
    return _fill(fund, attrs)


_DISPLAY_NOISE = re.compile(
    r"(\s*[-–,]\s*class\b.*$)|(\s*\((?:[a-z]|class [a-z0-9]+)\)\s*$)|"
    r"(,?\s*\b(?:l\.?p\.?|ltd\.?|limited|llc|inc\.?)\s*$)",
    re.IGNORECASE,
)


def display_name(raw: str) -> str:
    """'Northbrook Global Macro Fund Ltd - Class A USD' -> 'Northbrook Global Macro Fund'."""
    name = raw.strip()
    for _ in range(3):
        cleaned = _DISPLAY_NOISE.sub("", name).strip(" ,-")
        if cleaned == name:
            break
        name = cleaned
    return name or raw.strip()


def _name_quality(raw: str, key: str) -> tuple[int, int, int]:
    # More words, then longer words (unabbreviated: "Strategy" beats "Strat"),
    # then the shorter string (less legal or share-class noise).
    return len(set(key.split())), len(key), -len(raw)


def _maybe_rename(session: Session, fund: Fund, raw: str, key: str) -> None:
    """Display the most descriptive name seen so far, whichever document arrived first."""
    raw = display_name(raw)
    if raw == fund.name:
        return
    if _name_quality(raw, key) > _name_quality(fund.name, alias_key(fund.name)):
        if session.scalar(select(Fund).where(Fund.name == raw)) is None:
            fund.name = raw


def _fill(fund: Fund, attrs: dict) -> Fund:
    for k, v in attrs.items():
        if v and not getattr(fund, k):
            setattr(fund, k, v)
    return fund


def merge_funds(session: Session, keep_id: int, drop_id: int) -> None:
    """Reviewer action: fold one fund into another, keeping aliases so it sticks."""
    from .db import Fact, PersonLink, Signal  # local import to avoid a cycle in type checkers

    keep, drop = session.get(Fund, keep_id), session.get(Fund, drop_id)
    if not keep or not drop or keep.id == drop.id:
        return
    for alias in list(drop.aliases):
        alias.fund = keep  # moves it out of drop.aliases, so deleting drop does not delete it
    # Every row that points at the dropped fund moves with it, or the delete breaks a foreign key.
    for model in (Fact, Signal, PersonLink):
        for row in session.scalars(select(model).where(model.fund_id == drop.id)):
            row.fund_id = keep.id
    session.flush()
    session.delete(drop)
