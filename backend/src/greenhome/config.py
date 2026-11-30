"""Paths, settings (.env) and YAML config loading for every stage."""

from __future__ import annotations

import hashlib
import os
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path
from typing import Any

import yaml
from dotenv import load_dotenv

BACKEND_DIR = Path(__file__).resolve().parents[2]
CONFIG_DIR = BACKEND_DIR / "configs"
DATA_DIR = BACKEND_DIR / "data"
RAW_DIR = DATA_DIR / "raw"
INTERIM_DIR = DATA_DIR / "interim"
PROCESSED_DIR = DATA_DIR / "processed"
CACHE_DIR = DATA_DIR / "cache"
REPORTS_DIR = BACKEND_DIR / "reports"
DOCS_DIR = BACKEND_DIR / "docs"
ARTIFACTS_DIR = BACKEND_DIR / "artifacts"

SEED = 42
ENGINE_VERSION = "0.1.0"


@dataclass(frozen=True)
class Settings:
    database_url: str
    database_url_unpooled: str
    neon_branch: str
    hash_salt: str
    gemini_api_key: str | None
    clerk_issuer: str | None
    clerk_jwks_url: str | None


def _env(name: str, required: bool = True) -> str | None:
    value = os.environ.get(name, "").strip()
    if required and not value:
        raise RuntimeError(f"{name} is not set; copy .env.example to .env and fill it in")
    return value or None


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    load_dotenv(BACKEND_DIR / ".env", override=False)
    return Settings(
        database_url=_env("DATABASE_URL"),  # type: ignore[arg-type]
        database_url_unpooled=_env("DATABASE_URL_UNPOOLED"),  # type: ignore[arg-type]
        neon_branch=_env("NEON_BRANCH", required=False) or "unknown",
        hash_salt=_env("HASH_SALT"),  # type: ignore[arg-type]
        gemini_api_key=_env("GEMINI_API_KEY", required=False),
        clerk_issuer=_env("CLERK_ISSUER", required=False),
        clerk_jwks_url=_env("CLERK_JWKS_URL", required=False),
    )


@lru_cache(maxsize=None)
def load_yaml(relative_path: str) -> dict[str, Any]:
    """Load a YAML file from configs/ (e.g. 'scope.yaml', 'column_maps/epc.yaml')."""
    path = CONFIG_DIR / relative_path
    if not path.exists():
        raise FileNotFoundError(f"config file not found: {path}")
    with path.open(encoding="utf-8") as f:
        data = yaml.safe_load(f)
    return data or {}


def clear_config_cache() -> None:
    load_yaml.cache_clear()


def config_hash() -> str:
    """sha256 over every file in configs/ (path + bytes), so runs record the exact config used."""
    digest = hashlib.sha256()
    if CONFIG_DIR.exists():
        for path in sorted(p for p in CONFIG_DIR.rglob("*") if p.is_file()):
            digest.update(path.relative_to(CONFIG_DIR).as_posix().encode())
            digest.update(path.read_bytes())
    return digest.hexdigest()


def ensure_dirs() -> None:
    for d in (RAW_DIR, INTERIM_DIR, PROCESSED_DIR, CACHE_DIR, REPORTS_DIR, DOCS_DIR, ARTIFACTS_DIR):
        d.mkdir(parents=True, exist_ok=True)
    for sub in ("eval", "data_quality", "model_cards"):
        (REPORTS_DIR / sub).mkdir(parents=True, exist_ok=True)
