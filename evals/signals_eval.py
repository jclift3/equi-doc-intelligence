"""Grade the taxonomy layer: are the answers right, and does the checker stop the wrong ones?

    python -m evals.signals_eval                 # reader, judge and readout, live
    python -m evals.signals_eval --read-model X --judge-model Y

Three questions, each scored in code against hand labels (evals/generate_narrative.py):

1. **Answers.** Every text document is read; each accepted answer is compared with the label for that document
   and question. Reported: answers accepted, how many of those are wrong, how many labelled answers were found,
   and what the checker held.
2. **Planted wrong answers.** A run where the reader is right says nothing about the checker. So correct answers
   are broken on purpose (the opposite answer on the same quote, a real but unrelated sentence as the quote, an
   invented quote, an answer off the list, a true answer deleted) and put through the same checks.
3. **Readout.** The sentences written over the accepted answers: how many cite answers they were given, and how
   many were dropped by the check.
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import shutil
import tempfile
import time
from collections import Counter
from pathlib import Path

HERE = Path(__file__).resolve().parent
OPPOSITE = {"increased": "decreased", "decreased": "increased", "yes": "no", "no": "yes", "changed": "unchanged",
            "unchanged": "changed", "low": "elevated", "elevated": "low", "constructive": "cautious", "cautious": "constructive"}


def score(truth_docs: dict, rows_by_doc: dict[str, list[dict]]) -> dict:
    """``rows_by_doc``: document name -> stored answers ({key, answer, status}). Pure, so the tests cover it."""
    from docintel.taxonomy import NOT_MENTIONED, SIGNALS

    t = Counter()
    wrong, missed, held = [], [], []
    per_key = {s.key: Counter() for s in SIGNALS}
    for name, spec in truth_docs.items():
        if name not in rows_by_doc:
            t["documents_not_read"] += 1
            continue
        t["documents"] += 1
        rows = rows_by_doc[name]
        for s in SIGNALS:
            if s.key in spec.get("skip", []):
                t["not_scored"] += 1
                continue
            want = set(spec["truth"].get(s.key, []))
            fine = want | set(spec.get("optional", {}).get(s.key, []))
            mine = [r for r in rows if r["key"] == s.key]
            acc = {r["answer"] for r in mine if r["status"] == "accepted" and r["answer"] != NOT_MENTIONED}
            hld = [r for r in mine if r["status"] != "accepted"]
            k = per_key[s.key]
            t["questions"] += 1
            t["labelled"] += len(want)
            k["labelled"] += len(want)
            t["accepted"] += len(acc)
            k["accepted"] += len(acc)
            t["accepted_correct"] += len(acc & fine)
            t["found"] += len(acc & want)
            k["found"] += len(acc & want)
            for a in sorted(acc - fine):
                k["wrong"] += 1
                wrong.append({"document": name, "key": s.key, "answer": a, "expected": sorted(want) or [NOT_MENTIONED]})
            for a in sorted(want - acc):
                was_held = any(r["answer"] == a for r in hld)
                missed.append({"document": name, "key": s.key, "answer": a, "held_for_review": was_held})
                t["missed_but_held"] += was_held
            if not want:
                t["nothing_to_find"] += 1
                t["nothing_to_find_correct"] += not (acc - fine)
            for r in hld:
                right = r["answer"] in fine or (r["answer"] == NOT_MENTIONED and not want)
                t["held"] += 1
                t["held_wrong" if not right else "held_right"] += 1
                held.append({"document": name, "key": s.key, "answer": r["answer"], "reader_was_right": right,
                             "why": r.get("failed_checks", {})})
    t["accepted_wrong"] = len(wrong)
    t["missed"] = len(missed)
    out = dict(t)
    out["precision"] = round(t["accepted_correct"] / t["accepted"], 4) if t["accepted"] else None
    out["recall"] = round(t["found"] / t["labelled"], 4) if t["labelled"] else None
    reader_wrong = t["accepted_wrong"] + t["held_wrong"]
    out["reader_wrong_answers"] = reader_wrong
    out["reader_wrong_stopped"] = t["held_wrong"]
    return {"totals": out, "wrong": wrong, "missed": missed, "held": held,
            "per_question": {k: dict(v) for k, v in per_key.items()}}


def plant(accepted: list[dict], pages_by_doc: dict[str, list[str]]) -> list[dict]:
    """Break correct, accepted answers one way at a time. Each item: {kind, document, candidate}."""
    from docintel.signals import SignalCandidate, _sentences
    from docintel.taxonomy import BY_KEY, NOT_MENTIONED

    out = []
    for r in accepted:
        spec, pages = BY_KEY[r["key"]], pages_by_doc[r["document"]]
        base = dict(key=r["key"], page=r["page"])
        if r["answer"] in OPPOSITE and OPPOSITE[r["answer"]] in spec.answers:
            out.append({"kind": "opposite answer, same quote", "document": r["document"],
                        "candidate": SignalCandidate(answer=OPPOSITE[r["answer"]], quote=r["quote"], **base)})
        elif len(spec.answers) > 1:
            other = next(a for a in spec.answers if a != r["answer"] and a != "other")
            out.append({"kind": "different answer, same quote", "document": r["document"],
                        "candidate": SignalCandidate(answer=other, quote=r["quote"], **base)})
        unrelated = [s for s in _sentences(pages) if len(s) > 40 and r["quote"] and r["quote"][:25] not in s and s[:25] not in r["quote"]]
        if unrelated:
            out.append({"kind": "real sentence that is about something else", "document": r["document"],
                        "candidate": SignalCandidate(answer=r["answer"], quote=unrelated[len(r["quote"]) % len(unrelated)][:300], **base)})
        out.append({"kind": "invented quote", "document": r["document"],
                    "candidate": SignalCandidate(answer=r["answer"], quote="The manager confirmed this in a call with investors last week.", **base)})
        out.append({"kind": "answer not on the list", "document": r["document"],
                    "candidate": SignalCandidate(answer="probably", quote=r["quote"], **base)})
        out.append({"kind": "true answer deleted (reader says not mentioned)", "document": r["document"],
                    "candidate": SignalCandidate(answer=NOT_MENTIONED, quote=None, key=r["key"], page=None)})
    return out


def run_planted(items: list[dict], pages_by_doc: dict[str, list[str]], judge_model: str) -> dict:
    """Put each planted answer through the real checks, one document's batch at a time."""
    from docintel import signals as sg
    from docintel.taxonomy import BY_KEY, NOT_MENTIONED

    by_kind: dict[str, Counter] = {}
    cost = 0.0
    by_doc: dict[str, list[dict]] = {}
    for it in items:
        by_doc.setdefault(it["document"], []).append(it)
    for doc, its in by_doc.items():
        pages = pages_by_doc[doc]
        for it in its:  # code checks, one candidate at a time so they do not cancel each other out
            c = it["candidate"]
            spec = BY_KEY[c.key]
            if c.answer not in spec.allowed:
                c.check("answer_allowed", False, "not on the list")
            elif c.answer == NOT_MENTIONED:
                c.passages = sg._cue_passages(c.key, pages)
            else:
                ok, detail = sg._quote_found(c.quote, pages, c.page)
                c.check("quote_in_source", ok, detail)
        stats = sg.judge([it["candidate"] for it in its], judge_model)
        cost += stats.cost_usd if stats else 0.0
        for it in its:
            c = it["candidate"]
            k = by_kind.setdefault(it["kind"], Counter())
            k["planted"] += 1
            failed = [n for n, v in c.checks.items() if not v["ok"]]
            k["stopped"] += bool(failed)
            for n in failed:
                k[f"by:{n}"] += 1
    rows = []
    for kind, k in by_kind.items():
        rows.append({"kind": kind, "planted": k["planted"], "stopped": k["stopped"],
                     "checks": {n[3:]: v for n, v in k.items() if n.startswith("by:")}})
    total = sum(r["planted"] for r in rows)
    stopped = sum(r["stopped"] for r in rows)
    return {"rows": rows, "planted": total, "stopped": stopped, "share": round(stopped / total, 4) if total else None,
            "cost_usd": round(cost, 4)}


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--read-model")
    ap.add_argument("--judge-model")
    ap.add_argument("--label", default="signals")
    ap.add_argument("--no-planted", action="store_true")
    args = ap.parse_args()

    tmp = Path(tempfile.mkdtemp(prefix="docintel-signals-"))
    os.environ["DOCINTEL_DATA_DIR"] = str(tmp)
    os.environ["DATABASE_URL"] = f"sqlite:///{tmp}/eval.db"
    os.environ["DOCINTEL_SIGNALS"] = "1"
    if args.read_model:
        os.environ["DOCINTEL_MODEL_READ"] = args.read_model
    if args.judge_model:
        os.environ["DOCINTEL_MODEL_JUDGE"] = args.judge_model
    sys.path.insert(0, str(HERE.parent))

    from sqlalchemy import select

    from docintel import signals as sg
    from docintel.config import settings
    from docintel.connectors.local import LocalFolder
    from docintel.db import Document, ExtractionRun, init_db, session_scope
    from docintel.parsing import parse
    from docintel.sync import sync_once
    from docintel.taxonomy import SIGNALS

    truth = json.loads((HERE / "corpus_narrative" / "signals_truth.json").read_text())["documents"]
    init_db()
    t0 = time.time()
    # One folder, one sync: syncing a second folder under the same source retires the first folder's documents,
    # which hid every answer from the main corpus in the first live run.
    both = tmp / "documents"
    both.mkdir()
    for folder in (HERE / "corpus", HERE / "corpus_narrative"):
        for f in folder.iterdir():
            if f.is_file():
                shutil.copy2(f, both / f.name)
    sync_once(LocalFolder(both))
    elapsed = time.time() - t0

    with session_scope() as s:
        docs = list(s.scalars(select(Document)))
        rows = sg.signal_rows(s, include_unreviewed=True)
        rows_by_doc = {d.name: [] for d in docs if d.signals_status == "done"}
        for r in rows:
            rows_by_doc[r["document"]].append(r)
        pages_by_doc = {}
        for d in docs:
            if d.raw_bytes_path and d.name in truth:
                pages_by_doc[d.name] = parse(open(d.raw_bytes_path, "rb").read(), d.name, d.mime_type).pages
        runs = [r for r in s.scalars(select(ExtractionRun)) if r.step.startswith("signals")]
        cost = sum(r.cost_usd or 0 for r in runs)
        failed_docs = [d.name for d in docs if d.signals_status == "failed"]
        scans = [d.name for d in docs if not d.has_text_layer and d.signals_status == "done"]
        accepted_rows = [r for r in rows if r["status"] == "accepted"]
        theme_rows = sg.themes(accepted_rows)
        readout = sg.readout(accepted_rows)

    result = score(truth, rows_by_doc)
    correct_accepted = [r for r in accepted_rows if r["document"] in truth and r["answer"] in
                        set(truth[r["document"]]["truth"].get(r["key"], []))]
    planted = None if args.no_planted else run_planted(plant(correct_accepted, pages_by_doc), pages_by_doc, settings.models.judge)

    run_id = time.strftime("%Y%m%d-%H%M%S") + f"-{args.label}"
    run = {"run_id": run_id, "models": {"read": settings.models.read, "judge": settings.models.judge, "readout": settings.models.answer},
           "questions_in_taxonomy": len(SIGNALS), "seconds": round(elapsed, 1), "cost_usd": round(cost, 4),
           "reader_failed_on": failed_docs, "scans": scans, **result, "planted": planted, "themes": theme_rows, "readout": readout}
    out = HERE / "results"
    out.mkdir(exist_ok=True)
    (out / f"{run_id}.json").write_text(json.dumps(run, indent=2, default=str))
    (out / f"{run_id}.md").write_text(render(run))
    print(render(run))


