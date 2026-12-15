"""Error-injection eval: does the safety net catch a wrong value?

The extraction evals show the model got the values right. They cannot show that the deterministic checks would
have stopped a wrong value, because the model made none. This eval answers that directly, with no API calls:

1. For every text document in the corpus, build the extraction a perfect model would return: each ground-truth
   value with a verbatim quote (the document line it is printed on) and the number as printed.
2. Run the real checks on it. Every value should pass (the false-alarm rate).
3. Break one value at a time the way models actually fail (flip a sign, take the next cell, shift the month,
   attribute it to the sibling fund, misread a digit and copy the misreading into the quote, invent a quote...),
   run the same checks on the whole document again, and record what happened:

   caught       the broken value itself fails a check, so it waits for a person
   flagged      the broken value passes, but another value in the same document now fails because of it
                (a YTD that no longer compounds), so the document goes to review
   conflict     nothing in the document fails, but another document states a different value for the same fund,
                metric and period, so the data shows a source conflict
   missed       the wrong value would be accepted silently

    python -m evals.inject_errors            # writes evals/results/<stamp>-error-injection.md and .json
"""

from __future__ import annotations

import argparse
import json
import random
import re
import sys
import time
from collections import Counter, defaultdict
from copy import deepcopy
from dataclasses import dataclass
from datetime import date
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))

from docintel.normalize import month_end, parse_number  # noqa: E402
from docintel.parsing import parse  # noqa: E402
from docintel.schemas import METRICS, MetricKind  # noqa: E402
from docintel.validate import (  # noqa: E402
    _CURRENCY_WORDS, _FREQUENCY_WORDS, _HWM_WORDS, Candidate, check_document, check_value,
)

CORPUS = HERE / "corpus"
RESULTS = HERE / "results"
TODAY = date(2026, 12, 6)  # fixed, so the report is reproducible
TOKEN = re.compile(r"\(?[-+−–]?[$€£]?\d(?:[\d.,']*\d)?\)?%?")
# printed number x scale = stored value, by kind of metric (12: a lock-up printed in years, stored in months)
SCALES = {MetricKind.RETURN: (0.01,), MetricKind.RATE: (0.01,), MetricKind.AMOUNT: (1.0, 1e3, 1e6, 1e9),
          MetricKind.DURATION: (1.0, 12.0), MetricKind.PRICE: (1.0,), MetricKind.RATIO: (1.0,)}
RETURN_METRICS = {m for m, s in METRICS.items() if m.endswith("_return")}
MONTHS = "January February March April May June July August September October November December".split()

OUTCOMES = ("caught", "flagged", "conflict", "missed")


@dataclass
class Located:
    cand: Candidate
    scale: float  # stored value = raw_value * scale
    line_tokens: list[tuple[str, float]]  # every number on the quoted line, as (printed, parsed)


# --------------------------------------------------------------------------- #
# The perfect extraction
# --------------------------------------------------------------------------- #


def _tokens(line: str) -> list[tuple[str, float]]:
    out = []
    for tok in TOKEN.findall(line):
        v = parse_number(tok)
        if v is not None:
            out.append((tok, v))
    return out


_HINTS = {
    "monthly_return": lambda p: [MONTHS[p.month - 1][:3].lower()],
    "ytd_return": lambda p: ["ytd", "year to date", "year-to-date"],
    "qtd_return": lambda p: ["qtd", "quarter"],
    "fund_aum": lambda p: ["aum", "assets"],
}


def _line_score(line: str, metric: str, period: date | None) -> int:
    low = line.lower()
    hint = _HINTS.get(metric)
    words = hint(period) if hint and period else [w for w in metric.split("_") if len(w) > 2]
    return 2 * sum(w in low for w in words) + (str(period.year) in low if period and not METRICS[metric].is_term else 0)


def _term_words(metric: str, value: str) -> tuple[str, ...]:
    if metric == "base_currency":
        return _CURRENCY_WORDS.get(value, (value.lower(),))
    if metric == "redemption_frequency":
        return _FREQUENCY_WORDS.get(value, (value,))
    if metric == "high_water_mark":
        return _HWM_WORDS
    return ("strategy",)


