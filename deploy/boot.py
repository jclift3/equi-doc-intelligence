"""First boot of the hosted demo: put the seed workspace on the volume.

    python -m deploy.boot           # seed /data if it holds no database yet (runs before every start)
    python -m deploy.boot --reset   # put the seed back: every change reviewers made is dropped

The seed (deploy/seed/, made by ``python -m deploy.make_seed``) is a consistent copy of a processed workspace: the
database, the source files its values point to, the stored model requests and the public documents. Paths in the
database are rewritten to the volume. Nothing in it is a credential: Drive state and tokens are left out.
"""

from __future__ import annotations

import os
import shutil
import sqlite3
import sys
from pathlib import Path

SEED = Path(__file__).resolve().parent / "seed"
DATA = Path(os.getenv("DOCINTEL_DATA_DIR", "/data"))
DB = DATA / "docintel.db"


def seed(reset: bool = False) -> str:
    if not (SEED / "docintel.db").exists():
        return "no seed in the image; starting with an empty workspace"
    if DB.exists() and not reset:
        return f"workspace already on the volume ({DB})"
    DATA.mkdir(parents=True, exist_ok=True)
    for name in ("docintel.db", "docintel.db-wal", "docintel.db-shm"):
        (DATA / name).unlink(missing_ok=True)
    for sub in ("files", "blobs", "public_funds"):
        if reset:
            shutil.rmtree(DATA / sub, ignore_errors=True)
        if (SEED / sub).exists():
            shutil.copytree(SEED / sub, DATA / sub, dirs_exist_ok=True)
    tmp = DATA / "docintel.db.new"
    shutil.copy2(SEED / "docintel.db", tmp)
    con = sqlite3.connect(tmp)
    rows = con.execute("SELECT id, raw_bytes_path FROM documents WHERE raw_bytes_path IS NOT NULL").fetchall()
    for doc_id, path in rows:  # absolute paths from the machine the seed was made on
        con.execute("UPDATE documents SET raw_bytes_path = ? WHERE id = ?", (str(DATA / "files" / Path(path).name), doc_id))
    con.execute("DELETE FROM sync_state WHERE key IN ('drive_folder_id', 'drive_folder_names') OR key LIKE 'last_sync:gdrive%'")
    con.commit()
    con.close()
    tmp.rename(DB)
    return f"seeded {DB} with {len(rows)} documents"


if __name__ == "__main__":
    print("[boot]", seed(reset="--reset" in sys.argv), flush=True)
