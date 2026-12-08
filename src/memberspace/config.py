"""Runtime settings for the member-import E2E fixture.

Every value is environment driven so the same code runs against the SQLite
fixture database and against PostgreSQL 16 in an integrated deployment; no
secret is stored in the repository.
"""
from __future__ import annotations

import os
from dataclasses import dataclass, replace
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[2]

# Demo tenant identifiers. Real deployments inject them from the identity
# service; they are plain UUID strings so the tables stay PostgreSQL-compatible.
DEFAULT_ORG_ID = "7f3a5c21-6c1e-4a3b-9d2f-1a2b3c4d5e60"
DEFAULT_SITE_ID = "7f3a5c21-6c1e-4a3b-9d2f-1a2b3c4d5e61"


def _env_flag(name: str) -> bool:
    return os.environ.get(name, "").strip().lower() in {"1", "true", "yes", "on"}


@dataclass(frozen=True)
class Settings:
    database_url: str = "sqlite+pysqlite:///" + (PROJECT_ROOT / "var" / "app.db").as_posix()
    storage_dir: Path = PROJECT_ROOT / "var" / "storage"
    admin_token: str | None = None
    allow_test_hooks: bool = False
    max_upload_bytes: int = 5 * 1024 * 1024
    org_id: str = DEFAULT_ORG_ID
    site_id: str = DEFAULT_SITE_ID
    poll_max_attempts: int = 60
    poll_interval_seconds: float = 2.0
    import_batch_size: int = 10
    max_slowdown_ms_per_row: int = 500

    @classmethod
    def from_env(cls) -> "Settings":
        base = cls()
        token = os.environ.get("IMPORT_ADMIN_TOKEN", "").strip() or None
        return replace(
            base,
            database_url=os.environ.get("DATABASE_URL", base.database_url),
            storage_dir=Path(os.environ.get("IMPORT_STORAGE_DIR", str(base.storage_dir))),
            admin_token=token,
            allow_test_hooks=_env_flag("IMPORT_ALLOW_TEST_HOOKS"),
            max_upload_bytes=int(os.environ.get("IMPORT_MAX_UPLOAD_BYTES", base.max_upload_bytes)),
            org_id=os.environ.get("IMPORT_ORG_ID", base.org_id),
            site_id=os.environ.get("IMPORT_SITE_ID", base.site_id),
            poll_max_attempts=int(os.environ.get("IMPORT_POLL_MAX_ATTEMPTS", base.poll_max_attempts)),
            poll_interval_seconds=float(
                os.environ.get("IMPORT_POLL_INTERVAL_SECONDS", base.poll_interval_seconds)
            ),
            import_batch_size=int(os.environ.get("IMPORT_BATCH_SIZE", base.import_batch_size)),
        )

    def ensure_dirs(self) -> None:
        (self.storage_dir / "uploads").mkdir(parents=True, exist_ok=True)
        if self.database_url.startswith("sqlite+pysqlite:///"):
            path = self.database_url.split("///", 1)[-1]
            if path and path != ":memory:":
                Path(path).parent.mkdir(parents=True, exist_ok=True)
