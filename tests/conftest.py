"""Shared fixtures: isolated database/storage per test module plus the fixture workbook."""
from __future__ import annotations

import json
import time
from dataclasses import replace
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from memberspace.client import AdminImportClient
from memberspace.config import Settings
from memberspace.main import create_app
from memberspace.polling import poll_import_job

ADMIN_TOKEN = "test-admin-token"


@pytest.fixture(scope="session", autouse=True)
def ensure_sample_workbook() -> None:
    """A fresh clone must be able to run pytest before building samples."""
    from scripts.build_fixture import ensure_samples

    ensure_samples()


@pytest.fixture(scope="session")
def fixture_dir(tmp_path_factory: pytest.TempPathFactory) -> Path:
    """Generate the 100-company / 260-contact workbook once per session."""
    from scripts.build_fixture import build_manifest, write_workbook

    directory = tmp_path_factory.mktemp("fixture")
    manifest, records, contacts = build_manifest()
    write_workbook(directory / "history_members.xlsx", records, contacts)
    (directory / "manifest.json").write_text(
        json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    return directory


@pytest.fixture(scope="session")
def workbook_path(fixture_dir: Path) -> Path:
    return fixture_dir / "history_members.xlsx"


@pytest.fixture(scope="session")
def manifest(fixture_dir: Path) -> dict:
    return json.loads((fixture_dir / "manifest.json").read_text(encoding="utf-8"))


@pytest.fixture()
def settings(tmp_path: Path) -> Settings:
    return Settings(
        database_url="sqlite+pysqlite:///" + (tmp_path / "app.db").as_posix(),
        storage_dir=tmp_path / "storage",
        admin_token=ADMIN_TOKEN,
        poll_interval_seconds=0.005,
        import_batch_size=25,
    )


@pytest.fixture()
def app(settings: Settings):
    application = create_app(settings)
    try:
        yield application
    finally:
        application.state.job_runner.shutdown(wait=False)


@pytest.fixture()
def client(app):
    with TestClient(app) as test_client:
        yield test_client


@pytest.fixture()
def api(client: TestClient) -> AdminImportClient:
    return AdminImportClient(http=client, token=ADMIN_TOKEN)


@pytest.fixture()
def admin_headers() -> dict[str, str]:
    return {"X-Admin-Token": ADMIN_TOKEN}


@pytest.fixture()
def slow_client(settings: Settings):
    """App whose importer sleeps 3 ms per row, injected from Python only."""
    application = create_app(
        replace(settings, import_batch_size=40),
        per_row_delay_seconds=0.003,
    )
    try:
        with TestClient(application) as test_client:
            yield test_client
    finally:
        application.state.job_runner.shutdown(wait=False)


@pytest.fixture()
def slow_api(slow_client: TestClient) -> AdminImportClient:
    return AdminImportClient(http=slow_client, token=ADMIN_TOKEN)


@pytest.fixture()
def fast_settings(settings: Settings) -> Settings:
    """Settings for jobs that should finish well inside the polling budget."""
    return replace(settings, import_batch_size=200)


@pytest.fixture(scope="session")
def import_run(tmp_path_factory: pytest.TempPathFactory, workbook_path: Path) -> dict:
    """Run one full import once and share the resulting evidence across tests."""
    directory = tmp_path_factory.mktemp("import-run")
    settings = Settings(
        database_url="sqlite+pysqlite:///" + (directory / "app.db").as_posix(),
        storage_dir=directory / "storage",
        admin_token=ADMIN_TOKEN,
        poll_interval_seconds=0.005,
        import_batch_size=25,
    )
    application = create_app(settings)
    with TestClient(application) as client:
        api = AdminImportClient(http=client, token=ADMIN_TOKEN)
        upload = api.upload(workbook_path, filename="history_members.xlsx")
        preview = api.preview(upload["upload_id"], sample_rows=2)
        job = api.start_job(upload["upload_id"])
        final = poll_import_job(
            api.job_status,
            job["job_id"],
            max_attempts=settings.poll_max_attempts,
            interval_seconds=settings.poll_interval_seconds,
            sleep=time.sleep,
        )
        report = api.report(job["job_id"])
        csv_body = api.report(job["job_id"], fmt="csv")
    return {
        "settings": settings,
        "app": application,
        "client": client,
        "job_id": job["job_id"],
        "upload": upload,
        "preview": preview,
        "job": final,
        "report": report,
        "csv": csv_body,
        "session_factory": application.state.session_factory,
        "workbook_path": workbook_path,
    }
