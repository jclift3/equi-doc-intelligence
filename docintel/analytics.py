"""Derived metrics: computed in code from accepted monthly returns, never by the model.

Every figure here is a pure function of a fund's monthly return series, and every
result carries the fact ids it was computed from, so a derived number traces back
to the same quotes and pages as an extracted one.

Conventions (stated once, used everywhere):
- Annualized return is geometric: (prod(1 + r)) ** (12 / n) - 1.
- Volatility is the sample standard deviation of monthly returns times sqrt(12).
- Sharpe is (mean monthly return - rf / 12) * 12 / volatility, with rf = RISK_FREE (annual).
- Sortino uses downside deviation: sqrt(mean(min(r - rf / 12, 0) ** 2)) * sqrt(12).
- Max drawdown is the worst peak-to-trough fall of the compounded series, starting from 1.
- Funds are only compared over a window where every one of them has every month.
"""

from __future__ import annotations

import math
from dataclasses import dataclass

import pandas as pd

RISK_FREE = 0.0  # annual; kept at 0 so results are reproducible without a rates feed
MIN_MONTHS = 6  # below this, risk statistics are noise and are not reported


@dataclass
class Series:
    fund: str
    fund_id: int
    share_class: str
    returns: pd.Series  # indexed by pd.Period("M"), decimal returns
    fact_ids: pd.Series  # same index, the fact id behind each return


def monthly_series(df: pd.DataFrame) -> dict[int, Series]:
    """One monthly return series per fund, from a current_facts() frame.

    A fund reported in several share classes uses the class with the most months, so a
    two-month Class A stub doesn't replace a 22-month Class I track record.
    """
    out: dict[int, Series] = {}
    m = df[df["metric"] == "monthly_return"]
    for fid, g in m.groupby("fund_id"):
        cls = g.groupby("share_class")["period_end"].count().sort_values(ascending=False).index[0]
        g = g[g["share_class"] == cls].sort_values("period_end")
        idx = pd.PeriodIndex([pd.Period(d, "M") for d in g["period_end"]], freq="M")
        out[int(fid)] = Series(
            fund=g["fund"].iloc[0], fund_id=int(fid), share_class=cls,
            returns=pd.Series(g["value"].astype(float).values, index=idx),
            fact_ids=pd.Series(g["fact_id"].astype(int).values, index=idx),
        )
    return out


def gaps(s: pd.Series) -> list[str]:
    if s.empty:
        return []
    full = pd.period_range(s.index.min(), s.index.max(), freq="M")
    return [str(p) for p in full if p not in s.index]


def stats(r: pd.Series, rf: float = RISK_FREE) -> dict:
    """Risk and return statistics for one contiguous monthly series."""
    n = len(r)
    out: dict = {"months": n}
    if n == 0:
        return out
    wealth = (1 + r).cumprod()
    out["cumulative_return"] = float(wealth.iloc[-1] - 1)
    out["best_month"] = float(r.max())
    out["worst_month"] = float(r.min())
    out["pct_positive_months"] = float((r > 0).mean())
    peak = pd.concat([pd.Series([1.0]), wealth.reset_index(drop=True)]).cummax().iloc[1:].values
    out["max_drawdown"] = float(min(0.0, (wealth.values / peak - 1).min()))
    if n < MIN_MONTHS:
        return out
    out["annualized_return"] = float(wealth.iloc[-1] ** (12 / n) - 1)
    vol = float(r.std(ddof=1) * math.sqrt(12))
    out["annualized_volatility"] = vol
    excess = r - rf / 12
    out["sharpe_ratio"] = float(excess.mean() * 12 / vol) if vol > 0 else None
    dd = math.sqrt(float((excess.clip(upper=0) ** 2).mean())) * math.sqrt(12)
    out["sortino_ratio"] = float(excess.mean() * 12 / dd) if dd > 0 else None
    return out


def common_window(series: list[Series], start: pd.Period | None = None, end: pd.Period | None = None) -> tuple[pd.Period, pd.Period] | None:
    """Latest start and earliest end across the funds, clipped to the requested range."""
    if not series:
        return None
    s = max(x.returns.index.min() for x in series)
    e = min(x.returns.index.max() for x in series)
    if start is not None:
        s = max(s, start)
    if end is not None:
        e = min(e, end)
    return (s, e) if s <= e else None


def window_slice(x: Series, w: tuple[pd.Period, pd.Period]) -> tuple[pd.Series, pd.Series, list[str]]:
    full = pd.period_range(w[0], w[1], freq="M")
    missing = [str(p) for p in full if p not in x.returns.index]
    mask = (x.returns.index >= w[0]) & (x.returns.index <= w[1])
    return x.returns[mask], x.fact_ids[mask], missing


def correlation(a: pd.Series, b: pd.Series) -> tuple[float | None, int]:
    both = pd.concat([a, b], axis=1, join="inner").dropna()
    n = len(both)
    if n < MIN_MONTHS:
        return None, n
    return float(both.iloc[:, 0].corr(both.iloc[:, 1])), n


# Reported figure -> how to recompute it from the monthly series up to its date.
RECOMPUTABLE = {
    "annualized_volatility": "annualized_volatility",
    "sharpe_ratio": "sharpe_ratio",
    "max_drawdown": "max_drawdown",
    "annualized_return_itd": "annualized_return",
    "cumulative_return_itd": "cumulative_return",
}
# How far apart a reported and a computed figure can be before it is worth a look.
TOLERANCE = {
    "annualized_volatility": 0.01,  # 1 percentage point
    "sharpe_ratio": 0.15,
    "max_drawdown": 0.01,
    "annualized_return": 0.005,
    "cumulative_return": 0.005,
}