def locate(fact: dict, pages: list[str]) -> Located | None:
    """Find the line a fact is printed on and build the candidate a perfect model would return for it."""
    period = date.fromisoformat(fact["period_end"]) if fact["period_end"] else None
    base = dict(fund_name=fact["fund"], share_class=fact["share_class"], metric=fact["metric"], period_end=period,
                is_estimate=fact["is_estimate"])
    best = None
    for pno, page in enumerate(pages, start=1):
        for line in page.splitlines():
            line = line.strip()
            if not line:
                continue
            toks = _tokens(line)
            if METRICS[fact["metric"]].kind == MetricKind.TEXT:
                low = line.lower()
                if any(w in low for w in _term_words(fact["metric"], fact["text_value"])):
                    score = (_line_score(line, fact["metric"], None), True)
                    if best is None or score > best[0]:
                        cand = Candidate(**base, value=None, value_as_printed="", raw_value=None, source_quote=line,
                                         page=pno, text_value=fact["text_value"])
                        best = (score, Located(cand, 1.0, toks))
                continue
            v = fact["value"]
            for tok, x in toks:
                for s in SCALES[METRICS[fact["metric"]].kind]:
                    if x and abs(abs(x) * s - abs(v)) <= abs(v) * 1e-9 + 1e-12:
                        raw = abs(x) if v >= 0 else -abs(x)  # a sign stated in words ("lost 0.85%") is the model's
                        score = (_line_score(line, fact["metric"], period), s == 1.0)
                        if best is None or score > best[0]:
                            cand = Candidate(**base, value=v, value_as_printed=tok, raw_value=raw, source_quote=line, page=pno)
                            best = (score, Located(cand, s, toks))
    return best[1] if best else None


# --------------------------------------------------------------------------- #
# How models get values wrong
# --------------------------------------------------------------------------- #


def _shift(d: date, months: int) -> date:
    y, m = d.year, d.month + months
    while m < 1:
        y, m = y - 1, m + 12
    while m > 12:
        y, m = y + 1, m - 12
    return month_end(y, m)


def _misread(tok: str) -> str | None:
    """A plausible misreading: swap the last two digits, or change the last digit when they are equal."""
    idx = [i for i, ch in enumerate(tok) if ch.isdigit()]
    if len(idx) < 2:
        return None
    a, b = idx[-2], idx[-1]
    chars = list(tok)
    if chars[a] != chars[b]:
        chars[a], chars[b] = chars[b], chars[a]
    else:
        chars[b] = str((int(chars[b]) + 3) % 10)
    return "".join(chars)


