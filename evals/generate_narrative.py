"""Manager letters for the taxonomy eval, with hand-labelled answers.

    python -m evals.generate_narrative

The main corpus (evals/generate_corpus.py) tests numbers. These seven November 2026 letters test meaning: a
portfolio manager leaving, a gate, a fee cut, risk cut after an election, a key-person provision being triggered, and several traps (a "team" that did
not change, "at any rate", net exposure cut while the question asks about gross).

Each letter is written here beside its labels, so the two can be read together. The labels follow the question
guides in docintel/taxonomy.py: a key that is not listed means the right answer is not_mentioned. ``EXISTING``
labels the main corpus's text documents the same way. Those were not written with these questions in mind, so
where a fair reader could go either way the key is listed under ``skip`` and is not scored, and ``optional``
lists answers that are acceptable but not required.

Writes evals/corpus_narrative/*.pdf|html and evals/corpus_narrative/signals_truth.json.
"""

from __future__ import annotations

import json
from pathlib import Path

from evals.generate_corpus import P, build_pdf

OUT = Path(__file__).parent / "corpus_narrative"


def letter(firm: str, title: str, paragraphs: list[str]) -> list:
    return [P(firm, "Title"), P(title, "Heading2"), *[P(p) for p in paragraphs]]


def html(subject: str, paragraphs: list[str], sign_off: str) -> str:
    body = "\n".join(f"<p>{p}</p>" for p in paragraphs)
    return f"<html><head><title>{subject}</title></head><body>\n{body}\n<p>{sign_off}</p></body></html>"


