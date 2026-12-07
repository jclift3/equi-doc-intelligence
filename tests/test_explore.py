"""Open-ended querying: query_data, charts, full-text search, follow-ups, multi-turn Ask and its progress events."""

from datetime import date

from docintel import llm
from docintel.llm import CallStats


def _seed():
    from docintel.db import Document, Fact, session_scope
    from docintel.normalize import resolve_fund

    with session_scope() as s:
        d1 = Document(source="t", source_id="1", name="alpha_letter.pdf", mime_type="", content_hash="1", status="processed",
                      as_of_date=date(2026, 3, 31),
                      text="=== Page 1 ===\nAlpha Fund monthly letter.\n\n=== Page 2 ===\nThe manager added to Japanese "
                           "equities and trimmed duration ahead of the central bank meeting.")
        d2 = Document(source="t", source_id="2", name="beta_factsheet.pdf", mime_type="", content_hash="2", status="processed",
                      as_of_date=date(2026, 3, 31), text="=== Page 1 ===\nBeta Credit Fund factsheet. Spreads tightened.")
        s.add_all([d1, d2])
        s.flush()
        a = resolve_fund(s, "Alpha Fund")
        b = resolve_fund(s, "Beta Credit Fund")

        def f(doc, fund, metric, d, v, text=None):
            s.add(Fact(document=doc, fund_id=fund.id, metric=metric, period_end=d, value=v, text_value=text,
                       value_as_printed=str(v), source_quote="q", page=1, status="accepted", checks={}))

        for m, (va, vb) in enumerate([(0.02, 0.01), (-0.03, 0.005), (0.01, 0.012)], start=1):
            d = date(2026, m, [31, 28, 31][m - 1])
            f(d1, a, "monthly_return", d, va)
            f(d2, b, "monthly_return", d, vb)
        f(d1, a, "strategy", date(2026, 3, 31), 0, "global_macro")
        f(d2, b, "strategy", date(2026, 3, 31), 0, "credit")
        f(d1, a, "management_fee_rate", date(2026, 3, 31), 0.02)
        f(d2, b, "management_fee_rate", date(2026, 3, 31), 0.0125)


def test_query_data_lists_ranked_values_with_filters(db):
    from docintel.explore import tool_query_data

    _seed()
    r = tool_query_data("monthly_return", order="asc", limit=2).data
    assert [x["value"] for x in r["rows"]] == [-0.03, 0.005] and r["matching_values"] == 6 and r["truncated"]
    neg = tool_query_data("monthly_return", max_value=0).data
    assert [(x["fund"], x["display"]) for x in neg["rows"]] == [("Alpha Fund", "-3.00%")]
    cheap = tool_query_data("management_fee_rate", max_value=0.015).data
    assert [x["fund"] for x in cheap["rows"]] == ["Beta Credit Fund"]


def test_query_data_groups_and_aggregates_in_code(db):
    from docintel.explore import tool_query_data

    _seed()
    mean = tool_query_data("monthly_return", group_by="fund", agg="mean").data
    assert [x["group"] for x in mean["rows"]] == ["Beta Credit Fund", "Alpha Fund"]
    assert abs(mean["rows"][1]["value"] - 0.0) < 1e-12 and mean["rows"][0]["cite"].startswith("[F")
    comp = tool_query_data("monthly_return", group_by="fund", agg="compound").data
    alpha = next(x for x in comp["rows"] if x["group"] == "Alpha Fund")
    assert abs(alpha["value"] - (1.02 * 0.97 * 1.01 - 1)) < 1e-9 and alpha["months"] == 3
    by_strat = tool_query_data("monthly_return", group_by="strategy", agg="count").data
    assert {x["group"]: x["value"] for x in by_strat["rows"]} == {"global_macro": 3, "credit": 3}
    credit = tool_query_data("monthly_return", strategy="credit", group_by="fund", agg="max").data
    assert credit["rows"][0]["group"] == "Beta Credit Fund" and credit["rows"][0]["at"]["period_end"] == "2026-03-31"
    bad = tool_query_data("management_fee_rate", agg="compound").data
    assert "error" in bad


def test_a_month_stored_under_two_share_classes_counts_once(db):
    from docintel.db import Document, Fact, Fund, session_scope
    from docintel.explore import tool_query_data
    from sqlalchemy import select

    _seed()
    with session_scope() as s:  # an admin export repeats Alpha's March return under a share class
        doc = Document(source="t", source_id="3", name="admin.csv", mime_type="", content_hash="3", status="processed")
        s.add(doc)
        s.flush()
        fid = s.scalar(select(Fund.id).where(Fund.name == "Alpha Fund"))
        s.add(Fact(document=doc, fund_id=fid, share_class="Class A", metric="monthly_return", period_end=date(2026, 3, 31),
                   value=0.01, value_as_printed="1.00%", source_quote="q", page=1, status="accepted", checks={}))
    by_fund = {r["group"]: r for r in tool_query_data("monthly_return", group_by="fund", agg="count").data["rows"]}
    assert by_fund["Alpha Fund"]["value"] == 3
    assert len(tool_query_data("monthly_return", funds=["Alpha"]).data["rows"]) == 3
    assert len(tool_query_data("monthly_return", funds=["Alpha"], group_by="share_class", agg="count").data["rows"]) == 2


