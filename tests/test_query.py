from datetime import date


def _seed():
    from docintel.db import Document, Fact, session_scope
    from docintel.normalize import resolve_fund

    with session_scope() as s:
        d1 = Document(source="t", source_id="1", name="a.pdf", mime_type="", content_hash="1", status="processed", as_of_date=date(2026, 1, 31))
        d2 = Document(source="t", source_id="2", name="b.pdf", mime_type="", content_hash="2", status="processed", as_of_date=date(2026, 2, 28))
        s.add_all([d1, d2])
        s.flush()
        a = resolve_fund(s, "Alpha Fund")
        b = resolve_fund(s, "Beta Fund")

        def f(doc, fund, metric, d, v, est=False, status="accepted"):
            s.add(Fact(document=doc, fund_id=fund.id, metric=metric, period_end=d, value=v, value_as_printed=str(v),
                       source_quote="q", page=1, status=status, checks={}, is_estimate=est))

        f(d1, a, "monthly_return", date(2026, 1, 31), 0.02)
        f(d1, b, "monthly_return", date(2026, 1, 31), 0.03, est=True)  # estimate...
        f(d2, b, "monthly_return", date(2026, 1, 31), 0.025)  # ...superseded by the final
        f(d2, a, "monthly_return", date(2026, 2, 28), -0.01)
        f(d2, b, "monthly_return", date(2026, 2, 28), 0.5, status="needs_review")  # not trusted


def test_rank_prefers_final_over_estimate_and_flags_conflict(db):
    from docintel.query import tool_rank_funds

    _seed()
    r = tool_rank_funds("monthly_return", "2026-01")
    top = r.data["ranking"][0]
    assert top["fund"] == "Beta Fund" and top["value"] == 0.025 and not top["estimate"]
    assert top["conflicting_sources"]


def test_unreviewed_facts_are_excluded_by_default(db):
    from docintel.query import tool_rank_funds

    _seed()
    feb = tool_rank_funds("monthly_return", "2026-02").data
    assert [r["fund"] for r in feb["ranking"]] == ["Alpha Fund"]
    assert feb["funds_without_data_for_period"] == ["Beta Fund"]


def test_compound_return_and_missing_months(db):
    from docintel.query import tool_compound_return

    _seed()
    ok = tool_compound_return("alpha", "2026-01", "2026-02").data
    assert abs(ok["compounded_return"] - (1.02 * 0.99 - 1)) < 1e-12
    missing = tool_compound_return("beta", "2026-01", "2026-02").data
    assert missing["missing_months"] == ["2026-02"]


def test_compounding_never_mixes_share_classes_and_says_which_it_used(db):
    """It used to compound whichever class sorted first, silently."""
    from docintel.db import Document, Fact, session_scope
    from docintel.normalize import resolve_fund
    from docintel.query import tool_compound_return

    with session_scope() as s:
        d = Document(source="t", source_id="9", name="c.pdf", mime_type="", content_hash="9", status="processed")
        s.add(d)
        s.flush()
        g = resolve_fund(s, "Gamma Fund")
        for cls, vals in (("Class A", [0.01, 0.01]), ("Class I", [0.02, 0.02, 0.02])):
            for m, v in zip((1, 2, 3), vals):
                s.add(Fact(document=d, fund_id=g.id, share_class=cls, metric="monthly_return", period_end=date(2026, m, 28 if m == 2 else 31),
                           value=v, value_as_printed=str(v), source_quote="q", page=1, status="accepted", checks={}))
    best = tool_compound_return("gamma", "2026-01", "2026-03").data
    assert best["share_class"] == "Class I" and best["other_share_classes"] == ["Class A"]  # the class with every month
    a = tool_compound_return("gamma", "2026-01", "2026-02", share_class="class a").data
    assert a["share_class"] == "Class A" and abs(a["compounded_return"] - (1.01 ** 2 - 1)) < 1e-12
    assert tool_compound_return("gamma", "2026-01", "2026-03", share_class="Class A").data["missing_months"] == ["2026-03"]
    assert "error" in tool_compound_return("gamma", "2026-01", "2026-02", share_class="Z").data


def test_every_cited_source_is_kept_from_lists_and_ranges():
    from docintel.query import cited_ids

    assert cited_ids("x [F142, F143, F144] and [F16-F18] and [F7]") == {142, 143, 144, 16, 17, 18, 7}
