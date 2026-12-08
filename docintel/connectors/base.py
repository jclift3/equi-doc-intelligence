"""Connector contract. Drive today; Slack, market data or an SFTP drop would implement the same shape."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from typing import Iterable, Protocol


@dataclass(frozen=True)
class RemoteFile:
    source_id: str
    name: str
    mime_type: str
    modified_at: datetime | None
    version_tag: str  # anything that changes when content changes (md5, modifiedTime, mtime)
    path: str | None = None  # the subfolder it sits in, relative to the watched folder ("Q4 letters/Halcyon")


class Connector(Protocol):
    source: str

    def list_files(self) -> Iterable[RemoteFile]: ...

    def download(self, f: RemoteFile) -> tuple[bytes, str, str]:
        """Return (bytes, name, mime_type). Native formats may be exported (e.g. Google Doc -> HTML)."""
        ...
