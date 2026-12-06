"""Replay the answer check over answers Ask gave in committed eval runs, with no API calls.

The check (docintel.query.verify_answer) runs inside Ask on the tool results of that one answer. Those results are not
stored in the reports, so this replay rebuilds them from ground truth in two ways:

  every tool   the outputs of every tool for every fund at once. Far more numbers than one answer ever sees, so a
               flag here is a real false alarm, and the catch rate is a floor.
  likely tools the tools that question would call, for the funds it names. Close to what Ask sees.

For each answer it reports false alarms, then changes one number at a time and reports how often the check notices.

    python -m evals.answer_check evals/results/<run>.md ...
"""

from __future__ import annotations

import json
import os
import re
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent

KEYWORDS = {
    "fund_terms": ("fee", "lock", "notice", "liquid", "term", "strategy", "currency", "cheap"),
    "alerts": ("alert", "worry", "outflow", "revis", "flag", "look at", "changed"),
    "reported_vs_computed": ("consistent", "reported"),
    "compare_funds": ("sharpe", "volatil", "drawdown", "risk", "compare"),
    "correlation": ("correlat", "diversif"),
}
METRICS = ("monthly_return", "ytd_return", "qtd_return", "fund_aum", "ending_balance", "max_drawdown", "sharpe_ratio")


def qa_rows(md: str) -> list[tuple[str, str]]:
    if "| question | correct |" not in md:
        return []
    rows = []
    for line in md.split("| question | correct |", 1)[1].splitlines()[2:]:
        if not line.startswith("| "):
            break
        cells = [c.strip() for c in line.strip().strip("|").split("|")]
        rows.append((cells[0], cells[-1]))
    return rows


def main() -> None:
    tmp = tempfile.mkdtemp(prefix="docintel-answer-check-")
    os.environ["DOCINTEL_DATA_DIR"], os.environ["DATABASE_URL"] = tmp, f"sqlite:///{tmp}/a.db"
    sys.path.insert(0, str(HERE.parent))
    from docintel import query as q
    from docintel.db import init_db
    from evals.run_evals import seed_truth

    init_db()
    seed_truth(json.loads((HERE / "corpus" / "ground_truth.json").read_text()))
    funds = [f["fund"] for f in q.TOOLS["list_funds"]().data["funds"]]

    def call(name, **kw):
        try:
            return q.TOOLS[name](**kw).data
        except Exception as e:  # noqa: BLE001
            return {"error": str(e)}

    every = [call(t) for t in ("list_funds", "compare_funds", "fund_terms", "alerts", "data_coverage", "reported_vs_computed", "correlation")]
    every += [call("fund_scorecard", fund=f) for f in funds] + [call("get_values", funds=[f], metric=m) for f in funds for m in METRICS]

    def likely(question: str, answer: str) -> list:
        low, named = question.lower(), [f for f in funds if f.split()[0].lower() in (question + " " + answer).lower()]
        out = [call("get_values", funds=[f], metric=m) for f in named for m in METRICS]
        out += [call(t, funds=named or None) for t, words in KEYWORDS.items() if any(w in low for w in words)]
        out += [call("fund_scorecard", fund=f) for f in named if any(w in low for w in ("sharpe", "volatil", "drawdown"))]
        if any(w in low for w in ("best", "worst", "highest", "lowest", "deepest")):
            out.append(call("list_funds"))
        m = re.search(r"(q[1-4]|calendar year-to-date|year-to-date).*?(20\d\d)", low)
        if m and named:
            y = m.group(2)
            start, end = {"q1": ("01", "03"), "q2": ("04", "06"), "q3": ("07", "09"), "q4": ("10", "12")}.get(m.group(1), ("01", "10"))
            out += [call("compound_return", fund=f, start_month=f"{y}-{start}", end_month=f"{y}-{end}") for f in named]
        return out

    files = sys.argv[1:] or sorted(str(p) for p in (HERE / "results").glob("*.md"))
    stats = {k: {"answers": 0, "flagged": 0, "changed": 0, "caught": 0, "flags": []} for k in ("every tool", "likely tools")}
    for fn in files:
        for question, answer in qa_rows(Path(fn).read_text()):
            pools = {"every tool": every, "likely tools": likely(question, answer)}
            for name, pool in pools.items():
                st = stats[name]
                st["answers"] += 1
                _, bad = q.verify_answer(answer, pool, question + " " + q.RULE_NUMBERS)
                if bad:
                    st["flagged"] += 1
                    st["flags"].append((Path(fn).stem, question, bad))
                for c in q.answer_claims(answer):
                    num = re.search(r"\d[\d,]*(?:\.\d+)?", c["text"]).group(0)
                    d = q._decimals(num)
                    new = f"{float(num.replace(',', '')) + (3 * 10 ** -d if d else 7):,.{d}f}"
                    _, bad2 = q.verify_answer(answer.replace(c["text"], c["text"].replace(num, new), 1), pool, question + " " + q.RULE_NUMBERS)
                    st["changed"] += 1
                    st["caught"] += bool(bad2)
    print("| tool results rebuilt from | answers | flagged (correct answers) | one number changed | caught |")
    print("|---|---|---|---|---|")
    for name, st in stats.items():
        print(f"| {name} | {st['answers']} | {st['flagged']} | {st['changed']} | {st['caught']} ({st['caught'] / max(1, st['changed']):.0%}) |")
    for name, st in stats.items():
        for run, question, bad in st["flags"]:
            print(f"- {name}: {run}: {question} -> {bad}")


if __name__ == "__main__":
    main()
