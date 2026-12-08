"""The extraction contract.

Two layers:

* ``METRICS`` is the canonical vocabulary. Every fact stored in the database uses
  one of these keys, a normalized value (returns as decimal fractions, amounts in
  whole currency units) and an explicit period. Validation rules hang off it.
* The Pydantic models below are what the LLM must return. The model reports
  numbers *as printed* plus the unit it saw; converting "87 bps" or "1,2 %" into a
  decimal is done by deterministic code, never by the model.
"""

from __future__ import annotations

from dataclasses import dataclass
from enum import Enum
from typing import Literal

from pydantic import BaseModel, Field


class MetricKind(str, Enum):
    RETURN = "return"  # stored as decimal fraction, 0.0123 == 1.23%
    AMOUNT = "amount"  # stored in whole currency units
    RATE = "rate"  # fee rates, stored as decimal fraction
    RATIO = "ratio"  # unitless (Sharpe)
    PRICE = "price"  # NAV per share
    DURATION = "duration"  # lock-up in months, notice in days (the unit is in the metric key)
    TEXT = "text"  # a categorical fund term; stored in Fact.text_value, one of MetricSpec.allowed


class PeriodType(str, Enum):
    MONTH = "month"  # period_end = last day of the month the figure covers
    POINT = "point"  # an as-of date (AUM, balance, NAV)
    TRAILING = "trailing"  # period_end = as-of date; window implied by metric


@dataclass(frozen=True)
class MetricSpec:
    key: str
    label: str
    kind: MetricKind
    period_type: PeriodType
    # Plausibility bounds on the *normalized* value. Outside => needs review.
    lower: float | None = None
    upper: float | None = None
    allowed: tuple[str, ...] = ()  # TEXT metrics only: the closed vocabulary
    is_term: bool = False  # a fund term (fees, liquidity, strategy) rather than performance or account data


STRATEGIES = ("global_macro", "managed_futures", "equity_long_short", "sector_equity", "credit",
              "multi_strategy", "relative_value", "event_driven", "other")
CURRENCIES = ("USD", "EUR", "GBP", "CHF", "JPY", "CAD", "AUD", "SEK", "NOK", "SGD", "HKD")
FREQUENCIES = ("daily", "weekly", "monthly", "quarterly", "semi_annual", "annual")