def test_charts_are_built_in_code(db):
    from docintel.explore import tool_chart

    _seed()
    line = tool_chart("line", "monthly_return", cumulative=True).data
    c = line["chart"]
    assert c["type"] == "line" and c["series"] == ["Alpha Fund", "Beta Credit Fund"]
    assert c["points"][0] == {"x": "2025-12", "Alpha Fund": 100.0, "Beta Credit Fund": 100.0}
    assert c["points"][-1]["Alpha Fund"] == round(100 * 1.02 * 0.97 * 1.01, 2)
    assert line["series"]["Alpha Fund"]["cumulative_return_display"] == "-0.07%"
    bar = tool_chart("bar", "monthly_return", group_by="fund", agg="mean").data["chart"]
    assert bar["unit"] == "%" and bar["bars"][0] == {"label": "Beta Credit Fund", "value": 0.9, "display": "+0.90%"}
    assert "error" in tool_chart("line", "strategy").data


def test_keyword_search_ranks_passages_and_returns_the_passage(db):
    from docintel.explore import search_text
    from docintel.query import tool_search_documents

    _seed()
    hits = search_text("japanese equities")
    assert hits[0]["document"] == "alpha_letter.pdf" and hits[0]["page"] == 2 and "[[" in hits[0]["snippet"]
    assert hits[0]["matched_by"] == ["keyword"]
    r = tool_search_documents("Alpha Fund duration").data
    assert r["results"][0]["page"] == 2 and "trimmed duration" in r["results"][0]["passage"]
    assert r["searched_by"] == ["keyword"] and "keyword search" in r["warning"]  # no embedder in tests: says so
    assert search_text("spread")[0]["document"] == "beta_factsheet.pdf"  # stemmed: spread ~ spreads
    assert search_text("") == []


def test_followups_fall_back_to_rules_without_a_model(db, monkeypatch):
    from docintel import explore

    monkeypatch.setattr(llm, "parse", lambda **kw: (_ for _ in ()).throw(RuntimeError("no key")))
    out = explore.suggest_followups("Which fund did best in March?", "Beta did.",
                                    [{"tool": "rank_funds", "input": {"metric": "monthly_return"},
                                      "output": {"ranking": [{"fund": "Beta Credit Fund"}]}}])
    assert out["source"] == "rules" and len(out["questions"]) == 3
    assert any("Beta Credit Fund" in q for q in out["questions"])


class Block:
    def __init__(self, **kw):
        self.__dict__.update(kw)


class Turn:
    def __init__(self, content, stop_reason):
        self.content, self.stop_reason = content, stop_reason


class FollowUpChat:
    """Second question in a chat: checks the earlier turn was sent, charts, then answers from the tool."""

    def __init__(self):
        self.first_messages = None

    def chat(self, *, model, system, messages, tools, effort="low"):
        stats = CallStats(model, 5, 500, 50)
        if self.first_messages is None:
            self.first_messages = [m["content"] for m in messages]
            return Turn([Block(type="tool_use", id="t1", name="chart",
                               input={"kind": "line", "metric": "monthly_return", "funds": ["Alpha"], "cumulative": True})],
                        "tool_use"), stats
        return Turn([Block(type="text", text="Alpha's cumulative return is -0.07% over the three months (chart below).")],
                    "end_turn"), stats


def test_a_follow_up_sees_the_earlier_turn_and_emits_progress(db):
    from docintel import query

    _seed()
    fake, events = FollowUpChat(), []
    llm.set_client(fake)
    try:
        ans = query.ask("Chart it", history=[{"question": "How did Alpha do?", "answer": "Alpha returned +1.00% in March."}],
                        on_event=events.append)
    finally:
        llm.set_client(None)
    assert fake.first_messages == ["How did Alpha do?", "Alpha returned +1.00% in March.", "Chart it"]
    assert events == [{"type": "tool", "tool": "chart", "input": {"kind": "line", "metric": "monthly_return",
                                                                   "funds": ["Alpha"], "cumulative": True}}]
    assert not ans.unverified and ans.numbers_checked == 1 and ans.trace[0]["output"]["chart"]["type"] == "line"
    assert ans.fact_ids  # the chart's inputs are the answer's sources


def test_popular_questions_come_from_what_people_ask(db):
    from docintel import explore, trace

    for q in ["Best fund in March?", "best fund in march", "Any red flags?"]:
        with trace.start("ask", q) as t:
            t.event("question")
    pop = explore.popular_questions()
    assert pop[0] == {"question": "best fund in march", "asked": 2} and pop[1]["asked"] == 1


def test_search_and_suggestion_endpoints(db):
    from fastapi.testclient import TestClient

    from api.server import app

    _seed()
    c = TestClient(app)
    r = c.get("/api/search", params={"q": "alpha"}).json()
    assert r["funds"][0]["fund"] == "Alpha Fund" and r["documents"][0]["document"] == "alpha_letter.pdf"
    s = c.get("/api/ask/suggestions").json()
    assert len(s["questions"]) == 6
