"""Google Drive connector (OAuth, read-only scope).

Sync strategy: Drive's changes feed is asked every few seconds whether anything
changed (one small call that returns only changes since the last token). Only
when a change touches the watched folder, a file in it or any folder inside it
is the folder listed again and each file's md5/modifiedTime compared with what
was ingested. Push notifications (changes.watch) would remove even that wait,
but they need a public HTTPS endpoint, which an app running on a laptop does not
have; a hosted deployment would swap the poll for them and keep everything else.
"""

from __future__ import annotations

import contextvars
import dataclasses
import io
import json
import os
import re
from datetime import datetime

from google.auth.transport.requests import Request
from google.oauth2.credentials import Credentials
from google_auth_oauthlib.flow import InstalledAppFlow
from googleapiclient.discovery import build
from googleapiclient.http import MediaIoBaseDownload

from ..config import settings
from .base import RemoteFile

SCOPES = ["https://www.googleapis.com/auth/drive.readonly"]
FOLDER_MIME = "application/vnd.google-apps.folder"
# Native Google formats have no bytes; export them to something the parsers read.
EXPORTS = {
    "application/vnd.google-apps.document": ("text/html", ".html"),
    "application/vnd.google-apps.spreadsheet": ("text/csv", ".csv"),
}
READABLE_EXT = (".pdf", ".csv", ".html", ".htm", ".eml", ".txt")
SUPPORTED_MIME = {
    "application/pdf", "text/html", "text/csv", "text/plain", "message/rfc822", "application/vnd.ms-excel",
    *EXPORTS,
}


class DriveNotConnected(RuntimeError):
    pass


# On the hosted app each signed-in browser connects its own Google account through the web sign-in below. The API puts
# that browser's credentials here for one request (and copies them into the watcher it starts). Hosted, nothing falls
# back to a token file on the server.
_session_creds: contextvars.ContextVar[Credentials | None] = contextvars.ContextVar("docintel_drive_creds", default=None)


def use_credentials(creds: Credentials | None) -> contextvars.Token:
    return _session_creds.set(creds)


def reset_credentials(token: contextvars.Token) -> None:
    _session_creds.reset(token)


def web_client_config() -> dict | None:
    """The OAuth client for the hosted sign-in: a "Web application" client JSON, from GOOGLE_OAUTH_CLIENT_JSON (the
    JSON itself, e.g. a Fly secret) or from the client file. None when neither holds a web client."""
    raw = os.getenv("GOOGLE_OAUTH_CLIENT_JSON")
    if not raw and settings.google_client_secrets.exists():
        raw = settings.google_client_secrets.read_text()
    try:
        cfg = json.loads(raw) if raw else None
    except ValueError:
        return None
    return cfg if cfg and "web" in cfg else None


def redirect_uri() -> str:
    return f"{settings.public_url}/api/connect/oauth/callback"


def web_sign_in_url() -> tuple[str, str, str | None]:
    """Start the hosted sign-in: (url to send the browser to, state, PKCE verifier). State and verifier are kept by
    the caller (in the browser's encrypted session) and handed back to ``web_finish``."""
    from google_auth_oauthlib.flow import Flow

    cfg = web_client_config()
    if cfg is None:
        raise FileNotFoundError("No Google web OAuth client is configured (GOOGLE_OAUTH_CLIENT_JSON).")
    flow = Flow.from_client_config(cfg, SCOPES, redirect_uri=redirect_uri(), autogenerate_code_verifier=True)
    url, state = flow.authorization_url(access_type="offline", prompt="consent")
    return url, state, flow.code_verifier


def web_finish(code: str, state: str, verifier: str | None) -> Credentials:
    """Trade the code Google sent back for credentials."""
    from google_auth_oauthlib.flow import Flow

    flow = Flow.from_client_config(web_client_config(), SCOPES, redirect_uri=redirect_uri(), state=state,
                                   code_verifier=verifier, autogenerate_code_verifier=False)
    flow.fetch_token(code=code)
    return flow.credentials


def credentials_from(saved: dict) -> Credentials:
    """Rebuild credentials from what the session keeps (tokens and expiry only; the client secret stays server-side)."""
    web = (web_client_config() or {}).get("web", {})
    expiry = saved.get("expiry")
    return Credentials(token=saved.get("token"), refresh_token=saved.get("refresh_token"),
                       token_uri=web.get("token_uri", "https://oauth2.googleapis.com/token"),
                       client_id=web.get("client_id"), client_secret=web.get("client_secret"), scopes=SCOPES,
                       expiry=datetime.fromisoformat(expiry).replace(tzinfo=None) if expiry else None)