_SPECS = [
    MetricSpec("monthly_return", "Monthly return", MetricKind.RETURN, PeriodType.MONTH, -0.6, 0.6),
    MetricSpec("qtd_return", "Quarter-to-date return", MetricKind.RETURN, PeriodType.TRAILING, -0.8, 1.0),
    MetricSpec("ytd_return", "Year-to-date return", MetricKind.RETURN, PeriodType.TRAILING, -0.9, 3.0),
    MetricSpec("one_year_return", "1-year return", MetricKind.RETURN, PeriodType.TRAILING, -0.95, 5.0),
    MetricSpec("annualized_return_itd", "Annualized return since inception", MetricKind.RETURN, PeriodType.TRAILING, -0.9, 2.0),
    MetricSpec("cumulative_return_itd", "Cumulative return since inception", MetricKind.RETURN, PeriodType.TRAILING, -1.0, 100.0),
    MetricSpec("annualized_volatility", "Annualized volatility", MetricKind.RETURN, PeriodType.TRAILING, 0.0, 2.0),
    MetricSpec("max_drawdown", "Maximum drawdown", MetricKind.RETURN, PeriodType.TRAILING, -1.0, 0.0),
    MetricSpec("sharpe_ratio", "Sharpe ratio", MetricKind.RATIO, PeriodType.TRAILING, -10.0, 10.0),
    MetricSpec("fund_aum", "Fund AUM", MetricKind.AMOUNT, PeriodType.POINT, 0.0, 1e12),
    MetricSpec("nav_per_share", "NAV per share", MetricKind.PRICE, PeriodType.POINT, 0.0, 1e7),
    MetricSpec("beginning_balance", "Beginning balance", MetricKind.AMOUNT, PeriodType.POINT, 0.0, 1e11),
    MetricSpec("ending_balance", "Ending balance", MetricKind.AMOUNT, PeriodType.POINT, 0.0, 1e11),
    MetricSpec("contributions", "Contributions", MetricKind.AMOUNT, PeriodType.MONTH, 0.0, 1e11),
    MetricSpec("withdrawals", "Withdrawals / redemptions", MetricKind.AMOUNT, PeriodType.MONTH, 0.0, 1e11),
    MetricSpec("net_pnl", "Net profit / loss", MetricKind.AMOUNT, PeriodType.MONTH, -1e11, 1e11),
    # Fund terms. Numbers go through the same checks as every other value; categorical terms
    # are picked from a closed list and must be backed by a quote that says so.
    MetricSpec("management_fee_rate", "Management fee", MetricKind.RATE, PeriodType.POINT, 0.0, 0.1, is_term=True),
    MetricSpec("performance_fee_rate", "Performance / incentive fee", MetricKind.RATE, PeriodType.POINT, 0.0, 0.5, is_term=True),
    MetricSpec("hurdle_rate", "Hurdle rate", MetricKind.RATE, PeriodType.POINT, 0.0, 0.25, is_term=True),
    MetricSpec("redemption_notice_days", "Redemption notice (days)", MetricKind.DURATION, PeriodType.POINT, 0.0, 730.0, is_term=True),
    MetricSpec("lockup_months", "Lock-up (months)", MetricKind.DURATION, PeriodType.POINT, 0.0, 120.0, is_term=True),
    MetricSpec("min_investment", "Minimum investment", MetricKind.AMOUNT, PeriodType.POINT, 0.0, 1e10, is_term=True),
    MetricSpec("strategy", "Strategy", MetricKind.TEXT, PeriodType.POINT, allowed=STRATEGIES, is_term=True),
    MetricSpec("base_currency", "Base currency", MetricKind.TEXT, PeriodType.POINT, allowed=CURRENCIES, is_term=True),
    MetricSpec("redemption_frequency", "Redemption frequency", MetricKind.TEXT, PeriodType.POINT, allowed=FREQUENCIES, is_term=True),
    MetricSpec("high_water_mark", "High-water mark", MetricKind.TEXT, PeriodType.POINT, allowed=("yes", "no"), is_term=True),
]

METRICS: dict[str, MetricSpec] = {s.key: s for s in _SPECS}
MetricKey = Literal[
    "monthly_return",
    "qtd_return",
    "ytd_return",
    "one_year_return",
    "annualized_return_itd",
    "cumulative_return_itd",
    "annualized_volatility",
    "max_drawdown",
    "sharpe_ratio",
    "fund_aum",
    "nav_per_share",
    "beginning_balance",
    "ending_balance",
    "contributions",
    "withdrawals",
    "net_pnl",
    "management_fee_rate",
    "performance_fee_rate",
    "hurdle_rate",
    "redemption_notice_days",
    "lockup_months",
    "min_investment",
]
TermKey = Literal["strategy", "base_currency", "redemption_frequency", "high_water_mark"]
TERMS = [s.key for s in _SPECS if s.is_term]
assert set(METRICS) == set(MetricKey.__args__) | set(TermKey.__args__), "MetricKey/TermKey and METRICS out of sync"

DocType = Literal[
    "fund_factsheet",
    "performance_report",
    "investor_letter",
    "account_statement",
    "other",
]

Unit = Literal["percent", "bps", "decimal_fraction", "currency", "ratio", "days", "months", "years"]
Scale = Literal["units", "thousands", "millions", "billions"]


# --------------------------------------------------------------------------- #
# LLM output: free-form documents (PDF / HTML / text)
# --------------------------------------------------------------------------- #


