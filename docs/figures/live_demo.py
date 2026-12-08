"""A scripted run of the live ingest, for screenshots and for trying the flow without a Google account or a model key.

    python -m docs.figures.live_demo [--port 8011] [--drive /tmp/fake-drive]

What is real: the API, the web app, the watcher (BackgroundSync with its changes feed), the activity feed, parsing,
the checks, storage and the evidence. What is scripted: Google Drive is a local directory standing in for "My Drive"
(each subdirectory is a folder), and the model is a stand-in that answers from the corpus ground truth, quoting the
line of the page where the number is printed, after a short pause so the steps are visible. Numbers it cannot find
printed are left out, as a careful reader would. Never used by the app itself.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import shutil
import tempfile
import time
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
CORPUS = ROOT / "evals" / "corpus"


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--port", type=int, default=8011)
    ap.add_argument("--drive", default=str(Path(tempfile.gettempdir()) / "fake-drive"))
    ap.add_argument("--pause", type=float, default=1.4, help="seconds per scripted model call")
    args = ap.parse_args()

    data = Path(tempfile.mkdtemp(prefix="live-demo-"))
    os.environ.update(DOCINTEL_DATA_DIR=str(data), DATABASE_URL=f"sqlite:///{data}/demo.db", DOCINTEL_SIGNALS="0",
                      DOCINTEL_MODEL_EMBED="none", WATCH_POLL_SECONDS="2", ANTHROPIC_API_KEY="scripted")
    drive = Path(args.drive)
    if drive.exists():
        shutil.rmtree(drive)
    (drive / "Equi test - fund docs").mkdir(parents=True)
    for name in ("Board materials 2026", "Tax documents", "Fund docs - archive 2025", "Equi DD - Halcyon"):
        (drive / name).mkdir()
    for n in ("Northbrook_GM_Factsheet_Sep2026.pdf", "Northbrook_GM_Factsheet_Oct2026.pdf", "Meridian_Letter_August_2026.pdf",
              "Meridian_Letter_September_2026.pdf", "Juniper_HCO_Factsheet_Oct2026.pdf", "office_holiday_party.pdf"):
        shutil.copy(CORPUS / n, drive / "Equi test - fund docs" / n)
    (drive / "Equi test - fund docs" / "allocation model.xlsx").write_bytes(b"not read")

    from docintel import llm
    from docintel.connectors import gdrive

    global _REAL_PREVIEW
    _REAL_PREVIEW = gdrive.DriveFolder.preview
    FakeDriveFolder.ROOT = drive
    gdrive.DriveFolder = FakeDriveFolder
    gdrive.load_credentials = lambda: object()
    llm.set_client(ScriptedModel(args.pause))

    import uvicorn

    from api.server import app

    print(f"live demo on http://localhost:{args.port}  (drive: {drive})", flush=True)
    uvicorn.run(app, port=args.port, log_level="warning")


_REAL_PREVIEW = None


class FakeDriveFolder:
    """Drive's surface as the app uses it, over a local directory. Folder ids are paths relative to ROOT."""

    ROOT: Path
    source = "gdrive"

    def __init__(self, folder_id: str, creds=None, recursive: bool = True) -> None:
        self.folder_id = "" if folder_id == "root" else folder_id
        self.folder_ids, self.skipped = {self.folder_id}, []

    def _dir(self, fid: str) -> Path:
        return self.ROOT / fid

    def folder_name(self) -> str:
        return Path(self.folder_id).name or "My Drive"

    def list_folders(self, limit: int = 50, query: str | None = None) -> list[dict]:
        out = [{"id": str(p.relative_to(self.ROOT)), "name": p.name,
                "modifiedTime": datetime.fromtimestamp(p.stat().st_mtime, tz=timezone.utc).isoformat()}
               for p in self.ROOT.rglob("*") if p.is_dir()]
        out = [f for f in out if not query or query.lower() in f["name"].lower()]
        return sorted(out, key=lambda f: f["modifiedTime"], reverse=True)[:limit]

    def list_files(self):
        from docintel.connectors.base import RemoteFile
        from docintel.connectors.gdrive import readable

        base = self._dir(self.folder_id)
        folders, skipped = {self.folder_id}, []
        for p in sorted(base.rglob("*")):
            rel = str(p.relative_to(base).parent) if p.parent != base else None
            if p.is_dir():
                folders.add(str(p.relative_to(self.ROOT)))
                continue
            if not readable("", p.name):
                skipped.append(p.name)
                continue
            st = p.stat()
            yield RemoteFile(str(p.relative_to(self.ROOT)), p.name, "application/pdf" if p.suffix == ".pdf" else "",
                             datetime.fromtimestamp(st.st_mtime, tz=timezone.utc), f"{st.st_mtime_ns}:{st.st_size}", rel)
        self.folder_ids, self.skipped = folders, skipped

    def preview(self, limit: int = 1000) -> dict:
        return _REAL_PREVIEW(self, limit)

    def download(self, f):
        return (self.ROOT / f.source_id).read_bytes(), f.name, f.mime_type

    def _snapshot(self) -> dict:
        return {str(p.relative_to(self.ROOT)): p.stat().st_mtime_ns for p in self.ROOT.rglob("*")}

    def start_token(self) -> str:
        return json.dumps(self._snapshot())

    def changes(self, token: str):
        before, now = json.loads(token), self._snapshot()
        out = []
        for k in set(before) | set(now):
            if before.get(k) != now.get(k):
                parent = str(Path(k).parent) if Path(k).parent != Path(".") else ""
                out.append({"fileId": k, "removed": k not in now, "file": {"parents": [parent]}})
        return out, json.dumps(now)


