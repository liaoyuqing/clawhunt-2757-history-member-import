"""The migration must build exactly the schema the models declare."""
from __future__ import annotations

from pathlib import Path

from alembic import command
from alembic.config import Config
from sqlalchemy import create_engine, inspect

from memberspace.models import Base

ROOT = Path(__file__).resolve().parents[1]


def _config(db_path: Path) -> Config:
    config = Config(str(ROOT / "alembic.ini"))
    config.set_main_option("script_location", str(ROOT / "migrations"))
    config.set_main_option("sqlalchemy.url", "sqlite+pysqlite:///" + db_path.as_posix())
    return config


def test_upgrade_builds_the_model_schema(tmp_path: Path) -> None:
    db_path = tmp_path / "migrated.db"
    config = _config(db_path)
    command.upgrade(config, "head")

    engine = create_engine("sqlite+pysqlite:///" + db_path.as_posix())
    try:
        tables = set(inspect(engine).get_table_names()) - {"alembic_version"}
        assert tables == set(Base.metadata.tables)
        columns = {column["name"] for column in inspect(engine).get_columns("companies")}
        assert {"org_id", "site_id", "credit_code", "deleted_at"} <= columns
        contact_fks = inspect(engine).get_foreign_keys("contacts")
        assert any(fk["referred_table"] == "companies" for fk in contact_fks)
    finally:
        engine.dispose()


def test_downgrade_removes_every_table(tmp_path: Path) -> None:
    db_path = tmp_path / "downgraded.db"
    config = _config(db_path)
    command.upgrade(config, "head")
    command.downgrade(config, "base")

    engine = create_engine("sqlite+pysqlite:///" + db_path.as_posix())
    try:
        tables = set(inspect(engine).get_table_names()) - {"alembic_version"}
        assert tables == set()
    finally:
        engine.dispose()
