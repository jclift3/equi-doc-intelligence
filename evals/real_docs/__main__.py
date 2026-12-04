"""Test the pipeline on real public documents.

    python -m evals.real_docs fetch     # download the documents listed in sources.json into data/real_docs/
    python -m evals.real_docs text      # print each document's parsed text, for labelling values by hand
    python -m evals.real_docs run       # ingest them into a throwaway database and write a report

The synthetic corpus has exact ground truth; these don't. So the report says what was
extracted, what the checks sent to review and why, and scores only the values in
sources.json that were read from the documents by hand.
"""

from __future__ import annotations

import json
import os
import sys
import tempfile
import time
import urllib.request
from pathlib import Path

HERE = Path(__file__).parent
ROOT = HERE.parent.parent
DOCS = ROOT / "data" / "real_docs"
SOURCES = json.loads((HERE / "sources.json").read_text())


def fetch() -> None:
    DOCS.mkdir(parents=True, exist_ok=True)
    for d in SOURCES["documents"]:
        out = DOCS / d["file"]
        if out.exists():
            print("have   ", d["file"])
            continue
        try:
            req = urllib.request.Request(d["url"], headers={"User-Agent": "Mozilla/5.0 (document-parsing test)"})
            data = urllib.request.urlopen(req, timeout=60).read()
            out.write_bytes(data)
            print("fetched", d["file"], len(data), "bytes", data[:5])
        except Exception as e:
            print("FAILED ", d["file"], e)


def text(limit: int) -> None:
    sys.path.insert(0, str(ROOT))
    from docintel.parsing import parse

    for p in sorted(DOCS.glob("*")):
        if p.name.startswith("."):
            continue
        doc = parse(p.read_bytes(), p.name)
        body = doc.full_text
        print(f"\n===== {p.name} | kind={doc.kind} | pages={len(doc.pages)} | text layer={doc.has_text_layer} | chars={len(body)} =====\n{body[:limit]}")


def run(label: str) -> None:
    tmp = Path(tempfile.mkdtemp(prefix="docintel-real-"))
    os.environ["DOCINTEL_DATA_DIR"] = str(tmp)
    os.environ["DATABASE_URL"] = f"sqlite:///{tmp}/real.db"
    sys.path.insert(0, str(ROOT))
    from sqlalchemy import select

    from docintel.connectors.local import LocalFolder
    from docintel.db import Document, ExtractionRun, Fact, init_db, session_scope
    from docintel.normalize import format_value
    from docintel.sync import sync_once

    init_db()
    t0 = time.perf_counter()
    report = sync_once(LocalFolder(DOCS))
    expected = {d["file"]: d.get("expected", []) for d in SOURCES["documents"]}
    lines = [f"# Real documents run {time.strftime('%Y%m%d-%H%M%S')}{'-' + label if label else ''}", "",
             f"{len(SOURCES['documents'])} public documents, {time.perf_counter() - t0:.0f}s. Errors: {report.errors or 'none'}", ""]
    summary, detail, score = [], [], {"labelled": 0, "found": 0, "accepted_right": 0, "wrong": 0}
    with session_scope() as s:
        for doc in s.scalars(select(Document).order_by(Document.name)):
            facts = list(doc.facts)
            cost = sum(r.cost_usd or 0 for r in s.scalars(select(ExtractionRun).where(ExtractionRun.document_id == doc.id)))
            acc = [f for f in facts if f.status == "accepted"]
            summary.append(f"| {doc.name} | {doc.status} | {doc.doc_type} | {doc.page_count} | {'yes' if doc.has_text_layer else 'NO'} | "
                           f"{len(facts)} | {len(acc)} | {len(facts) - len(acc)} | {cost:.3f} | {(doc.error or '')[:80]} |")
            detail += ["", f"### {doc.name}", "", "| fund | class | metric | period | value | printed | status | failed checks | page | quote |",
                       "|---|---|---|---|---|---|---|---|---|---|"]
            for f in sorted(facts, key=lambda f: (f.metric, f.period_end)):
                failed = "; ".join(f"{k}: {v.get('detail', '')}"[:90] for k, v in (f.checks or {}).items() if not v.get("ok"))
                quote = (f.source_quote or "").replace("\n", " ").replace("|", "¦")[:110]
                detail.append(f"| {f.fund.name} | {f.share_class or ''} | {f.metric} | {f.period_end} | "
                              f"{format_value(f.metric, f.value, f.text_value)}{' (est)' if f.is_estimate else ''} | {f.value_as_printed} | "
                              f"{f.status} | {failed} | {f.page} | {quote} |")
            for e in expected.get(doc.name, []):
                score["labelled"] += 1
                hits = [f for f in facts if f.metric == e["metric"] and f.period_end.isoformat()[:len(e["period"])] == e["period"]
                        and (e.get("share_class") is None or (f.share_class or "") == e["share_class"])]
                right = [f for f in hits if (f.text_value == e["value"] if isinstance(e["value"], str)
                                             else abs(f.value - e["value"]) <= max(1e-6, abs(e["value"]) * 1e-4))]
                score["found"] += bool(right)
                score["accepted_right"] += any(f.status == "accepted" for f in right)
                wrong = [f for f in hits if f not in right and f.status == "accepted"]
                score["wrong"] += bool(wrong) and not right
                if not right:
                    detail.append(f"| MISSED | | {e['metric']} | {e['period']} | expected {e['value']} | "
                                  f"got {[f.value_as_printed for f in hits] or 'nothing'} | | | | |")
    lines += ["| document | status | type | pages | text layer | values | accepted | to review | cost $ | error |",
              "|---|---|---|---|---|---|---|---|---|---|", *summary, ""]
    if score["labelled"]:
        lines += [f"Hand-labelled values: {score['found']}/{score['labelled']} extracted correctly, "
                  f"{score['accepted_right']} of them auto-accepted, {score['wrong']} accepted with a wrong value.", ""]
    lines += ["## Every extracted value", *detail]
    out = HERE.parent / "results" / f"real-docs-{time.strftime('%Y%m%d-%H%M%S')}{'-' + label if label else ''}.md"
    out.write_text("\n".join(lines) + "\n")
    print("\n".join(lines))
    print(f"\nwrote {out}")


if __name__ == "__main__":
    cmd = sys.argv[1] if len(sys.argv) > 1 else ""
    if cmd == "fetch":
        fetch()
    elif cmd == "text":
        text(int(sys.argv[2]) if len(sys.argv) > 2 else 6000)
    elif cmd == "run":
        run(sys.argv[2] if len(sys.argv) > 2 else "")
    else:
        print(__doc__)
