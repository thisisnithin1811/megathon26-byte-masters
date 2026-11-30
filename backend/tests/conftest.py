from __future__ import annotations

import os
import sys
from pathlib import Path

import pytest

BACKEND_DIR = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(BACKEND_DIR))  # the API package (app/) when run without an installed project
try:  # the offline pipeline package (src/greenhome) is only importable with the full uv environment
    sys.path.insert(0, str(BACKEND_DIR / "src"))
    from greenhome.config import INTERIM_DIR, PROCESSED_DIR
except ImportError:
    INTERIM_DIR, PROCESSED_DIR = BACKEND_DIR / "data" / "interim", BACKEND_DIR / "data" / "processed"
# Tests are hermetic: never write to the real Neon database or call the real Gemini API, even when
# backend/.env is filled in. Set before `app` is imported, because app/__init__.py loads .env without override.
os.environ["DATABASE_URL"] = ""
os.environ["GEMINI_API_KEY"] = ""
os.environ["INTERNAL_API_KEY"] = ""  # tests that check the key set their own
os.environ["LLM_DISABLED"] = "1"


def pytest_ignore_collect(collection_path, config):
    # stage tests need the full uv environment (yaml, polars, sqlalchemy); skip them in the slim API venv
    if collection_path.name.startswith("test_s0") or collection_path.name.startswith("test_s"):
        if collection_path.name not in ("test_scenarios.py", "test_score.py"):
            try:
                import greenhome.config  # noqa: F401
                import polars  # noqa: F401
                import sqlalchemy  # noqa: F401
            except ImportError:
                return True
    return None


def _db_configured() -> bool:
    env_file = BACKEND_DIR / ".env"
    return bool(os.environ.get("DATABASE_URL")) or env_file.exists()


def pytest_collection_modifyitems(config, items):
    skip_db = pytest.mark.skip(reason="no DATABASE_URL / .env")
    skip_data = pytest.mark.skip(reason="data/interim or data/processed not built yet")
    have_data = INTERIM_DIR.exists() and any(INTERIM_DIR.iterdir()) if INTERIM_DIR.exists() else False
    for item in items:
        if "db" in item.keywords and not _db_configured():
            item.add_marker(skip_db)
        if "data" in item.keywords and not (have_data or PROCESSED_DIR.exists()):
            item.add_marker(skip_data)