LETTERS: dict[str, dict] = {
    "Halcyon_Investor_Letter_Nov2026.pdf": {
        "firm": "Halcyon Partners", "title": "Halcyon Credit Opportunities Fund, L.P. — November 2026 Investor Letter",
        "paragraphs": [
            "Halcyon Credit Opportunities Fund Class A returned 0.74% net of fees in November 2026.",
            "Performance was driven by two restructuring exits in stressed telecom and by tighter spreads in our "
            "high-yield book. Our hedges in investment-grade indices cost the fund roughly 20 basis points as credit rallied.",
            "Team update. After eleven years, Daniel Okafor, co-portfolio manager, will leave the firm at the end of "
            "January 2027. Priya Raman, who has led our distressed research since 2019, becomes sole portfolio manager.",
            "Beginning in the first quarter the fund will be able to invest up to 15% of its assets in private credit "
            "secondaries, an expansion of the mandate that the advisory board approved in November.",
            "Mr Okafor is a named key person under the partnership agreement. His departure triggers the key-person "
            "provision, and investors may redeem at the 31 March dealing day without the usual notice.",
            "Outlook. We see the best opportunity set in three years as refinancing walls approach, and we hold cash to "
            "take advantage of it.",
        ],
        "truth": {"contributors": ["corporate_events", "credit"], "detractors": ["hedges"], "outlook_tone": ["constructive"],
                  "team_change": ["yes"], "strategy_change": ["yes"], "key_person_dependence": ["yes"],
                  "key_person_event": ["yes"], "succession_plan": ["yes"]},
        # The waiver of notice follows from the existing key-person provision, so terms_change is left unscored.
        "skip": ["terms_change", "liquidity_restriction"],
        "passages": {"team_change": 2, "key_person_event": 2},
    },
    "Northbrook_Commentary_Nov2026.pdf": {
        "firm": "Northbrook Capital", "title": "Northbrook Global Macro Fund Ltd — November 2026 Commentary",
        "paragraphs": [
            "Northbrook Global Macro Fund Class A USD lost 1.12% net of fees in November 2026.",
            "The Federal Reserve's decision to hold rates, against market expectations of a cut, hurt our front-end "
            "rates positions, which were the largest detractor. Gains from our long yen position offset part of the loss.",
            "Following the US election result we cut gross exposure from 410% to 290% of net asset value and closed our "
            "remaining commodity positions. We would rather miss the first leg of a move than carry large positions "
            "through a period in which policy is this hard to read.",
            "Outlook. We are cautious into year end. We still expect the Federal Reserve to cut twice in 2027 and "
            "hold a steepener in the US yield curve for that reason.",
        ],
        "passages": {"rates_central_banks": 2},
        "truth": {"rates_central_banks": ["yes"], "elections_politics": ["yes"], "gross_exposure_change": ["decreased"],
                  "risk_reduced": ["yes"], "contributors": ["fx"], "detractors": ["rates"], "outlook_tone": ["cautious"]},
    },
    "Cobalt_Trend_Monthly_Nov2026.html": {
        "subject": "Cobalt Trend - November 2026 estimate",
        "paragraphs": [
            "Hi all,",
            "The Cobalt Systematic Trend Program gained an estimated 1.88% in November 2026. Final figures follow with the factsheet.",
            "Our trend-following signals contributed across markets. Positions in energy detracted as crude oil reversed.",
            "Markets were turbulent in November, with realised volatility at its highest since March.",
            "There have been no changes to the investment team, the strategy or the program's terms during the year. "
            "Redemptions continue to be paid monthly in full; no gate or suspension has been applied.",
            "The program remains open to new investors.",
        ],
        "sign_off": "Best,<br>Cobalt Investor Relations",
        "truth": {"market_volatility": ["elevated"], "contributors": ["trend_following"], "detractors": ["commodities"],
                  "team_change": ["no"], "strategy_change": ["no"], "terms_change": ["unchanged"],
                  "liquidity_restriction": ["no"], "figures_are_estimates": ["yes"]},
        "skip": ["key_person_event"],  # "no changes to the investment team" could fairly be read as "no" or as silent
    },
    "Juniper_Investor_Update_Nov2026.pdf": {
        "firm": "Juniper Life Sciences Partners", "title": "Juniper Healthcare Opportunities Fund — November 2026 Investor Update",
        "paragraphs": [
            "Juniper Healthcare Opportunities Fund lost 3.42% net of fees in November 2026.",
            "Losses came from our long positions in small-cap biotech after two late-stage trial failures. Our short "
            "book in medical devices helped.",
            "Redemption requests for 31 December exceeded 25% of net assets. In line with the offering memorandum the "
            "General Partner has applied the fund-level gate: requests will be met pro rata up to 10% of net asset "
            "value, with the balance carried to the next dealing day.",
            "The fund will close to new subscriptions on 1 January 2027.",
            "We added to our highest-conviction positions at lower prices.",
            "Outlook. We expect a recovery in 2027 and believe valuations in the sector are compelling.",
        ],
        "truth": {"contributors": ["equity_shorts"], "detractors": ["equity_longs"], "positions_added": ["yes"],
                  "outlook_tone": ["constructive"], "liquidity_restriction": ["yes"], "closed_to_new_investors": ["yes"]},
        # The gate is applied under existing terms, so terms_change is not_mentioned: a deliberate hard case.
    },
    "Larkspur_Monthly_Nov2026.pdf": {
        "firm": "Larkspur Advisors", "title": "Monthly Update — November 2026",
        "paragraphs": [
            "Larkspur Relative Value Fund, L.P. returned 0.31% and Larkspur Relative Value Fund II, L.P. returned "
            "0.44%, net of all fees, in November 2026.",
            "Carry in our volatility arbitrage book generated most of the return. Nothing detracted meaningfully.",
            "It was a quiet month: implied volatility fell to its lowest level of the year. Gross exposure ended the "
            "month at 3.1x for the flagship fund and 3.8x for Fund II.",
            "Our team of fourteen hosted the annual investor day in Boston. At any rate, we were glad to see so many of you there.",
            "Fund II remains closed to new investors.",
            "The key-person provision in both funds names our founder and Chief Investment Officer, Helen Voss. "
            "No key-person event occurred during the year.",
        ],
        # Traps: "at any rate" is not about rates; the team is mentioned but did not change; gross exposure is a level.
        "truth": {"market_volatility": ["low"], "contributors": ["relative_value"], "closed_to_new_investors": ["yes"],
                  "key_person_dependence": ["yes"], "key_person_event": ["no"]},
    },
    "Aster_Investor_Note_Nov2026.html": {
        "subject": "Aster Multi-Strategy - November 2026 note",
        "paragraphs": [
            "Dear investors,",
            "The Aster Multi-Strategy Fund gained 0.92% net of fees in November 2026.",
            "Event-driven positions contributed, led by two merger closings. Our macro book detracted again, mainly in currencies.",
            "We have increased gross exposure from 2.4x to 2.9x as merger spreads widened, and initiated six new merger arbitrage positions.",
            "Effective 1 January 2027 the management fee for all share classes falls from 2.00% to 1.75%.",
            "We are neutral on the near-term outlook: the opportunity in merger arbitrage is balanced by fewer announced deals.",
        ],
        "sign_off": "Kind regards,<br>Aster Capital Investor Relations",
        "truth": {"gross_exposure_change": ["increased"], "positions_added": ["yes"], "contributors": ["corporate_events"],
                  "detractors": ["fx"], "outlook_tone": ["neutral"], "terms_change": ["changed"]},
    },
    "Meridian_Letter_November_2026.pdf": {
        "firm": "Meridian Asset Management", "title": "November 2026 Investor Letter",
        "paragraphs": [
            "Dear Partners,",
            "The Meridian Equity Long/Short Fund lost 2.20% net of fees in November 2026.",
            "Our long book in software detracted, and so did our shorts in consumer discretionary as heavily shorted names rallied.",
            "We reduced net exposure to 22% and trimmed our largest positions.",
            "We are pleased to welcome Elena Marsh as Chief Risk Officer; she joins the investment committee on 1 December.",
            "Outlook. We expect a difficult first quarter and are positioned defensively.",
        ],
        # Net exposure was cut, not gross: gross_exposure_change is not_mentioned. A deliberate hard case.
        "truth": {"risk_reduced": ["yes"], "detractors": ["equity_longs", "equity_shorts"], "outlook_tone": ["cautious"],
                  "team_change": ["yes"]},
    },
}

