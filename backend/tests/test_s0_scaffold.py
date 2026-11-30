from __future__ import annotations

import pytest

from greenhome import config
from greenhome.db import _copy_value, _sqlalchemy_url


def test_config_hash_is_deterministic():
    assert config.config_hash() == config.config_hash()
    assert len(config.config_hash()) == 64


def test_sqlalchemy_url_uses_psycopg_driver():
    assert _sqlalchemy_url("postgresql://u:p@h/db").startswith("postgresql+psycopg://")
    assert _sqlalchemy_url("postgres://u:p@h/db").startswith("postgresql+psycopg://")
    with pytest.raises(ValueError):
        _sqlalchemy_url("mysql://u:p@h/db")


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        (None, r"\N"),
        (float("nan"), r"\N"),
        (True, "t"),
        (False, "f"),
        (1.5, "1.5"),
        ("a\tb\nc\\d", "a\\tb\\nc\\\\d"),
        ({"k": 1}, '{"k": 1}'),
    ],
)
def test_copy_value_escaping(value, expected):
    assert _copy_value(value) == expected


def test_paths_are_inside_backend():
    for p in (config.RAW_DIR, config.INTERIM_DIR, config.PROCESSED_DIR, config.CONFIG_DIR):
        assert config.BACKEND_DIR in p.parents


@pytest.mark.db
def test_neon_connection_and_ops_tables():
    from greenhome.db import check_connection, table_exists

    info = check_connection()
    assert info["server_version"]
    assert table_exists("ops", "pipeline_runs")
    assert table_exists("ops", "dataset_registry")
