"""Upload ceiling (safety): the 5MB limit is enforced server-side.

The route rejects payloads strictly greater than ``max_upload_bytes`` before
writing anything to disk, and the error body must never echo server paths.
"""
from __future__ import annotations

from pathlib import Path

from fastapi.testclient import TestClient

from memberspace.config import Settings
from memberspace.main import create_app

TOKEN = "test-admin-token"
LIMIT = 5 * 1024 * 1024


def _settings(tmp_path: Path) -> Settings:
    return Settings(
        database_url="sqlite+pysqlite:///" + (tmp_path / "app.db").as_posix(),
        storage_dir=tmp_path / "storage",
        admin_token=TOKEN,
    )


def test_over_five_megabytes_is_rejected_without_path_leak(tmp_path: Path) -> None:
    settings = _settings(tmp_path)
    assert settings.max_upload_bytes == LIMIT

    payload = b"PK" + bytes([3, 4]) + bytes([0]) * LIMIT  # LIMIT + 4 bytes
    app = create_app(settings)
    try:
        with TestClient(app) as client:
            response = client.post(
                "/admin/import/uploads",
                files={"file": ("too-big.xlsx", payload, "application/octet-stream")},
                headers={"X-Admin-Token": TOKEN},
            )
        assert response.status_code == 413
        detail = response.json()["detail"]
        assert "超出上限" in detail
        assert str(LIMIT + 4) in detail and str(LIMIT) in detail
        body = response.text
        assert str(tmp_path) not in body
        assert "uploads" not in body
        assert not list(settings.storage_dir.glob("uploads/*.xlsx"))
    finally:
        app.state.job_runner.shutdown(wait=False)


def test_exactly_five_megabytes_passes_the_size_gate(tmp_path: Path) -> None:
    settings = _settings(tmp_path)
    payload = b"PK" + bytes([3, 4]) + bytes([0]) * (LIMIT - 4)  # exactly LIMIT bytes
    assert len(payload) == LIMIT

    app = create_app(settings)
    try:
        with TestClient(app) as client:
            response = client.post(
                "/admin/import/uploads",
                files={"file": ("limit.xlsx", payload, "application/octet-stream")},
                headers={"X-Admin-Token": TOKEN},
            )
        assert response.status_code == 400
        assert "超出上限" not in response.text
        assert "无法解析" in response.json()["detail"]
        assert str(tmp_path) not in response.text
    finally:
        app.state.job_runner.shutdown(wait=False)