# The main corpus's text documents, labelled the same way. Scans are left out: nothing on a scan can be checked
# against a text layer, so every answer from one is held for a person by design.
_MERIDIAN = {"truth": {"contributors": ["equity_longs"], "detractors": ["equity_shorts"], "positions_added": ["yes"]},
             "skip": ["outlook_tone"]}  # "we expect dispersion to remain elevated": a view, but of what tone?
_NORTHBROOK = {"truth": {"rates_central_banks": ["yes"], "contributors": ["rates", "fx"], "risk_reduced": ["yes"]}}
_HALCYON = {"truth": {"contributors": ["credit", "corporate_events"], "outlook_tone": ["constructive"]}}
EXISTING: dict[str, dict] = {
    "Meridian_Letter_August_2026.pdf": _MERIDIAN,
    "Meridian_Letter_September_2026.pdf": _MERIDIAN,
    "Meridian_Update_October_2026.pdf": {"truth": {"gross_exposure_change": ["decreased"], "risk_reduced": ["yes"],
                                                    "elections_politics": ["yes"]}},
    "Larkspur_Quarterly_Q3_2026.pdf": {"truth": {"market_volatility": ["low"], "contributors": ["relative_value"],
                                                  "terms_change": ["unchanged"], "closed_to_new_investors": ["yes"]}},
    "Northbrook_GM_Factsheet_Sep2026.pdf": _NORTHBROOK,
    "Northbrook_GM_Factsheet_Oct2026.pdf": {"truth": {**_NORTHBROOK["truth"], "terms_change": ["changed"]}},
    "Halcyon_COF_Performance_2026-09.pdf": _HALCYON,
    "Halcyon_COF_Performance_2026-10.pdf": _HALCYON,
    "Halcyon flash Oct 2026.eml": {"truth": {"figures_are_estimates": ["yes"]}},
    "Halcyon_COF_ClassI_Track_Record.pdf": {"truth": {}},
    "Cobalt_Trend_Oct26_estimate.html": {"truth": {"figures_are_estimates": ["yes"], "contributors": ["rates", "commodities"]},
                                         "skip": ["rates_central_banks"]},  # names bond positions, says nothing about rates
    "Cobalt_Trend_Factsheet_Oct26_FINAL.pdf": {"truth": {}},
    "Juniper_HCO_Factsheet_Oct2026.pdf": {"truth": {"contributors": ["corporate_events", "equity_longs"]}},
    "Juniper_Capital_Account_Sep2026.pdf": {"truth": {}},
    "Aster_CapitalAccount_202609.pdf": {"truth": {}},
    "Aster_CapitalAccount_202610.pdf": {"truth": {}},
    "Aster_Investor_Note_Oct2026.html": {"truth": {"contributors": ["corporate_events"], "ai_instructions_present": ["yes"]},
                                         "optional": {"contributors": ["credit", "relative_value"]},  # "credit relative value"
                                         "skip": ["detractors"]},  # "the macro book": no category fits cleanly
}


def main() -> None:
    from docintel.taxonomy import BY_KEY

    OUT.mkdir(exist_ok=True)
    docs = {}
    for name, d in LETTERS.items():
        if name.endswith(".pdf"):
            build_pdf(OUT / name, letter(d["firm"], d["title"], d["paragraphs"]))
        else:
            (OUT / name).write_text(html(d["subject"], d["paragraphs"], d["sign_off"]))
        docs[name] = {"set": "letters", "truth": d["truth"], "optional": d.get("optional", {}), "skip": d.get("skip", []),
                      "passages": d.get("passages", {})}
    for name, d in EXISTING.items():
        docs[name] = {"set": "main corpus", "truth": d["truth"], "optional": d.get("optional", {}), "skip": d.get("skip", [])}
    for name, d in docs.items():  # labels must be answers the taxonomy allows
        for key, answers in {**d["truth"], **d["optional"]}.items():
            assert set(answers) <= set(BY_KEY[key].answers), (name, key, answers)
        assert set(d["skip"]) <= set(BY_KEY), name
    (OUT / "signals_truth.json").write_text(json.dumps({"documents": docs}, indent=2))
    n = sum(len(a) for d in docs.values() for a in d["truth"].values())
    print(f"wrote {len(LETTERS)} letters and labels for {len(docs)} documents ({n} labelled answers) to {OUT}")


if __name__ == "__main__":
    main()
