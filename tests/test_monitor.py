"""Monitoring rules: each one fires on the anomaly it is for, and stays quiet on ordinary data."""

from datetime import date

import pandas as pd

from docintel import monitor


def frame(rows):
    """rows: (fund, metric, period_end, value[, text_value, is_estimate, document]) -> a facts_frame()-shaped frame."""
    out = []
    for i, r in enumerate(rows, 1):
        fund, metric, period, value, *rest = r
        text, est, doc = (rest + [None, False, f"doc{i}"])[:3] if len(rest) < 3 else rest
        out.append({"fact_id": i, "fund": fund, "fund_id": hash(fund) % 1000, "strategy": None, "share_class": "",
                    "metric": metric, "period_end": period, "value": value, "text_value": text, "currency": None,
                    "is_estimate": bool(est), "status": "accepted", "page": 1, "quote": "q", "document": doc or f"doc{i}",
                    "document_id": i, "doc_as_of": None, "ingested_at": pd.Timestamp("2026-12-01") + pd.Timedelta(seconds=i)})
    return pd.DataFrame(out)


def months(n, start=(2025, 1)):
    p = pd.Period(f"{start[0]}-{start[1]:02d}", "M")
    return [(p + i).end_time.date() for i in range(n)]


def returns(fund, values, start=(2025, 1)):
    return [(fund, "monthly_return", d, v) for d, v in zip(months(len(values), start), values)]


CALM = [0.01, -0.005, 0.012, 0.003, -0.002, 0.008, 0.006, -0.004, 0.011, 0.002, 0.007, -0.001, 0.004, 0.009]


def rules(rows, rule):
    return [a for a in monitor.run_rules(frame(rows)) if a.rule == rule]


def test_return_outlier_fires_on_a_shock_and_not_on_ordinary_months():
    assert rules(returns("Calm", CALM), "return_outlier") == []
    a = rules(returns("Calm", CALM + [-0.06]), "return_outlier")
    assert len(a) == 1 and a[0].period == "2026-03-31" and a[0].detail["z_score"] < -3 and a[0].severity == "high"


def test_estimate_revision_only_when_material():
    base = returns("Fund", CALM)
    small = base + [("Fund", "monthly_return", date(2026, 2, 28), 0.012, None, True, "est.html")]
    assert rules(small, "estimate_revised") == []  # final 0.9% vs estimate 1.2%: 30 bp
    big = base + [("Fund", "monthly_return", date(2026, 2, 28), 0.02, None, True, "est.html")]
    a = rules(big, "estimate_revised")
    assert len(a) == 1 and a[0].detail["revision"] == -0.011 and "est.html" in a[0].message


def test_aum_drop_splits_performance_from_flows():
    rows = [("Fund", "fund_aum", d, v) for d, v in zip(months(3), [100e6, 101e6, 80e6])]
    rows += returns("Fund", [0.01, 0.01, 0.02])
    a = rules(rows, "aum_drop")
    assert len(a) == 1 and a[0].period == "2025-03-31"
    assert round(a[0].detail["estimated_net_flows"]) == round(80e6 - 101e6 * 1.02)
    up = [("Fund", "fund_aum", d, v) for d, v in zip(months(3), [100e6, 95e6, 99e6])]
    assert rules(up, "aum_drop") == []  # a 5% dip is below the threshold


def test_stale_fund_is_flagged_against_the_latest_month_on_file():
    rows = returns("Current", CALM) + returns("Lagging", CALM[:11])
    a = rules(rows, "stale_data")
    assert [x.fund for x in a] == ["Lagging"] and a[0].detail["months_behind"] == 3
    assert rules(returns("Current", CALM) + returns("Quarterly", CALM[:13]), "stale_data") == []  # one month behind is normal


def test_term_changes_say_whether_they_hurt_investors():
    rows = [("Fund", "redemption_notice_days", date(2026, 9, 30), 30.0, None, False, "sep.pdf"),
            ("Fund", "redemption_notice_days", date(2026, 10, 31), 60.0, None, False, "oct.pdf"),
            ("Fund", "management_fee_rate", date(2026, 9, 30), 0.02), ("Fund", "management_fee_rate", date(2026, 10, 31), 0.015),
            ("Fund", "redemption_frequency", date(2026, 9, 30), 0.0, "monthly"),
            ("Fund", "redemption_frequency", date(2026, 10, 31), 0.0, "monthly")]
    a = {x.detail["term"]: x for x in rules(rows, "terms_changed")}
    assert set(a) == {"redemption_notice_days", "management_fee_rate"}  # an unchanged term is not an alert
    assert a["redemption_notice_days"].detail["worse_for_investors"] and a["redemption_notice_days"].severity == "high"
    assert "30 days (sep.pdf) to 60 days (oct.pdf)" in a["redemption_notice_days"].message
    assert a["management_fee_rate"].detail["worse_for_investors"] is False


def test_ground_truth_raises_every_planted_anomaly_and_round_trips(db):
    import json
    from pathlib import Path

    from evals.run_evals import score_alerts, seed_truth, truth_frame

    gt = json.loads((Path(__file__).parent.parent / "evals" / "corpus" / "ground_truth.json").read_text())
    truth = {(a.rule, a.fund, a.period[:7]) for a in monitor.run_rules(truth_frame(gt))}
    assert {tuple(p) for p in gt["planted_alerts"]} <= truth
    seed_truth(gt)
    s = score_alerts(gt)["summary"]
    assert s["precision"] == 1.0 and s["recall"] == 1.0 and s["planted_raised"] == s["planted"] == 3


def test_alert_scoring_ignores_share_class():
    from evals.run_evals import _alert_key

    a = monitor.Alert("terms_changed", "high", "Northbrook Global Macro Fund", "2026-10-31", "m", "Class A USD",
                      {"term": "redemption_notice_days"})
    b = monitor.Alert("terms_changed", "high", "Northbrook Global Macro Fund", "2026-10-31", "m", None,
                      {"term": "redemption_notice_days"})
    funds = ["Northbrook Global Macro Fund"]
    assert _alert_key(a, funds) == _alert_key(b, funds)


def test_alerts_tool_returns_the_ids_behind_computed_figures(db):
    """A reported-vs-computed alert's message uses many monthly returns; Ask may cite any of them."""
    import json
    from pathlib import Path

    from docintel.query import tool_alerts
    from evals.run_evals import seed_truth

    seed_truth(json.loads((Path(__file__).parent.parent / "evals" / "corpus" / "ground_truth.json").read_text()))
    r = tool_alerts(rules=["reported_vs_computed"])
    assert r.data["alerts"] and len(r.fact_ids) > 20
    assert all("inputs" not in a for a in r.data["alerts"])