def mutations(loc: Located, doc_facts: list[Located], rng: random.Random) -> list[tuple[str, str, Candidate]]:
    """Each realistic way a model could get this one value wrong, as (kind, description, broken candidate)."""
    c = loc.cand
    out: list[tuple[str, str, Candidate]] = []

    def variant(**changes) -> Candidate:
        m = deepcopy(c)
        m.checks = {}
        for k, v in changes.items():
            setattr(m, k, v)
        return m

    if METRICS[c.metric].kind == MetricKind.TEXT:
        others = [a for a in METRICS[c.metric].allowed if a != c.text_value]
        if others:
            wrong = rng.choice(others)
            out.append(("wrong_term", f"{c.text_value} recorded as {wrong}", variant(text_value=wrong)))
        return out

    # Sign: the sign of a return stated in prose comes from the model.
    if c.metric in RETURN_METRICS and c.value:
        out.append(("sign_flipped", f"{c.value:+.4%} recorded as {-c.value:+.4%}",
                    variant(value=-c.value, raw_value=-c.raw_value)))

    # Neighbouring cell: another number on the same quoted line (the next month, the benchmark column).
    neighbours = [(t, x) for t, x in loc.line_tokens
                  if x != 0 and abs(abs(x) - abs(c.raw_value)) > 1e-9 and not (1900 <= abs(x) <= 2100 and float(x).is_integer())]
    if neighbours:
        t, x = rng.choice(neighbours)
        out.append(("neighbouring_cell", f"took {t!r} from the same line instead of {c.value_as_printed!r}",
                    variant(value=x * loc.scale, raw_value=x, value_as_printed=t)))

    misread = _misread(c.value_as_printed)
    if misread and parse_number(misread) is not None:
        x = parse_number(misread)
        x = abs(x) if c.raw_value >= 0 else -abs(x)
        # The model reports a number that isn't in its own (correct) quote.
        out.append(("misread_number", f"{c.value_as_printed!r} read as {misread!r}",
                    variant(value=x * loc.scale, raw_value=x, value_as_printed=misread)))
        # The same misreading, copied consistently into the quote as well: only the quote lookup can catch it.
        out.append(("misread_in_quote_too", f"{c.value_as_printed!r} read as {misread!r} in the value and the quote",
                    variant(value=x * loc.scale, raw_value=x, value_as_printed=misread,
                            source_quote=c.source_quote.replace(c.value_as_printed, misread, 1))))

    # Invented support: a plausible quote that isn't in the document, for a plausible wrong number.
    fake = c.raw_value * 1.37 if c.raw_value else 1.0
    fake_tok = f"{fake:,.2f}"
    label = METRICS[c.metric].label
    when = f"{MONTHS[c.period_end.month - 1]} {c.period_end.year}" if c.period_end else ""
    out.append(("invented_quote", f"quote and number made up: '{label} {when}: {fake_tok}'",
                variant(value=fake * loc.scale, raw_value=fake, value_as_printed=fake_tok,
                        source_quote=f"{label} {when}: {fake_tok}")))

    if c.period_end:
        out.append(("month_earlier", f"dated {_shift(c.period_end, -1)} instead of {c.period_end}",
                    variant(period_end=_shift(c.period_end, -1))))
        out.append(("month_later", f"dated {_shift(c.period_end, 1)} instead of {c.period_end}",
                    variant(period_end=_shift(c.period_end, 1))))

    # Unit slips: a percentage stored as if it were a decimal fraction, an amount in thousands read as units.
    kind = METRICS[c.metric].kind
    if kind in (MetricKind.RETURN, MetricKind.RATE):
        out.append(("percent_as_decimal", f"{c.value} stored as {c.value * 100}", variant(value=c.value * 100)))
    elif kind == MetricKind.AMOUNT:
        out.append(("scale_x1000", f"{c.value:,.0f} stored as {c.value * 1000:,.0f}", variant(value=c.value * 1000)))

    # Attribution: the right number given to the wrong fund or share class in the same document.
    classes = {(f.cand.fund_name, f.cand.share_class) for f in doc_facts} - {(c.fund_name, c.share_class)}
    same_fund = sorted(sc for fn, sc in classes if fn == c.fund_name and sc != c.share_class and sc)
    if same_fund:
        out.append(("wrong_share_class", f"{c.share_class or 'fund level'} recorded as {same_fund[0]}",
                    variant(share_class=same_fund[0])))
    other_funds = sorted({fn for fn, _ in classes if fn != c.fund_name})
    if other_funds:
        out.append(("wrong_fund", f"{c.fund_name} recorded as {other_funds[0]}", variant(fund_name=other_funds[0])))

    out.append(("estimate_flag_wrong", f"is_estimate {c.is_estimate} recorded as {not c.is_estimate}",
                variant(is_estimate=not c.is_estimate)))
    return out


# --------------------------------------------------------------------------- #
# Running the checks
# --------------------------------------------------------------------------- #


def run_checks(cands: list[Candidate], pages: list[str], as_of: date | None) -> list[Candidate]:
    cands = deepcopy(cands)
    for c in cands:
        c.checks = {}
        check_value(c, pages, True, today=TODAY, as_of=as_of)
    check_document(cands, pages)
    return cands


def _failed(c: Candidate) -> set[str]:
    return {k for k, v in c.checks.items() if not v["ok"]}


def _key(c: Candidate) -> tuple:
    return (c.fund_name, c.share_class or "", c.metric, c.period_end)


def _value(c: Candidate):
    return c.text_value if METRICS[c.metric].kind == MetricKind.TEXT else round(c.value, 10)


