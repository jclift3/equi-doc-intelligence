"""Monitoring: rules that flag what an allocator should look at, computed in code.

The model never decides what is anomalous. Each rule is a plain function over
accepted facts, with its threshold stated here, and every alert carries the fact
ids behind it so it traces to the same quotes and pages as everything else.

Rules (thresholds are module constants so they can be tuned and evaluated):
- return_outlier: a monthly return more than OUTLIER_Z standard deviations from the
  fund's own previous months (needs OUTLIER_MIN_HISTORY months before it).
- estimate_revised: a final monthly return differs from the earlier estimate by at
  least REVISION_MIN (absolute, in return terms).
- aum_drop: fund assets fall at least AUM_DROP_MIN from one month to the next. When the
  month's return is on file, the drop is split into performance and estimated net flows.
- stale_data: a fund's latest monthly return is STALE_MONTHS or more behind the latest
  month anyone has reported.
- terms_changed: a fee, liquidity or other term differs from what an earlier document said.
- reported_vs_computed: a manager's own risk/return figure disagrees with the same figure
  recomputed from its monthly returns (see analytics.TOLERANCE).
"""

from __future__ import annotations

from dataclasses import asdict, dataclass, field

import pandas as pd

from . import analytics as an
from .normalize import format_value
from .schemas import TERMS

OUTLIER_Z = 3.0
OUTLIER_MIN_HISTORY = 12
REVISION_MIN = 0.005  # 50 bp
AUM_DROP_MIN = 0.10
STALE_MONTHS = 2

RULES = {
    "return_outlier": "Unusual monthly return",
    "estimate_revised": "Estimate revised",
    "aum_drop": "Assets fell",
    "stale_data": "Data is stale",
    "terms_changed": "Terms changed",
    "reported_vs_computed": "Reported figure doesn't match the returns",
    "manager_statement": "Manager statement",
}
SEVERITY_ORDER = {"high": 0, "medium": 1, "low": 2}

# A term change in this direction makes the fund worse for the investor.
_WORSE_IF_HIGHER = {"management_fee_rate", "performance_fee_rate", "hurdle_rate", "redemption_notice_days", "lockup_months",
                    "min_investment"}
_WORSE_IF_LOWER = {"hurdle_rate"}
_TERM_LABEL = {"management_fee_rate": "management fee", "performance_fee_rate": "performance fee",
               "redemption_notice_days": "redemption notice period", "lockup_months": "lock-up",
               "min_investment": "minimum investment", "redemption_frequency": "redemption frequency"}
_FREQ_ORDER = ["daily", "weekly", "monthly", "quarterly", "semi_annual", "annual"]


@dataclass
class Alert:
    rule: str
    severity: str
    fund: str
    period: str  # ISO date of the month or document the alert is about
    message: str
    share_class: str | None = None
    detail: dict = field(default_factory=dict)
    fact_ids: list[int] = field(default_factory=list)  # the values shown as evidence
    inputs: list[int] = field(default_factory=list)  # every value a computed figure in the message used
    signal_ids: list[int] = field(default_factory=list)  # checked taxonomy answers the alert rests on

    @property
    def key(self) -> tuple[str, str, str]:
        """What an alert is about, for de-duplication and for scoring against planted anomalies."""
        return (self.rule, self.fund, self.period[:7])

    def to_dict(self) -> dict:
        return {**{k: v for k, v in asdict(self).items() if k != "inputs"},
                "title": self.detail.get("label") if self.rule == "manager_statement" and self.detail.get("label") else RULES[self.rule],
                "cite": ("[" + ", ".join([f"F{i}" for i in self.fact_ids] + [f"S{i}" for i in self.signal_ids]) + "]"
                         if self.fact_ids or self.signal_ids else "")}


def _pct(x: float) -> str:
    return f"{x * 100:+.2f}%"


def _money(x: float, currency: str | None = None) -> str:
    amount = f"{x / 1e9:.2f} billion" if abs(x) >= 1e9 else f"{x / 1e6:.1f} million" if abs(x) >= 1e6 else f"{x:,.0f}"
    return f"{currency} {amount}" if currency else amount


