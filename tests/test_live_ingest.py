"""New data is read as soon as it lands: the Drive watcher, the live feed, uploads and duplicates."""

import os
import time
from datetime import datetime, timezone

import pytest

from docintel import activity, llm
from docintel.connectors.base import RemoteFile
from tests.test_pipeline import ScriptedCsvLLM

os.environ["DOCINTEL_NO_SYNC"] = "1"

CSV = "as_of_date,fund_name,net_return\n2026-01-31,Alpha Fund,0.01\n2026-02-28,Alpha Fund,0.02\n"
CSV2 = "as_of_date,fund_name,net_return\n2026-01-31,Beta Fund,0.03\n2026-02-28,Beta Fund,-0.01\n"


class FakeDrive:
    """The DriveFolder surface the watcher uses: a listing, downloads, and a changes feed."""

    source = "gdrive"

    def __init__(self):
        self.files: dict[str, tuple[str, bytes, str | None, str]] = {}  # id -> (name, bytes, path, parent folder id)
        self.folder_ids = {"root-folder"}
        self.pending: list[dict] = []
        self.listings = 0
        self.token = 0

    def add(self, fid, name, data, path=None, parent="root-folder"):
        self.files[fid] = (name, data, path, parent)
        self.pending.append({"fileId": fid, "file": {"parents": [parent]}})

    def folder_name(self):
        return "Fund documents"

    def list_files(self):
        self.listings += 1
        for fid, (name, data, path, _) in self.files.items():
            yield RemoteFile(fid, name, "text/csv", datetime.now(timezone.utc), str(hash(data)), path)

    def download(self, f):
        return self.files[f.source_id][1], f.name, "text/csv"

    def start_token(self):  # like Drive's: changes made before the token was taken are not reported after it
        self.pending = []
        return str(self.token)

    def changes(self, token):
        out, self.pending = self.pending, []
        self.token += 1
        return out, str(self.token)


@pytest.fixture()
def scripted(db):
    activity.clear()
    llm.set_client(ScriptedCsvLLM())
    yield
    llm.set_client(None)
    activity.clear()


def _watcher(drive):
    from docintel.db import session_scope, set_state
    from docintel.sync import BackgroundSync

    with session_scope() as s:
        set_state(s, "drive_folder_id", "root-folder")
    return BackgroundSync(interval=3600, poll=3600, connector=lambda: drive, start=False)  # the test drives tick()


def test_change_feed_filter_only_reacts_to_the_watched_tree():
    from docintel.sync import touches_folder

    folders, files = {"root", "sub"}, {"f1"}
    assert not touches_folder([], folders, files)
    assert not touches_folder([{"fileId": "elsewhere", "file": {"parents": ["other"]}}], folders, files)
    assert touches_folder([{"fileId": "new", "file": {"parents": ["sub"]}}], folders, files)  # a file in a subfolder
    assert touches_folder([{"fileId": "f1", "removed": True}], folders, files)  # a known file deleted
    assert touches_folder([{"fileId": "sub", "file": {"parents": ["root"]}}], folders, files)  # a folder renamed or moved


def test_watcher_lists_the_folder_only_when_something_in_it_changed(scripted):
    drive = FakeDrive()
    drive.add("a", "alpha.csv", CSV.encode())
    w = _watcher(drive)
    w.tick()  # first pass: full listing, the file is read
    assert drive.listings == 1 and w.last_report.ingested == ["alpha.csv"]
    w.tick()  # nothing changed: one changes call, no listing
    assert drive.listings == 1
    drive.pending.append({"fileId": "unrelated", "file": {"parents": ["somewhere-else"]}})
    w.tick()  # a change elsewhere in the user's Drive is ignored
    assert drive.listings == 1
    drive.folder_ids.add("q4")  # a new subfolder dropped in, with a file inside it
    drive.add("b", "beta.csv", CSV2.encode(), path="Q4 letters", parent="q4")
    w.tick()
    assert drive.listings == 2 and w.last_report.ingested == ["beta.csv"]
    assert w.status()["state"] == "watching" and w.status()["folder_name"] == "Fund documents"

    items = {i["name"]: i for i in activity.feed()}
    assert items["beta.csv"]["stage"] == "done" and items["beta.csv"]["path"] == "Q4 letters"
    assert items["beta.csv"]["summary"]["values_accepted"] == 2 and items["beta.csv"]["summary"]["funds"] == ["Beta Fund"]
    assert items["beta.csv"]["source"] == "Drive" and items["beta.csv"]["document_id"]


def test_removed_file_shows_in_the_feed(scripted):
    drive = FakeDrive()
    drive.add("a", "alpha.csv", CSV.encode())
    w = _watcher(drive)
    w.tick()
    del drive.files["a"]
    drive.pending.append({"fileId": "a", "removed": True})
    w.tick()
    assert w.last_report.removed == ["alpha.csv"]
    assert activity.feed()[0]["stage"] == "removed"