class ScriptedModel:
    """Answers from the corpus ground truth, quoting the printed line. Pauses so the live steps can be seen."""

    def __init__(self, pause: float) -> None:
        self.pause = pause
        self.truth = json.loads((CORPUS / "ground_truth.json").read_text())["documents"]

    def parse(self, *, model, system, content, output, effort="medium"):
        from docintel.llm import CallStats
        from docintel.schemas import DocumentClassification, DocumentExtraction, ExtractedFund, ExtractedValue

        time.sleep(self.pause)
        text = " ".join(b.get("text", "") for b in content if isinstance(b, dict))
        m = re.search(r"File name: (.+?)(?:\n|\. This is a scanned)", text)
        name = m.group(1).strip() if m else ""
        doc = self.truth.get(name, {})
        stats = CallStats(model, int(self.pause * 1000), 4000, 600)
        if output is DocumentClassification:
            ok = doc.get("financial", False)
            return DocumentClassification(doc_type=doc.get("doc_type", "other") if ok else "other", is_financial=ok,
                                          reason="fund document" if ok else "not about a fund"), stats
        funds: dict[str, list] = {}
        for f in doc.get("facts", []):
            hit = _find(f, text)
            if hit:
                printed, quote, value = hit
                period = f["period_end"][:7] if f["metric"] == "monthly_return" else f["period_end"]
                funds.setdefault(f["fund"], []).append(ExtractedValue(
                    metric=f["metric"], period=period, value_as_printed=printed, value=value, unit="percent",
                    source_quote=quote, page=1))
        from docintel.schemas import ExtractedGrid

        grids = [ExtractedGrid(grid_id=g, role="net") for g in dict.fromkeys(re.findall(r"\b(G\d+): page", text))]
        fund_names = list(dict.fromkeys(f["fund"] for f in doc.get("facts", [])))
        if grids and len(fund_names) == 1:  # code found the grids; the reader only says whose they are
            funds.setdefault(fund_names[0], [])
        as_of = max((f["period_end"] for f in doc.get("facts", [])), default=None)
        return DocumentExtraction(doc_type=doc.get("doc_type", "other"), as_of_date=as_of,
                                  funds=[ExtractedFund(fund_name=k, values=v, grids=grids if len(fund_names) == 1 else [])
                                         for k, v in funds.items()]), stats


def _find(fact: dict, text: str):
    if fact["metric"] not in ("monthly_return", "ytd_return", "management_fee_rate", "performance_fee_rate") or fact["text_value"]:
        return None
    pct = fact["value"] * 100
    for fmt in (f"{pct:+.2f}%", f"{pct:.2f}%", f"({abs(pct):.2f})%", f"{pct:.1f}%", f"{pct:.0f}%"):
        i = text.find(fmt)
        if i >= 0:
            start = max(text.rfind("\n", 0, i), text.rfind(". ", 0, i) + 1, 0)
            end = min(x for x in (text.find("\n", i), text.find(". ", i), len(text)) if x >= 0)
            value = -abs(pct) if fmt.startswith("(") else float(fmt.strip("%+()"))
            return fmt, text[start:end].strip(), value
    return None


if __name__ == "__main__":
    main()
