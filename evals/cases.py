"""Eval cases that came from real use: every decision a reviewer makes on a held item becomes a labelled case.

The synthetic corpus tells us whether the system works on documents we wrote. These cases tell us whether it
works on the items it found hard in practice, which is the set that matters most and the one we could not have
written in advance.

    python -m evals.cases                 # what has been collected
    python -m evals.cases export          # write evals/cases/from_review.json (commit it: it is the regression set)
    python -m evals.cases score           # how today's stored answers compare with the reviewers' decisions
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

from sqlalchemy import select

OUT = Path(__file__).parent / "cases" / "from_review.json"


def rows() -> list[dict]:
    from docintel.db import EvalCase, session_scope

    with session_scope() as s:
        return [{"id": c.id, "kind": c.kind, "document": c.document_name, "content_hash": c.content_hash, "key": c.key,
                 "proposed": c.proposed, "expected": c.expected, "decision": c.decision, "reason_held": c.reason_held,
                 "quote": c.quote, "trace_id": c.trace_id, "at": c.created_at}
                for c in s.scalars(select(EvalCase).order_by(EvalCase.id))]


def export(path: Path = OUT) -> int:
    """Latest decision per (document version, item) wins, so a reviewer changing their mind does not make two cases."""
    latest = {(r["kind"], r["content_hash"], r["key"]): r for r in rows()}
    cases = [{k: v for k, v in r.items() if k not in ("id", "at")} for r in latest.values()]
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(cases, indent=2, default=str) + "\n")
    return len(cases)


def score(cases: list[dict] | None = None) -> dict:
    """For each signal case, does the answer now stored for that document version match what the reviewer decided?

    Run it after reprocessing with a new prompt or model: a case that was corrected by hand and now comes out right
    without help is an improvement; one that was accepted and now differs is a regression.
    """
    from docintel.db import Document, Signal, session_scope
    from docintel.taxonomy import NOT_MENTIONED

    cases = json.loads(OUT.read_text()) if cases is None and OUT.exists() else (cases or [])
    out = {"cases": 0, "match": 0, "differ": [], "document_gone": 0}
    with session_scope() as s:
        for c in (c for c in cases if c["kind"] == "signal"):
            doc = s.scalar(select(Document).where(Document.content_hash == c["content_hash"]).order_by(Document.id.desc()))
            if doc is None:
                out["document_gone"] += 1
                continue
            g = s.scalar(select(Signal).where(Signal.document_id == doc.id, Signal.key == c["key"], Signal.status == "accepted"))
            now = g.answer if g else NOT_MENTIONED
            out["cases"] += 1
            if now == c["expected"]:
                out["match"] += 1
            else:
                out["differ"].append({"document": c["document"], "key": c["key"], "expected": c["expected"], "now": now})
    return out


def main() -> None:
    from docintel.db import init_db

    init_db()
    cmd = sys.argv[1] if len(sys.argv) > 1 else "list"
    if cmd == "export":
        print(f"wrote {export()} cases to {OUT}")
    elif cmd == "score":
        print(json.dumps(score(), indent=2, default=str))
    else:
        rs = rows()
        for r in rs:
            print(f"{r['kind']:<7} {r['decision']:<10} {r['document'][:40]:<40} {r['key'][:40]:<40} {r['proposed']} -> {r['expected']}")
        print(f"{len(rs)} decisions recorded")


if __name__ == "__main__":
    main()
