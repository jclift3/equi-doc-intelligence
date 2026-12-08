"""Sync worker: poll a connector, ingest anything new or changed.

    python -m docintel.sync auth                    # Google OAuth consent in the browser
    python -m docintel.sync watch --folder <id|url> # watch Drive's changes feed every WATCH_POLL_SECONDS
    python -m docintel.sync once --local evals/corpus
"""

from __future__ import annotations

import argparse
import contextvars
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
    removed_ids: list[tuple[str, str]] = field(default_factory=list)


def sync_once(connector) -> SyncReport:
    from . import activity
    from .pipeline import recover

    report = SyncReport()
    report.recovered = recover()  # interrupted or transiently failed documents from an earlier run
    files = list(connector.list_files())  # a listing error raises here, before anything is retired
    report.seen = len(files)
    todo = []
    with session_scope() as s:
        for f in files:
            if get_state(s, f"seen:{connector.source}:{f.source_id}") != f.version_tag:
                todo.append(f)
    for f in todo:  # the whole batch shows up in the feed at once, then is read one file at a time
        activity.note(activity.key(connector.source, f.source_id), name=f.name, path=f.path,
                      source=activity.SOURCES.get(connector.source, connector.source), stage="queued")
    for f in todo:
        k = activity.key(connector.source, f.source_id)
        try:
            activity.note(k, stage="downloading")
            data, name, mime = connector.download(f)
            doc_id = activity.ingest(source=connector.source, source_id=f.source_id, name=name, data=data,
                                     mime_type=mime, modified_at=f.modified_at, path=f.path)
            if doc_id:
                report.ingested.append(name)
                log.info("ingested %s", name)
            with session_scope() as s:
                set_state(s, f"seen:{connector.source}:{f.source_id}", f.version_tag)
        except Exception as e:  # one bad file must not stop the folder
            log.exception("failed on %s", f.name)
            activity.note(k, stage="failed", error=f"{type(e).__name__}: {e}"[:300])
            report.errors.append(f"{f.name}: {e}")
    gone = retire_missing(connector.source, {f.source_id for f in files}, with_ids=True)
    report.removed, report.removed_ids = [n for n, _ in gone], gone
    for name, sid in report.removed_ids:
        activity.note(activity.key(connector.source, sid), name=name, stage="removed",
                      source=activity.SOURCES.get(connector.source, connector.source))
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


def retire_missing(source: str, present: set[str], with_ids: bool = False) -> list:
    """A file deleted from the folder no longer counts: its document is superseded and its values leave the table."""
    from sqlalchemy import select

    from .db import Document, SyncState

    removed = []
    with session_scope() as s:
        for d in s.scalars(select(Document).where(Document.source == source, Document.status != "superseded")):
            if d.source_id not in present:
                d.status, d.error = "superseded", "removed from the source folder"
                for f in d.facts:  # kept on record, no longer counted
                    f.status = "superseded"
                removed.append((d.name, d.source_id) if with_ids else d.name)
                st = s.get(SyncState, f"seen:{source}:{d.source_id}")
                if st is not None:
                    s.delete(st)
    return removed


# The folders the app watches. Nothing in Drive is listed or read until a person adds a folder here; one folder, a few,
# or one per fund. Stored as comma-separated ids under the key a single folder always used, so older state still reads.
FOLDERS_KEY, NAMES_KEY = "drive_folder_id", "drive_folder_names"


def watched_folders(s=None) -> list[str]:
    if s is None:
        with session_scope() as s:
            return watched_folders(s)
    raw = get_state(s, FOLDERS_KEY) or settings.drive_folder_id or ""
    return list(dict.fromkeys(x.strip() for x in raw.split(",") if x.strip()))


def folder_names(s) -> dict[str, str]:
    import json

    try:
        return json.loads(get_state(s, NAMES_KEY) or "{}")
    except ValueError:
        return {}


def set_watched_folders(s, ids: list[str], names: dict[str, str] | None = None) -> None:
    import json

    ids = list(dict.fromkeys(i for i in ids if i))
    set_state(s, FOLDERS_KEY, ",".join(ids) or None)
    keep = {**folder_names(s), **(names or {})}
    set_state(s, NAMES_KEY, json.dumps({i: keep[i] for i in ids if i in keep}) if ids else None)


def drive_connector():
    from .connectors.gdrive import DriveFolder, DriveFolders

    ids = watched_folders()
    if not ids:
        return None
    return DriveFolder(ids[0]) if len(ids) == 1 else DriveFolders(ids)


def touches_folder(changes: list[dict], folders: set[str], files: set[str]) -> bool:
    """Does any change in Drive's feed concern the watched tree: a file or folder in it, added, edited or removed?"""
    for c in changes:
        fid = c.get("fileId")
        if fid in files or fid in folders:
            return True
        if set((c.get("file") or {}).get("parents") or []) & folders:
            return True
    return False