def _show(metric: str, v: float) -> str:
    return f"{v:.2f}" if metric == "sharpe_ratio" else format_value(metric, v)


def return_outliers(cur: pd.DataFrame) -> list[Alert]:
    out = []
    for x in an.monthly_series(cur).values():
        r = x.returns
        for i in range(OUTLIER_MIN_HISTORY, len(r)):
            prior = r.iloc[:i]
            sd = float(prior.std(ddof=1))
            if sd <= 0:
                continue
            z = (float(r.iloc[i]) - float(prior.mean())) / sd
            if abs(z) < OUTLIER_Z:
                continue
            p = r.index[i]
            out.append(Alert(
                "return_outlier", "high" if abs(z) >= 4 else "medium", x.fund, p.end_time.date().isoformat(),
                f"{x.fund} returned {_pct(r.iloc[i])} in {p.strftime('%B %Y')}, {abs(z):.1f} standard deviations "
                f"{'below' if z < 0 else 'above'} its average month of {_pct(prior.mean())} over the previous {i} months.",
                x.share_class or None,
                {"return": round(float(r.iloc[i]), 6), "z_score": round(z, 2), "history_months": i,
                 "history_mean": round(float(prior.mean()), 6), "history_sd": round(sd, 6)},
                [int(x.fact_ids.iloc[i])],
            ))
    return out


def estimate_revisions(df: pd.DataFrame) -> list[Alert]:
    m = df[df["metric"] == "monthly_return"]
    out = []
    for (fid, cls, period), g in m.groupby(["fund_id", "share_class", "period_end"]):
        est, fin = g[g["is_estimate"]], g[~g["is_estimate"]]
        if est.empty or fin.empty:
            continue
        e = est.sort_values("fact_id").iloc[-1]
        f = fin.sort_values("fact_id").iloc[-1]
        diff = float(f.value) - float(e.value)
        if abs(diff) < REVISION_MIN - 1e-9:
            continue
        out.append(Alert(
            "estimate_revised", "high" if abs(diff) >= 2 * REVISION_MIN else "medium", f.fund, period.isoformat(),
            f"{f.fund}'s {pd.Period(period, 'M').strftime('%B %Y')} return was estimated at {_pct(e.value)} "
            f"({e.document}) and came in at {_pct(f.value)} ({f.document}), a revision of {diff * 1e4:+.0f} bp.",
            cls or None,
            {"estimate": round(float(e.value), 6), "final": round(float(f.value), 6), "revision": round(diff, 6),
             "estimate_document": e.document, "final_document": f.document},
            [int(e.fact_id), int(f.fact_id)],
        ))
    return out


def aum_drops(cur: pd.DataFrame) -> list[Alert]:
    a = cur[(cur["metric"] == "fund_aum") & (cur["share_class"] == "")]
    rets = {(fid, pd.Period(p, "M")): r for fid, p, r, cls in
            cur[cur["metric"] == "monthly_return"][["fund_id", "period_end", "value", "share_class"]].itertuples(index=False)
            if not cls}
    ret_ids = {(fid, pd.Period(p, "M")): i for fid, p, i, cls in
               cur[cur["metric"] == "monthly_return"][["fund_id", "period_end", "fact_id", "share_class"]].itertuples(index=False)
               if not cls}
    out = []
    for fid, g in a.groupby("fund_id"):
        g = g.assign(mo=[pd.Period(d, "M") for d in g["period_end"]]).sort_values("mo")
        for prev, now in zip(g.itertuples(), g.iloc[1:].itertuples()):
            if (now.mo - prev.mo).n != 1 or prev.value <= 0:
                continue
            change = float(now.value) / float(prev.value) - 1
            if change > -AUM_DROP_MIN:
                continue
            r = rets.get((fid, now.mo))
            ids = [int(prev.fact_id), int(now.fact_id)]
            ccy = now.currency if isinstance(now.currency, str) and now.currency else None
            detail = {"previous": float(prev.value), "current": float(now.value), "change": round(change, 6), "currency": ccy}
            msg = (f"{now.fund}'s assets fell {abs(change) * 100:.1f}% in {now.mo.strftime('%B %Y')}, from "
                   f"{_money(prev.value, ccy)} to {_money(now.value, ccy)}.")
            if r is not None:
                flows = float(now.value) - float(prev.value) * (1 + float(r))
                detail.update(month_return=round(float(r), 6), estimated_net_flows=round(flows, 2),
                              flows_method="assets now minus assets last month grown at the month's return")
                ids.append(int(ret_ids[(fid, now.mo)]))
                msg += (f" The month's return was {_pct(r)}, so roughly {_money(abs(flows), ccy)} "
                        f"{'left' if flows < 0 else 'came into'} the fund.")
            out.append(Alert("aum_drop", "high" if change <= -2 * AUM_DROP_MIN else "medium", now.fund,
                             now.period_end.isoformat(), msg, None, detail, ids))
    return out


