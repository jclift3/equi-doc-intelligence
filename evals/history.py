"""Eval history: every committed run report in evals/results, parsed into rows, plus the log of what each run taught.

The reports are the source of truth; nothing here is typed in by hand except improvements.json, which
records for each failure the evals exposed what caused it, what fixed it and what now guards against it.
"""

from __future__ import annotations

import json
import re
from pathlib import Path

RESULTS = Path(__file__).parent / "results"
IMPROVEMENTS = Path(__file__).parent / "improvements.json"


def _metrics(md: str) -> dict:
    out = {}
    for m in re.finditer(r"^\| (\w+) \| ([^|]+) \|$", md, re.M):
        out[m.group(1)] = m.group(2).strip()
    return out


def load_runs() -> list[dict]:
    rows = []
    for p in sorted(RESULTS.glob("*.md")):
        md = p.read_text()
        if "| metric | value |" not in md:
            continue  # a write-up, not a run report
        m = _metrics(md)
        qa = re.search(r"Accuracy: (\d+)/(\d+).*?cost \$(\d+(?:\.\d+)?)", md)
        alerts = re.search(r"(\d+)/(\d+) expected alerts", md) or re.search(r"alerts.*?(\d+)/(\d+)", md)
        stamp, name = p.stem[:15], p.stem[16:]
        truth = int(m["truth_facts"])
        rows.append({
            "run": name, "date": f"{stamp[:4]}-{stamp[4:6]}-{stamp[6:8]} {stamp[9:11]}:{stamp[11:13]}", "file": p.name,
            "documents": int(m["documents"]), "expected_values": truth,
            "found": round(float(m["recall"]) * truth), "recall": float(m["recall"]), "precision": float(m["precision"]),
            "wrong_values": int(m.get("wrong_values", 0)),
            "auto_accept_precision": float(m["auto_accept_precision"]), "review_rate": float(m["review_rate"]),
            "questions": int(qa.group(2)) if qa else 0, "questions_right": int(qa.group(1)) if qa else 0,
            "cost_usd": float(m["total_cost_usd"]) + (float(qa.group(3)) if qa else 0.0),
        })
    return rows


def review_items(file: str) -> list[dict]:
    """The values the latest run sent to a person, with the check that failed."""
    md = (RESULTS / file).read_text()
    if "### Sent to review" not in md:
        return []
    block = md.split("### Sent to review", 1)[1].split("\n## ", 1)[0]
    rows = [[c.strip() for c in l.strip().strip("|").split("|")] for l in block.splitlines() if l.startswith("|")]
    return [dict(zip(rows[0], r)) for r in rows[2:]] if len(rows) > 2 else []


def improvements() -> list[dict]:
    return json.loads(IMPROVEMENTS.read_text())


def writeups() -> dict[str, str]:
    return {p.name: p.read_text() for p in sorted(RESULTS.glob("*.md")) if "| metric | value |" not in p.read_text()}
