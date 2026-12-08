"""Real, publicly available fund documents, ingested next to the synthetic demo.

    python -m docintel.public fetch            # download what evals/public_funds/sources.json lists into data/public_funds/
    python -m docintel.public ingest           # run them through the normal pipeline (numbers, questions, people)
    python -m docintel.public report [label]   # what came out of each one, written to evals/results/

The synthetic corpus has exact answers and planted traps; these documents have neither. They are here so the app shows
real layouts and real manager language, and so every claim about the pipeline can be checked against a document
anyone can download. They are stored with source "public" and the original URL as their id, and the app labels them
"Real public". The files themselves are not committed: each belongs to its publisher.
"""

from __future__ import annotations

import hashlib
import json
import mimetypes
import sys
import time
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

from .config import DATA_DIR
from .connectors.base import RemoteFile

ROOT = Path(__file__).resolve().parent.parent
MANIFEST = ROOT / "evals" / "public_funds" / "sources.json"
FOLDER = DATA_DIR / "public_funds"
SOURCE = "public"
# The SEC asks automated clients to say who they are; this names the tool, not a person.
USER_AGENT = "equi-doc-intelligence research tool (public fund documents) admin@example.org"


def manifest() -> list[dict]:
    return json.loads(MANIFEST.read_text())["documents"] if MANIFEST.exists() else []


def by_url() -> dict[str, dict]:
    return {d["url"]: d for d in manifest()}


def info(source: str | None, source_id: str | None) -> dict | None:
    """What the app shows for a public document: publisher, manager, fund, kind and the original link."""
    if source != SOURCE or not source_id:
        return None
    d = by_url().get(source_id)
    return {k: d.get(k) for k in ("url", "publisher", "manager", "fund", "strategy", "kind")} if d else {"url": source_id}


class PublicDocs:
    """Connector over the downloaded files. Same contract as Drive; only files named in the manifest count."""

    source = SOURCE

    def __init__(self, folder: Path = FOLDER) -> None:
        self.folder = folder

    def list_files(self):
        for d in manifest():
            p = self.folder / d["file"]
            if p.exists():
                data = p.read_bytes()
                yield RemoteFile(source_id=d["url"], name=d["file"],
                                 mime_type=mimetypes.guess_type(p.name)[0] or "application/octet-stream",
                                 modified_at=datetime.fromtimestamp(p.stat().st_mtime, tz=timezone.utc),
                                 version_tag=hashlib.sha256(data).hexdigest()[:16])

    def download(self, f: RemoteFile):
        return (self.folder / f.name).read_bytes(), f.name, f.mime_type


def fetch(force: bool = False) -> list[str]:
    """Download every listed document that is not already here. Returns one line per document."""
    FOLDER.mkdir(parents=True, exist_ok=True)
    out = []
    for d in manifest():
        p = FOLDER / d["file"]
        if p.exists() and not force:
            out.append(f"have    {d['file']}")
            continue
        try:
            req = urllib.request.Request(d["url"], headers={"User-Agent": USER_AGENT, "Accept": "*/*"})
            data = urllib.request.urlopen(req, timeout=60).read()
            if p.suffix == ".pdf" and not data.startswith(b"%PDF"):
                raise ValueError(f"not a PDF (starts {data[:20]!r})")
            p.write_bytes(data)
            out.append(f"fetched {d['file']} ({len(data):,} bytes)")
        except Exception as e:  # one dead link must not stop the rest
            out.append(f"FAILED  {d['file']}: {e}")
        time.sleep(0.3)  # polite to the SEC and everyone else
    return out


def ingest():
    from .db import init_db
    from .sync import sync_once

    init_db()
    return sync_once(PublicDocs())