class ExtractedValue(BaseModel):
    metric: MetricKey
    period: str = Field(
        description=(
            "For monthly figures the month covered as YYYY-MM. For point-in-time or "
            "trailing figures the as-of date as YYYY-MM-DD (use the last day of the "
            "month if only a month is given)."
        )
    )
    value_as_printed: str = Field(
        description="The number exactly as it appears in the document, e.g. '(1.23)', '-0.8%', '87', '1.234,5'."
    )
    value: float = Field(
        description="The same number as a plain float in the document's unit, e.g. -1.23 for '(1.23)%'. Do not convert units."
    )
    unit: Unit
    scale: Scale = "units"
    currency: str | None = Field(default=None, description="ISO code for amounts, e.g. USD")
    is_estimate: bool = Field(default=False, description="True if the document labels the figure as an estimate")
    source_quote: str = Field(
        description="A short verbatim span (one line, max ~200 chars) copied from the document that contains the number and its label."
    )
    page: int = Field(description="1-based page number where the quote appears")


class ExtractedTerm(BaseModel):
    term: TermKey
    value: str = Field(
        description=(
            "One value from the closed list for this term. strategy: " + ", ".join(STRATEGIES) + ". base_currency: an "
            "ISO code. redemption_frequency: " + ", ".join(FREQUENCIES) + ". high_water_mark: yes or no."
        )
    )
    source_quote: str = Field(description="A short verbatim span from the document that states this term.")
    page: int = Field(description="1-based page number where the quote appears")


class ExtractedGrid(BaseModel):
    """A year-by-month return grid that code has already located and will read cell by cell."""

    grid_id: str = Field(description="The id given in the 'Return grids found by code' note, e.g. G1")
    role: Literal["net", "gross", "benchmark", "other"] = Field(
        description="What the grid's rows are: this fund's net returns, its gross returns, a benchmark or index, or something else")
    unit: Literal["percent", "bps", "decimal_fraction"] = "percent"


class ExtractedFund(BaseModel):
    fund_name: str = Field(description="Fund or program name as written, without share class")
    share_class: str | None = None
    manager: str | None = None
    strategy: str | None = None
    base_currency: str | None = None
    values: list[ExtractedValue]
    terms: list[ExtractedTerm] = Field(default_factory=list, description="Categorical fund terms the document states")
    grids: list[ExtractedGrid] = Field(default_factory=list, description="Return grids from the note that belong to this fund and share class")


class DocumentExtraction(BaseModel):
    doc_type: DocType
    as_of_date: str | None = Field(default=None, description="Document as-of date, YYYY-MM-DD")
    funds: list[ExtractedFund]
    extraction_notes: str | None = Field(
        default=None, description="Anything ambiguous a reviewer should know. Keep short."
    )


class DocumentClassification(BaseModel):
    doc_type: DocType
    is_financial: bool
    reason: str


# --------------------------------------------------------------------------- #
# LLM output: tabular files (CSV). The model maps columns once; code applies it.
# --------------------------------------------------------------------------- #


class ColumnMetric(BaseModel):
    column: str = Field(description="Exact column header from the file")
    metric: MetricKey
    unit: Unit
    scale: Scale = "units"


class CsvMapping(BaseModel):
    layout: Literal["long", "wide_funds_as_columns", "wide_months_as_columns"] = Field(
        description=(
            "long: one row per fund+date with metric columns. "
            "wide_funds_as_columns: a date column, then one column per fund. "
            "wide_months_as_columns: a fund column, then one column per month."
        )
    )
    fund_column: str | None = Field(default=None, description="Column holding the fund name (long, wide_months)")
    date_column: str | None = Field(default=None, description="Column holding the date (long, wide_funds)")
    single_fund_name: str | None = Field(
        default=None, description="If the file covers one fund with no fund column, its name"
    )
    dayfirst: bool = Field(default=False, description="True if dates are written day-first, e.g. 31/01/2026")
    metric_columns: list[ColumnMetric] = Field(
        default_factory=list, description="layout=long only: which columns hold which metric"
    )
    wide_metric: MetricKey | None = Field(default=None, description="wide layouts: the metric every cell holds")
    wide_unit: Unit | None = None
    ignored_columns: list[str] = Field(default_factory=list)
    currency: str | None = None


