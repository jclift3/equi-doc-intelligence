"""Sync worker: poll a connector, ingest anything new or changed.

    python -m docintel.sync auth                    # Google OAuth consent in the browser
    python -m docintel.sync watch --folder <id|url> # poll Drive every SYNC_INTERVAL_SECONDS
    python -m docintel.sync once --local evals/corpus
"""

from __future__ import annotations

import argparse
import logging
import threading
import time
from dataclasses import dataclass, field

from .config import settings
from .db import get_state, init_db, session_scope, set_state
from sqlalchemy import select

from .pipeline import ingest_bytes

log = logging.getLogger("docintel.sync")


@dataclass
class SyncReport:
    seen: int = 0
    ingested: list[str] = field(default_factory=list)
    removed: list[str] = field(default_factory=list)
    recovered: list[str] = field(default_factory=list)
    errors: list[str] = field(default_factory=list)


def sync_once(connector) -> SyncReport:
    from .pipeline import recover

    report = SyncReport()
    report.recovered = recover()  # interrupted or transiently failed documents from an earlier run
    files = list(connector.list_files())  # a listing error raises here, before anything is retired
    for f in files:
        report.seen += 1
        key = f"seen:{connector.source}:{f.source_id}"
        with session_scope() as s:
            if get_state(s, key) == f.version_tag:
                continue
        try:
            data, name, mime = connector.download(f)
            doc_id = ingest_bytes(
                source=connector.source, source_id=f.source_id, name=name, data=data,
                mime_type=mime, modified_at=f.modified_at,
            )
            if doc_id:
                report.ingested.append(name)
                log.info("ingested %s", name)
            with session_scope() as s:
                set_state(s, key, f.version_tag)
        except Exception as e:  # one bad file must not stop the folder
            log.exception("failed on %s", f.name)
            report.errors.append(f"{f.name}: {e}")
    report.removed = retire_missing(connector.source, {f.source_id for f in files})
    with session_scope() as s:  # cheap, and catches values a removed or replaced file used to confirm
        from .db import Fund
        from .pipeline import corroborate

        corroborate(s, set(s.scalars(select(Fund.id))))
    with session_scope() as s:
        set_state(s, f"last_sync:{connector.source}", time.strftime("%Y-%m-%dT%H:%M:%S%z"))
    if report.ingested or report.removed:
        try:  # new text becomes searchable as part of the same sync; search also catches up by itself
            from .retrieve import sync_index

            sync_index()
        except Exception as e:
            log.warning("search index not updated: %s", e)
    return report


def retire_missing(source: str, present: set[str]) -> list[str]:
    """A file deleted from the folder no longer counts: its document is superseded and its values leave the table."""
    from sqlalchemy import select

    from .db import Document, SyncState

    removed = []
    with session_scope() as s:
        for d in s.scalars(select(Document).where(Document.source == source, Document.status != "superseded")):
            if d.source_id not in present:
                d.status, d.error = "superseded", "removed from the source folder"
                d.facts.clear()
                removed.append(d.name)
                st = s.get(SyncState, f"seen:{source}:{d.source_id}")
                if st is not None:
                    s.delete(st)
    return removed


def drive_connector():
    from .connectors.gdrive import DriveFolder

    with session_scope() as s:
        folder = get_state(s, "drive_folder_id") or settings.drive_folder_id
    if not folder:
        return None
    return DriveFolder(folder)


class BackgroundSync:
    """Daemon thread used by the UI so dropping a file in Drive is enough."""

    def __init__(self, interval: int | None = None) -> None:
        self.interval = interval or settings.sync_interval_seconds
        self.last_report: SyncReport | None = None
        self.last_error: str | None = None
        self._stop = threading.Event()
        self._wake = threading.Event()
        self._thread = threading.Thread(target=self._run, daemon=True, name="drive-sync")
        self._thread.start()

    def trigger(self) -> None:
        self._wake.set()

    def _run(self) -> None:
        while not self._stop.is_set():
            try:
                conn = drive_connector()
                if conn is not None:
                    self.last_report = sync_once(conn)
                    self.last_error = None
            except Exception as e:  # not connected yet, network blip, etc.
                self.last_error = f"{type(e).__name__}: {e}"
            self._wake.wait(self.interval)
            self._wake.clear()


def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    p = argparse.ArgumentParser()
    p.add_argument("command", choices=["auth", "once", "watch"])
    p.add_argument("--folder", help="Drive folder id or URL")
    p.add_argument("--local", help="Local folder instead of Drive")
    args = p.parse_args()
    init_db()

    if args.command == "auth":
        from .connectors.gdrive import connect_interactive

        connect_interactive()
        print("Google Drive connected.")
        return

    if args.local:
        from .connectors.local import LocalFolder

        conn = LocalFolder(args.local)
    else:
        from .connectors.gdrive import DriveFolder, folder_id_from

        if args.folder:
            with session_scope() as s:
                set_state(s, "drive_folder_id", folder_id_from(args.folder))
        conn = drive_connector()
        if conn is None:
            raise SystemExit("No Drive folder set. Pass --folder <id or URL>.")

    while True:
        r = sync_once(conn)
        print(f"seen {r.seen}, ingested {len(r.ingested)}, errors {len(r.errors)}")
        if args.command == "once":
            break
        time.sleep(settings.sync_interval_seconds)


if __name__ == "__main__":
    main()