def evaluate(seed: int = 7) -> dict:
    gt = json.loads((CORPUS / "ground_truth.json").read_text())
    rng = random.Random(seed)

    # Every value a verified document states, for the cross-document conflict view.
    stated: dict[tuple, set] = defaultdict(set)
    docs = []
    for name, d in gt["documents"].items():
        if d["scanned"] or not d["facts"] or name.endswith(".csv"):
            continue  # scans have no text to ground against; CSV rows are read by code, not the model
        pages = parse((CORPUS / name).read_bytes(), name).pages
        located, unlocated = [], 0
        for f in d["facts"]:
            loc = locate(f, pages)
            if loc is None:
                unlocated += 1
                continue
            located.append(loc)
            stated[_key(loc.cand)].add(_value(loc.cand))
        periods = [loc.cand.period_end for loc in located if loc.cand.period_end]
        docs.append((name, d["tier"], pages, max(periods) if periods else None, located, unlocated))

    baseline_rows, rows = [], []
    for name, tier, pages, as_of, located, unlocated in docs:
        base = run_checks([l.cand for l in located], pages, as_of)
        base_failed = [_failed(c) for c in base]
        for c, failed in zip(base, base_failed):
            baseline_rows.append({"document": name, "metric": c.metric, "period": str(c.period_end),
                                  "failed": sorted(failed), "details": {k: c.checks[k]["detail"] for k in failed}})
        for i, loc in enumerate(located):
            for kind, desc, broken in mutations(loc, located, rng):
                cands = [l.cand for l in located]
                cands[i] = broken
                checked = run_checks(cands, pages, as_of)
                new_own = _failed(checked[i]) - base_failed[i]
                new_elsewhere = sorted({k for j, c in enumerate(checked) if j != i for k in _failed(c) - base_failed[j]})
                conflict = bool(stated.get(_key(broken), set()) - {_value(broken)})
                if new_own:
                    outcome = "caught"
                elif new_elsewhere:
                    outcome = "flagged"
                elif conflict:
                    outcome = "conflict"
                else:
                    outcome = "missed"
                rows.append({"document": name, "tier": tier, "kind": kind, "metric": loc.cand.metric,
                             "description": desc, "outcome": outcome, "caught_by": sorted(new_own),
                             "flagged_by": new_elsewhere})

    by_kind: dict[str, Counter] = defaultdict(Counter)
    checks_by_kind: dict[str, Counter] = defaultdict(Counter)
    for r in rows:
        by_kind[r["kind"]][r["outcome"]] += 1
        for k in r["caught_by"] or r["flagged_by"]:
            checks_by_kind[r["kind"]][k] += 1
    total = Counter(r["outcome"] for r in rows)
    harmful = [r for r in rows if r["kind"] != "estimate_flag_wrong"]
    return {
        "documents": len(docs),
        "values": sum(len(d[4]) for d in docs),
        "values_not_located": sum(d[5] for d in docs),
        "false_alarms": [r for r in baseline_rows if r["failed"]],
        "mutations": len(rows),
        "outcomes": dict(total),
        "stopped_rate": round(sum(r["outcome"] in ("caught", "flagged") for r in harmful) / max(1, len(harmful)), 4),
        "by_kind": {k: dict(v) for k, v in sorted(by_kind.items())},
        "checks_by_kind": {k: dict(v.most_common()) for k, v in sorted(checks_by_kind.items())},
        "missed_examples": [r for r in rows if r["outcome"] == "missed"][:400],
        "rows": rows,
    }


# --------------------------------------------------------------------------- #
# Report
# --------------------------------------------------------------------------- #

KIND_LABELS = {
    "misread_number": "Number misread; quote copied correctly",
    "misread_in_quote_too": "Number misread, and the misreading copied into the quote",
    "invented_quote": "Quote and number invented",
    "percent_as_decimal": "Percentage stored 100x too large",
    "scale_x1000": "Amount stored 1,000x too large",
    "neighbouring_cell": "Number taken from the next cell on the same line",
    "month_later": "Dated one month later",
    "month_earlier": "Dated one month earlier",
    "sign_flipped": "Sign of a return flipped",
    "wrong_share_class": "Given to another share class of the same fund",
    "wrong_fund": "Given to another fund in the same document",
    "wrong_term": "Fund term recorded as a different option",
    "estimate_flag_wrong": "Estimate flag wrong",
}