def to_saved(creds: Credentials) -> dict:
    return {"token": creds.token, "refresh_token": creds.refresh_token,
            "expiry": creds.expiry.isoformat() if creds.expiry else None}


def load_credentials() -> Credentials | None:
    creds = _session_creds.get()
    if creds is not None or settings.hosted:
        if creds is not None and creds.expired and creds.refresh_token:
            creds.refresh(Request())
        return creds if creds is not None and creds.valid else None
    path = settings.google_token_path
    if not path.exists():
        return None
    creds = Credentials.from_authorized_user_file(str(path), SCOPES)
    if creds and creds.expired and creds.refresh_token:
        creds.refresh(Request())
        path.write_text(creds.to_json())
    return creds if creds and creds.valid else None


def connect_interactive() -> Credentials:
    """Run the OAuth consent flow in the local browser and store the token."""
    if not settings.google_client_secrets.exists():
        raise FileNotFoundError(
            f"Google OAuth client file not found at {settings.google_client_secrets}. See README: 'Google OAuth setup'."
        )
    flow = InstalledAppFlow.from_client_secrets_file(str(settings.google_client_secrets), SCOPES)
    creds = flow.run_local_server(port=0, prompt="consent")
    settings.google_token_path.parent.mkdir(parents=True, exist_ok=True)
    settings.google_token_path.write_text(creds.to_json())
    return creds


def disconnect() -> None:
    settings.google_token_path.unlink(missing_ok=True)


def folder_id_from(text: str) -> str:
    """Accept a raw folder id or any Drive folder URL."""
    m = re.search(r"/folders/([A-Za-z0-9_-]+)", text) or re.search(r"[?&]id=([A-Za-z0-9_-]+)", text)
    return m.group(1) if m else text.strip()


def readable(mime: str, name: str) -> bool:
    return mime in SUPPORTED_MIME or name.lower().endswith(READABLE_EXT)


class DriveFolder:
    source = "gdrive"

    def __init__(self, folder_id: str, creds: Credentials | None = None, recursive: bool = True) -> None:
        creds = creds or load_credentials()
        if creds is None:
            raise DriveNotConnected("Google Drive is not connected")
        self.service = build("drive", "v3", credentials=creds, cache_discovery=False)
        self.folder_id = folder_id
        self.recursive = recursive
        self.folder_ids: set[str] = {folder_id}  # the watched folder and every folder under it, as of the last listing
        self.skipped: list[str] = []  # files in the folder that are not a format the app reads

    def folder_name(self) -> str:
        return self.service.files().get(fileId=self.folder_id, fields="name", supportsAllDrives=True).execute()["name"]

    def list_folders(self, limit: int = 50, query: str | None = None) -> list[dict]:
        """Folders the user can see, most recently changed first; ``query`` matches on the name."""
        q = f"mimeType='{FOLDER_MIME}' and trashed=false"
        if query and query.strip():
            q += " and name contains '" + query.strip().replace("\\", "\\\\").replace("'", "\\'") + "'"
        resp = self.service.files().list(
            q=q, fields="files(id,name,modifiedTime)", pageSize=limit,
            orderBy="modifiedTime desc", includeItemsFromAllDrives=True, supportsAllDrives=True,
        ).execute()
        return resp.get("files", [])

    def list_files(self):
        """Every readable file in the folder and in the folders inside it, however deep."""
        pending = [(self.folder_id, None)]
        folders, skipped = {self.folder_id}, []
        while pending:
            parent, path = pending.pop()
            token = None
            while True:
                resp = self.service.files().list(
                    q=f"'{parent}' in parents and trashed=false",
                    fields="nextPageToken, files(id,name,mimeType,modifiedTime,md5Checksum)",
                    pageSize=200, pageToken=token, includeItemsFromAllDrives=True, supportsAllDrives=True,
                ).execute()
                for f in resp.get("files", []):
                    if f["mimeType"] == FOLDER_MIME:
                        if self.recursive:
                            folders.add(f["id"])
                            pending.append((f["id"], f"{path}/{f['name']}" if path else f["name"]))
                        continue
                    if not readable(f["mimeType"], f["name"]):
                        skipped.append(f"{path}/{f['name']}" if path else f["name"])
                        continue
                    yield RemoteFile(
                        source_id=f["id"],
                        name=f["name"],
                        mime_type=f["mimeType"],
                        modified_at=datetime.fromisoformat(f["modifiedTime"].replace("Z", "+00:00")),
                        version_tag=f.get("md5Checksum") or f["modifiedTime"],
                        path=path,
                    )
                token = resp.get("nextPageToken")
                if not token:
                    break
        self.folder_ids, self.skipped = folders, skipped

    def preview(self, limit: int = 1000) -> dict:
        """What watching this folder would mean, before the user commits to it."""
        files = []
        for f in self.list_files():
            files.append(f)
            if len(files) >= limit:
                break
        kinds: dict[str, int] = {}
        for f in files:
            if f.mime_type == "application/vnd.google-apps.document":
                k = "Google Doc"
            elif f.mime_type == "application/vnd.google-apps.spreadsheet":
                k = "Google Sheet"
            else:
                k = f.name.rsplit(".", 1)[-1].upper() if "." in f.name else "other"
            kinds[k] = kinds.get(k, 0) + 1
        newest = sorted(files, key=lambda f: f.modified_at or datetime.min, reverse=True)
        return {"id": self.folder_id, "name": self.folder_name(), "files": len(files), "kinds": kinds,
                "subfolders": len(self.folder_ids) - 1, "skipped": self.skipped[:20], "skipped_count": len(self.skipped),
                "sample": [{"name": f.name, "path": f.path} for f in newest[:8]], "truncated": len(files) >= limit}

    # The changes feed: a cheap "has anything happened?" between full listings.
    def start_token(self) -> str:
        return self.service.changes().getStartPageToken(supportsAllDrives=True).execute()["startPageToken"]

    def changes(self, token: str) -> tuple[list[dict], str]:
        """Changes since ``token`` across everything the user can see, and the token to ask from next time."""
        out = []
        while True:
            resp = self.service.changes().list(
                pageToken=token, pageSize=1000, spaces="drive", includeItemsFromAllDrives=True, supportsAllDrives=True,
                fields="nextPageToken, newStartPageToken, changes(fileId, removed, file(parents, trashed, mimeType))",
            ).execute()
            out.extend(resp.get("changes", []))
            if resp.get("newStartPageToken"):
                return out, resp["newStartPageToken"]
            token = resp["nextPageToken"]

    def download(self, f: RemoteFile):
        return _download(self.service, f)


