"""Local folder connector: same contract as Drive. Used for the demo corpus, evals and tests."""

from __future__ import annotations

import mimetypes
from datetime import datetime, timezone
from pathlib import Path

from .base import RemoteFile


class LocalFolder:
    source = "local"

    def __init__(self, root: str | Path) -> None:
        self.root = Path(root)

    def list_files(self):
        for p in sorted(self.root.rglob("*")):
            if p.is_file() and not p.name.startswith(".") and p.suffix.lower() != ".json":
                st = p.stat()
                yield RemoteFile(
                    source_id=str(p.resolve()),
                    name=p.name,
                    mime_type=mimetypes.guess_type(p.name)[0] or "application/octet-stream",
                    modified_at=datetime.fromtimestamp(st.st_mtime, tz=timezone.utc),
                    version_tag=f"{st.st_mtime_ns}:{st.st_size}",
                    path=str(p.parent.relative_to(self.root)) if p.parent != self.root else None,
                )

    def download(self, f: RemoteFile):
        return Path(f.source_id).read_bytes(), f.name, f.mime_type