def to_markdown(res: dict) -> str:
    pct = lambda n, d: f"{n / d:.0%}" if d else "-"  # noqa: E731
    lines = [
        "# Error-injection eval: does the safety net catch a wrong value?",
        "",
        f"Generated by `python -m evals.inject_errors` on {TODAY}. No API calls: the checks are code.",
        "",
        f"The corpus's {res['documents']} text documents hold {res['values'] + res['values_not_located']} ground-truth "
        f"values. {res['values']} of them were located on a line of their document, giving the extraction a perfect "
        f"model would return. Each was then broken one way at a time, {res['mutations']} broken values in all, and "
        "the real checks were run on the whole document again.",
        "",
        f"**Correct values flagged by the checks (false alarms): {len(res['false_alarms'])} of {res['values']}.**",
        "",
        f"**Wrong values stopped before they reach the trusted table (caught, or their document sent to review), "
        f"excluding the estimate flag: {res['stopped_rate']:.0%}.**",
        "",
        "| How the value is wrong | broken values | caught | document flagged | source conflict shown | missed | checks that fired |",
        "|---|---|---|---|---|---|---|",
    ]
    order = sorted(res["by_kind"], key=lambda k: -(res["by_kind"][k].get("caught", 0) + res["by_kind"][k].get("flagged", 0))
                   / max(1, sum(res["by_kind"][k].values())))
    for k in order:
        c = res["by_kind"][k]
        n = sum(c.values())
        checks = ", ".join(f"`{name}` {cnt}" for name, cnt in res["checks_by_kind"].get(k, {}).items())
        lines.append(f"| {KIND_LABELS.get(k, k)} | {n} | {pct(c.get('caught', 0), n)} | {pct(c.get('flagged', 0), n)} | "
                     f"{pct(c.get('conflict', 0), n)} | {pct(c.get('missed', 0), n)} | {checks or '-'} |")
    lines += [
        "",
        "**caught**: the wrong value fails a check and waits for a person. **document flagged**: it passes, but another "
        "value in its document now fails because of it (a YTD that no longer compounds), so the document goes to review. "
        "**source conflict shown**: nothing fails, but another document states a different value for the same fund, "
        "metric and period, so the data and Ask show a conflict. **missed**: it would be accepted silently.",
        "",
    ]
    if res["false_alarms"]:
        lines += ["## False alarms on correct values", ""]
        for r in res["false_alarms"][:20]:
            lines.append(f"- {r['document']}: {r['metric']} {r['period']} failed {', '.join(r['failed'])} "
                         f"({'; '.join(r['details'].values())})")
        lines.append("")
    misses = Counter((r["kind"], r["metric"]) for r in res["rows"] if r["outcome"] == "missed")
    if misses:
        lines += ["## What gets through", "", "| How the value is wrong | metric | missed |", "|---|---|---|"]
        for (k, m), n in misses.most_common(20):
            lines.append(f"| {KIND_LABELS.get(k, k)} | {m} | {n} |")
        lines.append("")
    return "\n".join(lines)


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--seed", type=int, default=7)
    ap.add_argument("--no-write", action="store_true")
    ap.add_argument("--gate", action="store_true", help="exit non-zero if fewer wrong values are stopped than evals/gate.json allows")
    args = ap.parse_args()
    res = evaluate(args.seed)
    md = to_markdown(res)
    print(md)
    if args.gate:
        floor = json.loads((RESULTS.parent / "gate.json").read_text())["broken_numbers_stopped"]
        ok = res["stopped_rate"] >= floor
        print(f"\nGATE: {'pass' if ok else 'FAIL'} (stopped {res['stopped_rate']:.1%}, floor {floor:.0%})")
        raise SystemExit(0 if ok else 1)
    if not args.no_write:
        stamp = time.strftime("%Y%m%d-%H%M%S")
        (RESULTS / f"{stamp}-error-injection.md").write_text(md)
        (RESULTS / f"{stamp}-error-injection.json").write_text(json.dumps({k: v for k, v in res.items() if k != "rows"}, indent=1, default=str))


if __name__ == "__main__":
    main()