class DriveFolders:
    """Several watched folders as one source: one per fund, say. Files are listed folder by folder, each path starts
    with its folder's name, and a file that sits in two of them is read once. One changes feed serves them all."""

    source = "gdrive"

    def __init__(self, folder_ids: list[str], creds: Credentials | None = None) -> None:
        creds = creds or load_credentials()
        if creds is None:
            raise DriveNotConnected("Google Drive is not connected")
        self.parts = [DriveFolder(i, creds) for i in folder_ids]
        self.folder_ids: set[str] = set(folder_ids)
        self.skipped: list[str] = []
        self._names: dict[str, str] = {}

    def _name(self, part: DriveFolder) -> str:
        if part.folder_id not in self._names:
            self._names[part.folder_id] = part.folder_name()
        return self._names[part.folder_id]

    def folder_name(self) -> str:
        names = [self._name(p) for p in self.parts]
        return ", ".join(names[:2]) + (f" and {len(names) - 2} more" if len(names) > 2 else "")

    def list_files(self):
        seen: set[str] = set()
        folders: set[str] = set()
        skipped: list[str] = []
        for part in self.parts:
            name = self._name(part)
            for f in part.list_files():
                if f.source_id in seen:
                    continue
                seen.add(f.source_id)
                yield dataclasses.replace(f, path=f"{name}/{f.path}" if f.path else name)
            folders |= part.folder_ids
            skipped += [f"{name}/{x}" for x in part.skipped]
        self.folder_ids, self.skipped = folders, skipped

    def start_token(self) -> str:
        return self.parts[0].start_token()

    def changes(self, token: str) -> tuple[list[dict], str]:
        return self.parts[0].changes(token)

    def download(self, f: RemoteFile):  # by file id: any of the folders' Drive clients fetches it
        return self.parts[0].download(f)


def _download(service, f: RemoteFile):
    if f.mime_type in EXPORTS:
        mime, ext = EXPORTS[f.mime_type]
        data = service.files().export(fileId=f.source_id, mimeType=mime).execute()
        return data, f.name + ext, mime
    buf = io.BytesIO()
    req = service.files().get_media(fileId=f.source_id, supportsAllDrives=True)
    downloader = MediaIoBaseDownload(buf, req)
    done = False
    while not done:
        _, done = downloader.next_chunk()
    return buf.getvalue(), f.name, f.mime_type
