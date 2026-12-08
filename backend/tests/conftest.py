"""Test configuration: isolated SQLite file, offline mode (committed snapshot), no demo seed."""
import os
import tempfile

_tmp = tempfile.mkdtemp(prefix="quizfactory-tests-")
os.environ["DATABASE_URL"] = f"sqlite:///{_tmp}/test.db"
os.environ["DATA_MODE"] = "offline"
os.environ["SEED_DEMO"] = "false"
os.environ["LLM_PROVIDER"] = "none"

import pytest  # noqa: E402

from app import adaptation  # noqa: E402
from app.db import SessionLocal, init_db  # noqa: E402

init_db()


@pytest.fixture()
def db():
    s = SessionLocal()
    adaptation.ensure_params(s)
    try:
        yield s
    finally:
        s.close()