class BackgroundSync:
    """Daemon thread that watches the Drive folder, so dropping a file in Drive is enough.

    Every ``poll`` seconds it asks Drive's changes feed what changed (one small call). The folder is listed again
    only when a change touches it, when asked to (a new folder was chosen, "Sync now"), and every ``interval``
    seconds as a safety net. New files then go through the same pipeline as an upload and show in the live feed.
    """

    def __init__(self, interval: int | None = None, poll: float | None = None, connector=None, start: bool = True) -> None:
        self.interval = interval or settings.sync_interval_seconds
        self.poll = poll if poll is not None else settings.watch_poll_seconds
        self._factory = connector or drive_connector
        self.last_report: SyncReport | None = None
        self.last_error: str | None = None
        self.state = "starting"  # starting | idle (no folder) | watching | syncing
        self.last_check: str | None = None
        self.last_change: str | None = None
        self.folder_name: str | None = None
        self._conn = None
        self._folder = None
        self._token: str | None = None
        self._files: set[str] = set()
        self._last_full = 0.0
        self._force = True
        self._stop = threading.Event()
        self._wake = threading.Event()
        # The watcher works with the credentials and model key of whoever started it (on the hosted app, one
        # signed-in browser); on a laptop the context is empty and the token file and .env are used.
        self._thread = threading.Thread(target=contextvars.copy_context().run, args=(self._run,), daemon=True,
                                        name="drive-sync")
        if start:
            self._thread.start()

    def trigger(self) -> None:
        """List the folder now (a new folder was chosen, or someone pressed Sync now)."""
        self._force = True
        self._wake.set()

    def stop(self) -> None:
        self._stop.set()
        self._wake.set()

    def status(self) -> dict:
        return {"state": self.state, "folder_name": self.folder_name, "poll_seconds": self.poll,
                "full_every_seconds": self.interval, "last_check": self.last_check, "last_change": self.last_change,
                "error": self.last_error}

    def _connector(self):
        folder = ",".join(watched_folders()) or None
        if folder != self._folder or self._conn is None:
            self._conn, self._folder, self._token, self._files, self.folder_name = None, folder, None, set(), None
            if folder:
                self._conn = self._factory()
                self._force = True
                try:
                    self.folder_name = self._conn.folder_name() if self._conn is not None else None
                except Exception:
                    self.folder_name = None
        return self._conn

    def tick(self) -> None:
        """One pass: a cheap look at the changes feed, and a full sync only when something touched the folder."""
        conn = self._connector()
        self.last_check = _stamp()
        if conn is None:
            self.state = "idle"
            return
        due = self._force or self._token is None or time.monotonic() - self._last_full >= self.interval
        if not due:
            changes, self._token = conn.changes(self._token)
            due = touches_folder(changes, getattr(conn, "folder_ids", set()), self._files)
            if due:
                self.last_change = _stamp()
        if due:
            self._force = False
            if self._token is None:  # taken before listing, so a change made during the listing is seen next time
                self._token = conn.start_token()
            self.state = "syncing"
            files: set[str] = set()
            self.last_report = sync_once(_Recording(conn, files))
            self._files = files
            self._last_full = time.monotonic()
        self.state = "watching"

    def _run(self) -> None:
        while not self._stop.is_set():
            try:
                self.tick()
                self.last_error = None
            except Exception as e:  # not connected yet, network blip, token revoked
                self.last_error = f"{type(e).__name__}: {e}"
                self._conn = None  # rebuilt on the next pass
                self.state = "watching" if self._folder else "idle"
            self._wake.wait(self.poll)
            self._wake.clear()


class _Recording:
    """Wraps a connector to remember which file ids the last listing saw (for matching removals in the feed)."""

    def __init__(self, conn, files: set[str]) -> None:
        self._conn, self._files = conn, files
        self.source = conn.source

    def list_files(self):
        for f in self._conn.list_files():
            self._files.add(f.source_id)
            yield f

    def download(self, f):
        return self._conn.download(f)


def _stamp() -> str:
    from datetime import datetime, timezone

    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    p = argparse.ArgumentParser()
    p.add_argument("command", choices=["auth", "once", "watch"])
    p.add_argument("--folder", help="Drive folder id or URL; several, comma-separated")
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
                set_watched_folders(s, [folder_id_from(x) for x in args.folder.split(",")])
        conn = drive_connector()
        if conn is None:
            raise SystemExit("No Drive folder set. Pass --folder <id or URL>.")

    if args.command == "watch" and not args.local:  # the changes feed, as the app runs it
        BackgroundSync()._thread.join()
    while True:
        r = sync_once(conn)
        print(f"seen {r.seen}, ingested {len(r.ingested)}, errors {len(r.errors)}")
        if args.command == "once":
            break
        time.sleep(settings.watch_poll_seconds)


if __name__ == "__main__":
    main()
