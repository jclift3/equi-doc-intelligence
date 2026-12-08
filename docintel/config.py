"""Runtime configuration, read once from the environment (and .env if present)."""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path

from dotenv import load_dotenv

load_dotenv()

ROOT = Path(__file__).resolve().parent.parent
DATA_DIR = Path(os.getenv("DOCINTEL_DATA_DIR", ROOT / "data"))


@dataclass(frozen=True)
class ModelRoutes:
    """Which model does which job.

    Cheap, fast model for routing-style work (classification, CSV column mapping),
    a mid-tier model for extraction, a stronger one for escalation when
    deterministic validation fails, and a mid-tier model for Q&A.
    """

    classify: str = os.getenv("DOCINTEL_MODEL_CLASSIFY", "claude-haiku-5-5")
    extract: str = os.getenv("DOCINTEL_MODEL_EXTRACT", "claude-sonnet-5-5")
    escalate: str = os.getenv("DOCINTEL_MODEL_ESCALATE", "claude-opus-5-5")
    answer: str = os.getenv("DOCINTEL_MODEL_ANSWER", "claude-sonnet-5-5")
    # The taxonomy layer: the reader answers the narrow questions; the judge, a different model with a different
    # prompt that never sees the document, decides whether each quote supports its answer.
    read: str = os.getenv("DOCINTEL_MODEL_READ", "claude-sonnet-5-5")
    judge: str = os.getenv("DOCINTEL_MODEL_JUDGE", "claude-haiku-5-5")
    # Second review: when the checks or the judge hold an answer, a stronger model with the whole document tries to
    # settle it before a person is asked.
    # Embeddings for passage search (docintel/retrieve.py). "local:<model>" runs on this machine with no key;
    # "none" turns the meaning arm off and search uses keywords only.
    embed: str = os.getenv("DOCINTEL_MODEL_EMBED", "local:BAAI/bge-base-en-v1.5")
    resolve: str = os.getenv("DOCINTEL_MODEL_RESOLVE", os.getenv("DOCINTEL_MODEL_ESCALATE", "claude-opus-5-5"))


@dataclass(frozen=True)
class Settings:
    database_url: str = os.getenv("DATABASE_URL", f"sqlite:///{DATA_DIR / 'docintel.db'}")
    models: ModelRoutes = field(default_factory=ModelRoutes)
    google_client_secrets: Path = Path(
        os.getenv("GOOGLE_CLIENT_SECRETS", ROOT / "credentials.json")
    )
    google_token_path: Path = Path(os.getenv("GOOGLE_TOKEN_PATH", DATA_DIR / "google_token.json"))
    drive_folder_id: str | None = os.getenv("DRIVE_FOLDER_ID") or None
    # The watcher asks Drive's changes feed every WATCH_POLL_SECONDS and lists the whole folder only when something
    # in it changed; SYNC_INTERVAL_SECONDS is the safety-net full listing.
    watch_poll_seconds: float = float(os.getenv("WATCH_POLL_SECONDS", "5"))
    sync_interval_seconds: int = int(os.getenv("SYNC_INTERVAL_SECONDS", "300"))
    # Escalate to the stronger model when more than this share of values fail checks.
    escalation_failure_ratio: float = float(os.getenv("ESCALATION_FAILURE_RATIO", "0.0"))


settings = Settings()
DATA_DIR.mkdir(parents=True, exist_ok=True)