def stale_funds(cur: pd.DataFrame) -> list[Alert]:
    ser = an.monthly_series(cur)
    if not ser:
        return []
    latest = max(x.returns.index.max() for x in ser.values())
    out = []
    for x in ser.values():
        last = x.returns.index.max()
        behind = (latest - last).n
        if behind < STALE_MONTHS:
            continue
        out.append(Alert(
            "stale_data", "high" if behind >= 2 * STALE_MONTHS else "medium", x.fund, last.end_time.date().isoformat(),
            f"{x.fund}'s latest monthly return is for {last.strftime('%B %Y')}, {behind} months behind the latest "
            f"month on file ({latest.strftime('%B %Y')}).",
            x.share_class or None, {"last_month": str(last), "latest_month_in_database": str(latest), "months_behind": behind},
            [int(x.fact_ids.iloc[-1])],
        ))
    return out


def _worse(metric: str, old, new) -> bool | None:
    if metric == "redemption_frequency" and old in _FREQ_ORDER and new in _FREQ_ORDER:
        return _FREQ_ORDER.index(new) > _FREQ_ORDER.index(old)
    if metric == "high_water_mark":
        return new == "no"
    if isinstance(old, float) and isinstance(new, float):
        if metric in _WORSE_IF_LOWER and metric not in _WORSE_IF_HIGHER:
            return new < old
        if metric in _WORSE_IF_HIGHER:
            return new > old
    return None


def term_changes(df: pd.DataFrame) -> list[Alert]:
    t = df[df["metric"].isin(TERMS)].copy()
    if t.empty:
        return []
    t["val"] = t["text_value"].where(t["text_value"].notna(), t["value"].round(8).astype(str))
    t = t.sort_values(["period_end", "fact_id"])
    out = []
    for (fid, cls, metric), g in t.groupby(["fund_id", "share_class", "metric"]):
        # One value per document date; a document that repeats the old value is not a change.
        by_date = g.drop_duplicates("period_end", keep="last")
        for prev, now in zip(by_date.itertuples(), by_date.iloc[1:].itertuples()):
            if prev.val == now.val:
                continue
            old = prev.text_value if isinstance(prev.text_value, str) else float(prev.value)
            new = now.text_value if isinstance(now.text_value, str) else float(now.value)
            worse = _worse(metric, old, new)
            label = _TERM_LABEL.get(metric, metric.replace("_", " "))
            out.append(Alert(
                "terms_changed", "high" if worse else "medium", now.fund, now.period_end.isoformat(),
                f"{now.fund}{f' {cls}' if cls else ''}: {label} changed from {format_value(metric, float(prev.value), prev.text_value if isinstance(prev.text_value, str) else None)} "
                f"({prev.document}) to {format_value(metric, float(now.value), now.text_value if isinstance(now.text_value, str) else None)} ({now.document})"
                + (", worse for investors." if worse else "."),
                cls or None, {"term": metric, "old": old, "new": new, "worse_for_investors": worse,
                              "old_document": prev.document, "new_document": now.document},
                [int(prev.fact_id), int(now.fact_id)],
            ))
    return out