def render(run: dict) -> str:
    t = run["totals"]
    L = [f"# Taxonomy eval {run['run_id']}", "",
         f"Models: `{json.dumps(run['models'])}`. {run['questions_in_taxonomy']} questions per document, "
         f"{t.get('documents', 0)} labelled documents read, cost ${run['cost_usd']}.", "",
         "## Answers against hand labels", "",
         "| measure | value |", "|---|---|",
         f"| answers accepted | {t.get('accepted', 0)} |",
         f"| accepted and wrong | {t.get('accepted_wrong', 0)} |",
         f"| labelled answers found | {t.get('found', 0)} of {t.get('labelled', 0)} |",
         f"| questions with nothing to find, left empty | {t.get('nothing_to_find_correct', 0)} of {t.get('nothing_to_find', 0)} |",
         f"| answers held for a person | {t.get('held', 0)} ({t.get('held_wrong', 0)} of them wrong, {t.get('held_right', 0)} right) |",
         f"| reader's wrong answers stopped by the checks | {t.get('reader_wrong_stopped', 0)} of {t.get('reader_wrong_answers', 0)} |",
         f"| questions not scored (labeller judged them ambiguous) | {t.get('not_scored', 0)} |", ""]
    if run.get("scans"):
        L += [f"Scans (not labelled; every answer from a scan is held, since no quote can be checked): {', '.join(run['scans'])}.", ""]
    if run.get("reader_failed_on"):
        L += [f"Reader failed on: {', '.join(run['reader_failed_on'])}.", ""]
    if run["wrong"]:
        L += ["### Accepted and wrong", "", "| document | question | accepted | label |", "|---|---|---|---|"]
        L += [f"| {w['document']} | {w['key']} | {w['answer']} | {', '.join(w['expected'])} |" for w in run["wrong"]] + [""]
    if run["missed"]:
        L += ["### Labelled answers not accepted", "", "| document | question | label | held for review instead |", "|---|---|---|---|"]
        L += [f"| {m['document']} | {m['key']} | {m['answer']} | {'yes' if m['held_for_review'] else 'no'} |" for m in run["missed"]] + [""]
    if run["held"]:
        L += ["### Held for a person", "", "| document | question | reader's answer | reader was | why held |", "|---|---|---|---|---|"]
        L += [f"| {h['document']} | {h['key']} | {h['answer']} | {'right' if h['reader_was_right'] else 'wrong'} | "
              f"{'; '.join(f'{k}: {v}' for k, v in h['why'].items())[:200]} |" for h in run["held"]] + [""]
    L += ["### By question", "", "| question | labelled | found | accepted | wrong |", "|---|---|---|---|---|"]
    L += [f"| {k} | {v.get('labelled', 0)} | {v.get('found', 0)} | {v.get('accepted', 0)} | {v.get('wrong', 0)} |"
          for k, v in run["per_question"].items()] + [""]
    p = run.get("planted")
    if p:
        L += ["## Planted wrong answers", "",
              f"{p['planted']} wrong answers made from correct, accepted ones. Stopped: {p['stopped']} "
              f"({p['share']:.0%}). Judge cost ${p['cost_usd']}.", "",
              "| how the answer is wrong | planted | stopped | by which check |", "|---|---|---|---|"]
        L += [f"| {r['kind']} | {r['planted']} | {r['stopped']} | {', '.join(f'{k} {v}' for k, v in r['checks'].items())} |"
              for r in p["rows"]] + [""]
    L += ["## What managers are saying (counted in code from accepted answers)", "", "| question | answer | funds |", "|---|---|---|"]
    L += [f"| {th['label']} | {th['answer']} | {', '.join(th['funds']) or '(no fund resolved)'} |" for th in run["themes"]] + [""]
    r = run["readout"]
    L += ["## Readout (each sentence must cite accepted answers)", ""]
    L += [f"- {s['text']}" for s in r["sentences"]] or ["(none)"]
    if r.get("dropped"):
        L += ["", "Dropped by the check:"] + [f"- {s['text']} ({s['why']})" for s in r["dropped"]]
    return "\n".join(L) + "\n"


if __name__ == "__main__":
    main()