def test_an_upload_that_is_also_in_drive_is_read_once(scripted):
    first = activity.ingest(source="gdrive", source_id="x", name="alpha.csv", data=CSV.encode(), mime_type="text/csv")
    assert first
    again = activity.ingest(source="upload", source_id="alpha copy.csv", name="alpha copy.csv", data=CSV.encode(), mime_type="text/csv")
    assert again is None
    item = activity.feed()[0]
    assert item["stage"] == "duplicate" and item["summary"]["same_as"] == "alpha.csv" and item["document_id"] == first


def test_the_feed_shows_the_step_a_document_is_on(db):
    from docintel import trace

    activity.clear()
    k = activity.key("upload", "x.pdf")
    activity.note(k, name="x.pdf", stage="reading", document_id=42)
    with trace.start("ingest", "x.pdf", 42) as t:
        with t.span("validate"):
            row = activity.feed()[0]
    assert row["step"] == "Checking every value against the page" and row["elapsed_ms"] >= 0
    assert activity.feed()[0]["step"] is None  # the run ended
    activity.clear()


def test_upload_endpoint_reads_files_through_the_feed(scripted):
    from fastapi.testclient import TestClient

    from api.server import app

    c = TestClient(app)
    r = c.post("/api/upload", files=[("files", ("alpha.csv", CSV.encode(), "text/csv"))])
    assert r.json()["queued"] == 1
    for _ in range(100):
        items = c.get("/api/activity").json()["items"]
        if items and items[0]["stage"] not in activity.ACTIVE:
            break
        time.sleep(0.05)
    assert items[0]["name"] == "alpha.csv" and items[0]["stage"] == "done" and items[0]["source"] == "Upload"


def test_folder_links_of_every_shape():
    from docintel.connectors.gdrive import folder_id_from

    assert folder_id_from("https://drive.google.com/drive/folders/1hj9XvR5?usp=sharing") == "1hj9XvR5"
    assert folder_id_from("https://drive.google.com/open?id=1abcDEF") == "1abcDEF"
    assert folder_id_from(" 1abcDEF ") == "1abcDEF"


def test_local_folder_reports_the_subfolder(tmp_path):
    from docintel.connectors.local import LocalFolder

    (tmp_path / "Q4 letters").mkdir()
    (tmp_path / "Q4 letters" / "a.csv").write_text(CSV)
    (tmp_path / "b.csv").write_text(CSV)
    paths = {f.name: f.path for f in LocalFolder(tmp_path).list_files()}
    assert paths == {"a.csv": "Q4 letters", "b.csv": None}


def test_several_watched_folders_one_per_fund(db, monkeypatch):
    """Only the folders a person added are listed; each file's path starts with its folder; a file in two is read once;
    removing a folder takes it off the list (its documents then leave on the next pass, as a deleted file's do)."""
    from docintel.connectors import gdrive
    from docintel.db import session_scope
    from docintel.sync import drive_connector, folder_names, set_watched_folders, watched_folders

    class Part:
        def __init__(self, folder_id, creds=None):
            self.folder_id, self.folder_ids, self.skipped = folder_id, {folder_id}, []
            self.service = None

        def folder_name(self):
            return {"f-aster": "Aster", "f-cobalt": "Cobalt"}[self.folder_id]

        def list_files(self):
            files = {"f-aster": [("a1", "aster_oct.pdf", None)], "f-cobalt": [("c1", "cobalt_oct.pdf", "Q4"), ("a1", "aster_oct.pdf", None)]}
            for fid, name, path in files[self.folder_id]:
                yield RemoteFile(fid, name, "application/pdf", None, "v1", path)
            self.folder_ids = {self.folder_id, self.folder_id + "-sub"}

    monkeypatch.setattr(gdrive, "DriveFolder", Part)
    monkeypatch.setattr(gdrive, "load_credentials", lambda: object())
    assert drive_connector() is None  # nothing is listed until a folder is added
    with session_scope() as s:
        set_watched_folders(s, ["f-aster"], {"f-aster": "Aster"})
        set_watched_folders(s, [*watched_folders(s), "f-cobalt", "f-aster"], {"f-cobalt": "Cobalt"})
        assert watched_folders(s) == ["f-aster", "f-cobalt"] and folder_names(s) == {"f-aster": "Aster", "f-cobalt": "Cobalt"}
    conn = drive_connector()
    files = list(conn.list_files())
    assert [(f.source_id, f.path) for f in files] == [("a1", "Aster"), ("c1", "Cobalt/Q4")]
    assert conn.folder_ids == {"f-aster", "f-aster-sub", "f-cobalt", "f-cobalt-sub"}
    assert conn.folder_name() == "Aster, Cobalt"
    with session_scope() as s:
        set_watched_folders(s, ["f-cobalt"])
        assert watched_folders(s) == ["f-cobalt"] and folder_names(s) == {"f-cobalt": "Cobalt"}
    assert isinstance(drive_connector(), Part)