def reported_mismatches(cur: pd.DataFrame) -> list[Alert]:
    from .query import reported_vs_computed_rows

    out = []
    for c in reported_vs_computed_rows(cur, an.monthly_series(cur))[0]:
        if c["consistent"]:
            continue
        ids = [c["reported_fact_id"]]
        out.append(Alert(
            "reported_vs_computed", "medium", c["fund"], c["as_of"],
            f"{c['fund']} reports {c['metric'].replace('_', ' ')} of {_show(c['metric'], c['reported'])} as of {c['as_of']}, but "
            f"its {c['months_used']} monthly returns on file ({c['window'][0]} to {c['window'][1]}) give "
            f"{_show(c['metric'], c['computed'])}.",
            None, {k: c[k] for k in ("metric", "reported", "computed", "difference", "months_used", "window", "computed_cite")},
            ids, c["computed_fact_ids"],
        ))
    return out


def run_rules(df: pd.DataFrame | None = None, include_unreviewed: bool = False) -> list[Alert]:
    """Every alert the data supports, most severe first, then most recent.

    ``df`` is a facts_frame(); by default the accepted facts in the database.
    """
    from .query import current_facts, facts_frame

    if df is None:
        df = facts_frame(include_unreviewed)
    if df.empty:
        return []
    cur = current_facts(df)
    alerts = (return_outliers(cur) + estimate_revisions(df) + aum_drops(cur) + stale_funds(cur) + term_changes(df)
              + reported_mismatches(cur))
    unique = {(a.rule, a.fund, a.share_class, a.period, a.detail.get("term") or a.detail.get("metric")): a for a in alerts}
    newest_first = sorted(unique.values(), key=lambda a: a.period, reverse=True)
    return sorted(newest_first, key=lambda a: SEVERITY_ORDER[a.severity])


# What a manager says in a letter that an allocator must not miss. The taxonomy (taxonomy.py) marks which answers
# matter (``alert_on``); the severity is fixed here. No model decides what is an alert.
_STATEMENT_SEVERITY = {"liquidity_restriction": "high", "ai_instructions_present": "high", "team_change": "high",
                       "strategy_change": "medium", "terms_change": "medium", "closed_to_new_investors": "medium"}
_STATEMENT_TEXT = {
    ("liquidity_restriction", "yes"): "says redemptions are gated, suspended or restricted",
    ("ai_instructions_present", "yes"): "contains text written for an AI reader. It was not followed",
    ("team_change", "yes"): "reports a change in the investment team",
    ("strategy_change", "yes"): "describes a change to the strategy or mandate",
    ("terms_change", "changed"): "says the fund's terms changed",
    ("closed_to_new_investors", "yes"): "says the fund is closed or closing to new money",
    ("risk_reduced", "yes"): "says the manager cut risk",
    ("outlook_tone", "cautious"): "gives a cautious outlook",
}


def statement_alerts(include_unreviewed: bool = False) -> list[Alert]:
    """Alerts from checked taxonomy answers in each fund's latest document. Kept apart from ``run_rules`` so the
    number rules can still be scored on their own."""
    from . import signals
    from .db import session_scope
    from .taxonomy import BY_KEY

    with session_scope() as s:
        rows = signals.signal_rows(s, include_unreviewed)
    out: list[Alert] = []
    for fund, by_key in signals.latest_by_fund(rows).items():
        for key, rs in by_key.items():
            spec = BY_KEY.get(key)
            for r in rs:
                if not spec or r["answer"] not in spec.alert_on:
                    continue
                what = _STATEMENT_TEXT.get((key, r["answer"]), f"{spec.label}: {r['answer']}")
                out.append(Alert("manager_statement", _STATEMENT_SEVERITY.get(key, "low"), fund, r["period_end"] or "",
                                 f"{r['document']} {what}.",
                                 detail={"signal": key, "label": spec.label, "answer": r["answer"], "quote": r["quote"],
                                         "document": r["document"], "page": r["page"], "status": r["status"]},
                                 signal_ids=[r["id"]]))
    return out


def all_alerts(include_unreviewed: bool = False) -> list[Alert]:
    """The number rules and the manager statements together, most severe first, then most recent."""
    alerts = run_rules(include_unreviewed=include_unreviewed) + statement_alerts(include_unreviewed)
    newest_first = sorted(alerts, key=lambda a: a.period, reverse=True)
    return sorted(newest_first, key=lambda a: SEVERITY_ORDER[a.severity])
