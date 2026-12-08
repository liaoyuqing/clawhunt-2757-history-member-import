"""Upload storage isolation: uuid names, basename cleaning, atomic replace."""
from __future__ import annotations

from pathlib import Path

from fastapi.testclient import TestClient

from memberspace.api.admin_import import MAX_FILENAME_LENGTH, sanitize_filename
from memberspace.config import Settings
from memberspace.main import create_app
from memberspace.models import ImportUpload

TOKEN = "test-admin-token"


def _settings(tmp_path: Path) -> Settings:
    return Settings(
        database_url="sqlite+pysqlite:///" + (tmp_path / "app.db").as_posix(),
        storage_dir=tmp_path / "storage",
        admin_token=TOKEN,
    )


def _uploads_dir(settings: Settings) -> Path:
    return settings.storage_dir / "uploads"


def test_client_filename_cannot_escape_the_upload_directory(tmp_path: Path, workbook_path: Path) -> None:
    settings = _settings(tmp_path)
    app = create_app(settings)
    try:
        with TestClient(app) as client:
            response = client.post(
                "/admin/import/uploads",
                files={
                    "file": (
                        "../../evil.xlsx",
                        workbook_path.read_bytes(),
                        "application/octet-stream",
                    )
                },
                headers={"X-Admin-Token": TOKEN},
            )
        assert response.status_code == 201
        body = response.json()
        assert body["filename"] == "evil.xlsx"
        assert ".." not in body["filename"]

        session = app.state.session_factory()
        try:
            upload = session.get(ImportUpload, body["upload_id"])
            stored = Path(upload.storage_path)
        finally:
            session.close()
    finally:
        app.state.job_runner.shutdown(wait=False)

    assert stored.parent == _uploads_dir(settings)
    assert stored.name == f"{body['upload_id']}.xlsx"
    assert [path.name for path in _uploads_dir(settings).iterdir()] == [stored.name]


def test_parse_failure_leaves_no_partial_or_target_files(tmp_path: Path) -> None:
    settings = _settings(tmp_path)
    app = create_app(settings)
    try:
        with TestClient(app) as client:
            response = client.post(
                "/admin/import/uploads",
                files={"file": ("../../evil.xlsx", b"not-an-excel-file", "application/octet-stream")},
                headers={"X-Admin-Token": TOKEN},
            )
        assert response.status_code == 400
        assert "无法解析" in response.json()["detail"]
        assert ".." not in response.text
    finally:
        app.state.job_runner.shutdown(wait=False)

    assert not [path for path in _uploads_dir(settings).rglob("*") if path.is_file()]
    assert not [path for path in settings.storage_dir.rglob("*.part")]


def test_filename_is_stripped_of_directories_and_control_characters() -> None:
    raw = "bad\x07name" + "x" * 200 + ".xlsx"
    cleaned = sanitize_filename(raw)
    assert len(cleaned) <= MAX_FILENAME_LENGTH
    assert cleaned.startswith("badname")
    assert all(character.isprintable() for character in cleaned)
    assert sanitize_filename("..\\..\\etc\\passwd") == "passwd"
    assert sanitize_filename(None) == "upload.xlsx"