# --------------------------------------------------------------------------- #
# The taxonomy layer (docintel/taxonomy.py): narrow questions, checked answers
# --------------------------------------------------------------------------- #


class Passage(BaseModel):
    quote: str = Field(description="Verbatim excerpt, at most one sentence")
    page: int | None = Field(None, description="1-based page of the quote")


class SignalAnswer(BaseModel):
    key: str = Field(description="The question's key, exactly as listed")
    answer: str = Field(description="One of the question's allowed answers, exactly as listed")
    quote: str | None = Field(None, description="The single best verbatim excerpt that by itself supports the answer. Required unless the answer is not_mentioned")
    page: int | None = Field(None, description="1-based page of the quote")
    also: list[Passage] = Field(default_factory=list, description="Every OTHER place in the document that supports the same answer, one entry per passage. Empty if the quote is the only one")
    fund_name: str | None = Field(None, description="Only when the document covers several funds and this answer applies to just one of them")


class PersonMention(BaseModel):
    """A named individual at the manager, and what the document says about them."""

    name: str = Field(description="The person's name as written, without titles such as Mr or Dr")
    role: str | None = Field(default=None, description="Their role as the document gives it, e.g. 'co-portfolio manager'")
    relation: Literal["key_person", "portfolio_manager", "other"] = Field(
        description="key_person only if the document says they are named in a key-person provision or that the fund depends on them")
    event: Literal["joined", "departed", "promoted", "none"] = Field(
        description="What happened to them in this document, if anything. 'departed' includes an announced departure")
    quote: str = Field(description="One sentence, copied exactly, that names the person and supports the relation or event")
    page: int | None = None
    fund_name: str | None = None


class DocumentSignals(BaseModel):
    answers: list[SignalAnswer] = Field(description="One entry per question; for questions that allow several answers, one entry per answer that applies")
    people: list[PersonMention] = Field(default_factory=list, description="Named individuals at the manager. Empty if the document names nobody")
    manager_name: str | None = Field(default=None, description="The management company's name exactly as the document prints it, or null")


class JudgeVerdict(BaseModel):
    """The reason comes first and the verdict is a word, not a flag. A bare true/false that means "supported" for
    one kind of item and "nothing found" for the other was answered backwards by a small model in the first live run."""

    id: int
    reason: str = Field(description="One short sentence, written before choosing the verdict")
    verdict: Literal["supported", "not_supported", "passages_answer_it", "nothing_answers_it"] = Field(
        description="For a 'support' item: supported or not_supported. For an 'absence' item: passages_answer_it "
                    "(a passage answers the question, so the reader missed it) or nothing_answers_it")


class JudgeVerdicts(BaseModel):
    verdicts: list[JudgeVerdict]


class ReadoutSentence(BaseModel):
    text: str = Field(description="One plain sentence, ending with the ids it rests on, e.g. [S12, S14]")
    signal_ids: list[int] = Field(description="The ids of the answers this sentence rests on")


class Readout(BaseModel):
    sentences: list[ReadoutSentence]


class Resolution(BaseModel):
    id: int
    reason: str = Field(description="One or two sentences: what in the document settles it, or why it cannot be settled")
    decision: Literal["confirm", "correct", "withdraw", "unsure"] = Field(
        description="confirm: the first reader's answer is right. correct: a different allowed answer is right. "
                    "withdraw: the document does not say (not_mentioned). unsure: a person should decide")
    answer: str | None = Field(None, description="For confirm or correct: the answer, exactly as in allowed_answers")
    passages: list[Passage] = Field(default_factory=list, description="For confirm or correct: every verbatim passage that supports the answer")
    lesson: str | None = Field(None, description="Optional. One sentence of guidance for this question that would have let the first reader or the checker get this right. General, with no fund or person names")


class Resolutions(BaseModel):
    resolutions: list[Resolution]
