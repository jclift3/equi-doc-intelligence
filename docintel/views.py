"""Read models shared by every front end (the web app's API and the Streamlit app). Plain data, all computed in code."""

from __future__ import annotations

import pandas as pd


def glance_frame(cur: pd.DataFrame) -> tuple[pd.DataFrame, object]:
    """One row per fund and share class: latest month, calendar YTD and the last 12 months.

    YTD is the compound of that year's monthly returns and is left blank unless every month from January is on file.
    """
    r = cur[cur["metric"] == "monthly_return"].copy()
    if r.empty:
        return pd.DataFrame(), None
    r["month"] = pd.to_datetime(r["period_end"]).dt.to_period("M")
    r["label"] = r["fund"] + r["share_class"].map(lambda c: f" ({c})" if c else "")
    latest = r["month"].max()
    strategy = cur[cur["metric"] == "strategy"].drop_duplicates("fund").set_index("fund")["text_value"]
    aum = cur[cur["metric"] == "fund_aum"].sort_values("period_end").drop_duplicates("fund", keep="last").set_index("fund")
    # A share class whose returns agree with the fund-level series on every month they share is the same
    # track record reported twice (one document names the class, another does not). Show it once, under
    # the fund's name, with the months of both.
    for fund, g in r.groupby("fund"):
        whole = g[g["share_class"].fillna("") == ""]
        w = whole.set_index("month")["value"]
        for sc, c in g[g["share_class"].fillna("") != ""].groupby("share_class"):
            both = c.set_index("month")["value"].to_frame("c").join(w.rename("w"), how="inner")
            if len(both) and ((both["c"] - both["w"]).abs() < 1e-9).all():
                extra = c[~c["month"].isin(w.index)].assign(share_class="", label=fund)
                r = pd.concat([r[~((r["fund"] == fund) & (r["share_class"] == sc))], extra], ignore_index=True)
    rows = []
    for label, g in r.groupby("label"):
        s = g.set_index("month")["value"].sort_index()
        last = s.index.max()
        year = s[s.index.year == last.year]
        fund = g["fund"].iloc[0]
        rows.append({
            "Fund": label, "Strategy": next((v for v in (g["strategy"].iloc[0], strategy.get(fund)) if isinstance(v, str) and v), "").replace("_", " "),
            "Latest month": str(last), "Return %": s.iloc[-1] * 100,
            "YTD %": f"{((1 + year).prod() - 1) * 100:+.2f}" if len(year) == last.month else "",
            "Last 12 months": [round(v * 100, 2) for v in s.reindex(pd.period_range(last - 11, last, freq="M")).fillna(0)],
            "Fund AUM": (f"{aum.loc[fund, 'currency'] if isinstance(aum.loc[fund, 'currency'], str) else ''} {aum.loc[fund, 'value'] / 1e6:,.0f}m".strip() if fund in aum.index else ""),
            "Months behind": (latest - last).n,
        })
    return pd.DataFrame(rows).sort_values("Return %", ascending=False), latest
