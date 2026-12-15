"""Make deploy/seed/ from a processed workspace on this machine, for the hosted demo's first boot.

    python -m deploy.make_seed                       # from data/docintel.db
    python -m deploy.make_seed --db data/other.db

A consistent copy (SQLite's backup API, safe while the app is running), the source files the documents point to,
the stored model requests (data/blobs, for call replay) and the public documents. Drive tokens and Drive folder
state are left out. deploy/seed/ is in .gitignore: it is built into the image, never committed.
"""

from __future__ import annotations

import argparse
import shutil
import sqlite3
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "deploy" / "seed"


def main() -> None:
    p = argparse.ArgumentParser()
    p.add_argument("--db", default=str(ROOT / "data" / "docintel.db"))
    args = p.parse_args()
    src_db = Path(args.db)
    data = src_db.parent
    shutil.rmtree(OUT, ignore_errors=True)
    (OUT / "files").mkdir(parents=True)
    src, dst = sqlite3.connect(f"file:{src_db}?mode=ro", uri=True), sqlite3.connect(OUT / "docintel.db")
    src.backup(dst)
    src.close()
    dst.execute("DELETE FROM sync_state WHERE key IN ('drive_folder_id', 'drive_folder_names') OR key LIKE 'last_sync:gdrive%'")
    dst.commit()
    paths = [r[0] for r in dst.execute("SELECT raw_bytes_path FROM documents WHERE raw_bytes_path IS NOT NULL")]
    docs = dst.execute("SELECT count(*) FROM documents WHERE status != 'superseded'").fetchone()[0]
    dst.execute("VACUUM")
    dst.close()
    copied = 0
    for path in paths:
        f = data / "files" / Path(path).name
        if f.exists():
            shutil.copy2(f, OUT / "files" / f.name)
            copied += 1
    for sub in ("blobs", "public_funds"):
        if (data / sub).exists():
            shutil.copytree(data / sub, OUT / sub)
    size = sum(f.stat().st_size for f in OUT.rglob("*") if f.is_file()) / 2**20
    print(f"seed: {docs} documents, {copied} of {len(paths)} source files, {size:.1f} MB in {OUT}")


if __name__ == "__main__":
    main()
