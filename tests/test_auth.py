"""Fail-closed admin authentication (safety requirement)."""
from __future__ import annotations

from pathlib import Path

from fastapi.testclient import TestClient

from memberspace.config import Settings
from memberspace.main import create_app

TOKEN = "test-admin-token"


def _settings(tmp_path: Path, token: str | None) -> Settings:
    return Settings(
        database_url="sqlite+pysqlite:///" + (tmp_path / "app.db").as_posix(),
        storage_dir=tmp_path / "storage",
        admin_token=token,
    )


def test_unconfigured_admin_token_fails_closed_with_503(tmp_path) -> None:
    app = create_app(_settings(tmp_path, None))
    try:
        with TestClient(app) as client:
            health = client.get("/healthz")
            assert health.status_code == 200
            assert health.json()["admin_auth"] == "unconfigured"

            upload = client.post(
                "/admin/import/uploads",
                files={"file": ("any.xlsx", b"not an xlsx", "application/octet-stream")},
            )
            assert upload.status_code == 503
            detail = upload.json()["detail"]
            assert detail["code"] == "import_admin_token_missing"
            assert "IMPORT_ADMIN_TOKEN" in detail["message"]

            # An unparsable body proves the gate answers before body parsing.
            preview = client.post(
                "/admin/import/previews",
                content=b"{this is not json",
                headers={"Content-Type": "application/json"},
            )
            assert preview.status_code == 503
            assert preview.json()["detail"]["code"] == "import_admin_token_missing"
            assert client.get("/admin/import/jobs/anything").status_code == 503
    finally:
        app.state.job_runner.shutdown(wait=False)


def test_configured_admin_token_behaves_as_before(tmp_path) -> None:
    app = create_app(_settings(tmp_path, TOKEN))
    try:
        with TestClient(app) as client:
            health = client.get("/healthz")
            assert health.status_code == 200
            assert health.json()["admin_auth"] == "configured"
            assert client.get("/admin/import/jobs/x").status_code == 401
            ok = client.get("/admin/import/jobs/x", headers={"X-Admin-Token": TOKEN})
            assert ok.status_code == 404
            wrong = client.get("/admin/import/jobs/x", headers={"X-Admin-Token": "nope"})
            assert wrong.status_code == 401
    finally:
        app.state.job_runner.shutdown(wait=False)
