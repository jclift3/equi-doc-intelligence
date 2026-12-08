import os
import sys
import tempfile
from pathlib import Path

import pytest

_tmp = tempfile.mkdtemp(prefix="docintel-test-")
os.environ["DOCINTEL_DATA_DIR"] = _tmp
os.environ["DOCINTEL_SIGNALS"] = "0"  # the taxonomy layer is switched on by the tests that cover it
os.environ["DATABASE_URL"] = f"sqlite:///{_tmp}/test.db"
os.environ["DOCINTEL_MODEL_EMBED"] = "none"  # tests never load a model; a fake embedder is injected where needed
ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

CORPUS = ROOT / "evals" / "corpus"


@pytest.fixture(scope="session", autouse=True)
def corpus():
    if not (CORPUS / "ground_truth.json").exists():
        import subprocess

        subprocess.run([sys.executable, "-m", "evals.generate_corpus"], cwd=ROOT, check=True)
    return CORPUS


@pytest.fixture()
def db():
    from docintel.db import Base, engine, init_db

    Base.metadata.drop_all(engine)
    init_db()
    yield
