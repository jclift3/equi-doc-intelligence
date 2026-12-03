"""Google Drive connector (OAuth, read-only scope).

Sync strategy: poll the watched folder's listing (one cheap API call) on an
interval and compare each file's md5/modifiedTime with what was ingested.
Drive push notifications need a public HTTPS endpoint, which a locally run app
does not have; polling is simpler and good enough at folder scale.
"""

from __future__ import annotations

import io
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
SUPPORTED_MIME = {
    "application/pdf", "text/html", "text/csv", "text/plain", "message/rfc822", "application/vnd.ms-excel",
    *EXPORTS,
}


class DriveNotConnected(RuntimeError):
    pass


def load_credentials() -> Credentials | None:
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
    m = re.search(r"/folders/([A-Za-z0-9_-]+)", text)
    return m.group(1) if m else text.strip()


class DriveFolder:
    source = "gdrive"

    def __init__(self, folder_id: str, creds: Credentials | None = None, recursive: bool = True) -> None:
        creds = creds or load_credentials()
        if creds is None:
            raise DriveNotConnected("Google Drive is not connected")
        self.service = build("drive", "v3", credentials=creds, cache_discovery=False)
        self.folder_id = folder_id
        self.recursive = recursive

    def folder_name(self) -> str:
        return self.service.files().get(fileId=self.folder_id, fields="name", supportsAllDrives=True).execute()["name"]

    def list_folders(self, limit: int = 50) -> list[dict]:
        resp = self.service.files().list(
            q=f"mimeType='{FOLDER_MIME}' and trashed=false", fields="files(id,name)", pageSize=limit,
            orderBy="modifiedTime desc", includeItemsFromAllDrives=True, supportsAllDrives=True,
        ).execute()
        return resp.get("files", [])

    def list_files(self):
        pending = [self.folder_id]
        while pending:
            parent = pending.pop()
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
                            pending.append(f["id"])
                        continue
                    if f["mimeType"] not in SUPPORTED_MIME and not f["name"].lower().endswith((".pdf", ".csv", ".html", ".htm", ".eml", ".txt")):
                        continue
                    yield RemoteFile(
                        source_id=f["id"],
                        name=f["name"],
                        mime_type=f["mimeType"],
                        modified_at=datetime.fromisoformat(f["modifiedTime"].replace("Z", "+00:00")),
                        version_tag=f.get("md5Checksum") or f["modifiedTime"],
                    )
                token = resp.get("nextPageToken")
                if not token:
                    break

    def download(self, f: RemoteFile):
        if f.mime_type in EXPORTS:
            mime, ext = EXPORTS[f.mime_type]
            data = self.service.files().export(fileId=f.source_id, mimeType=mime).execute()
            return data, f.name + ext, mime
        buf = io.BytesIO()
        req = self.service.files().get_media(fileId=f.source_id, supportsAllDrives=True)
        downloader = MediaIoBaseDownload(buf, req)
        done = False
        while not done:
            _, done = downloader.next_chunk()
        return buf.getvalue(), f.name, f.mime_type