def report(label: str = "") -> Path:
    """Per document: what it was read as, values found and held, questions answered and held, people, cost."""
    from sqlalchemy import select

    from .db import Document, ExtractionRun, PersonLink, Signal, init_db, session_scope
    from .taxonomy import SIGNALS
    SPECS = {x.key: x for x in SIGNALS}

    init_db()
    meta = by_url()
    rows, detail = [], []
    tot = dict(docs=0, values=0, accepted=0, held=0, sig=0, sig_ok=0, people=0, cost=0.0)
    with session_scope() as s:
        docs = list(s.scalars(select(Document).where(Document.source == SOURCE, Document.status != "superseded")
                              .order_by(Document.name)))
        for doc in docs:
            m = meta.get(doc.source_id, {})
            facts = list(doc.facts)
            acc = sum(f.status == "accepted" for f in facts)
            sigs = list(s.scalars(select(Signal).where(Signal.document_id == doc.id)))
            sig_ok = [g for g in sigs if g.status == "accepted"]
            links = list(s.scalars(select(PersonLink).where(PersonLink.document_id == doc.id)))
            cost = sum(r.cost_usd or 0 for r in s.scalars(select(ExtractionRun).where(ExtractionRun.document_id == doc.id)))
            for k, v in (("docs", 1), ("values", len(facts)), ("accepted", acc), ("held", len(facts) - acc),
                         ("sig", len(sigs)), ("sig_ok", len(sig_ok)), ("people", len(links)), ("cost", cost)):
                tot[k] += v
            rows.append(f"| {m.get('fund', doc.name)} | {m.get('kind', '')} | {doc.status.replace('_', ' ')} | "
                        f"{(doc.doc_type or '').replace('_', ' ')} | {doc.page_count or ''} | {len(facts)} | {acc} | "
                        f"{len(facts) - acc} | {len(sig_ok)} of {len(sigs)} | {len(links)} | {cost:.3f} |")
            detail += ["", f"### {m.get('fund', doc.name)}: {m.get('kind', '')}", "", f"[{doc.name}]({doc.source_id}) · "
                       f"{m.get('publisher', '')}" + (f" · error: {doc.error}" if doc.error else ""), ""]
            held = [f for f in facts if f.status != "accepted"]
            if held:
                detail.append("Values held for a person: " + "; ".join(
                    f"{f.metric} {f.period_end} {f.value_as_printed} ({', '.join(k for k, v in (f.checks or {}).items() if not v.get('ok'))})"
                    for f in held[:8]) + (" …" if len(held) > 8 else ""))
            for g in sorted(sig_ok, key=lambda g: g.key):
                label_ = SPECS[g.key].label if g.key in SPECS else g.key
                quote = (g.quote or "").replace("\n", " ").replace("|", "¦")[:160]
                detail.append(f"- **{label_}**: {g.answer.replace('_', ' ')}. \"{quote}\" (p. {g.page})")
            for ln in links:
                detail.append(f"- Person: **{ln.person.name}**, {ln.role or ln.relation.replace('_', ' ')}"
                              f"{'' if ln.event == 'none' else ', ' + ln.event} ({ln.status.replace('_', ' ')})")
    stamp = time.strftime("%Y%m%d-%H%M%S")
    lines = [f"# Real public documents {stamp}{'-' + label if label else ''}", "",
             f"{tot['docs']} public documents from {len({m['manager'] for m in meta.values()})} managers. "
             f"{tot['values']} values extracted, {tot['accepted']} accepted by the checks, {tot['held']} held for a person. "
             f"{tot['sig_ok']} of {tot['sig']} answers to the set of questions accepted, {tot['people']} statements about people. "
             f"Cost ${tot['cost']:.2f}.", "",
             "No answer key exists for these documents, so this says what was extracted and held, not how much of it is right. "
             "Accuracy on real documents is measured separately on hand-labelled values (evals/real_docs).", "",
             "| fund | document | status | read as | pages | values | accepted | held | answers accepted | people | cost $ |",
             "|---|---|---|---|---|---|---|---|---|---|---|", *rows, "", "## What each document said", *detail]
    out = ROOT / "evals" / "results" / f"{stamp}-public-funds{'-' + label if label else ''}.md"
    out.write_text("\n".join(lines) + "\n")
    return out


if __name__ == "__main__":
    import logging

    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(name)s %(message)s")
    cmd = sys.argv[1] if len(sys.argv) > 1 else ""
    if cmd == "fetch":
        print("\n".join(fetch(force="--force" in sys.argv)))
    elif cmd == "ingest":
        r = ingest()
        print(f"seen {r.seen}, ingested {len(r.ingested)}, errors {r.errors or 'none'}")
    elif cmd == "report":
        print(f"wrote {report(sys.argv[2] if len(sys.argv) > 2 else '')}")
    else:
        print(__doc__)
