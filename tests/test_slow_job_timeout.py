"""Polling contract: 60 attempts, 2 s apart, and an explicit timeout (AC4)."""
from __future__ import annotations

import time

import pytest

from memberspace.config import Settings
from memberspace.schemas import JobCreateRequest
from memberspace.polling import (
    DEFAULT_INTERVAL_SECONDS,
    DEFAULT_MAX_ATTEMPTS,
    ImportTimeoutError,
    default_interval_seconds,
    default_max_attempts,
    poll_import_job,
)


def test_production_defaults_are_sixty_attempts_and_two_seconds() -> None:
    assert (DEFAULT_MAX_ATTEMPTS, DEFAULT_INTERVAL_SECONDS) == (60, 2.0)
    assert default_max_attempts() == 60
    assert default_interval_seconds() == 2.0
    settings = Settings()
    assert settings.poll_max_attempts == 60
    assert settings.poll_interval_seconds == 2.0


def test_healthz_exposes_the_poll_contract(client) -> None:
    body = client.get("/healthz").json()
    assert body["status"] == "ok"
    assert body["poll"] == {"max_attempts": 60, "interval_seconds": 0.005}


def test_poll_returns_immediately_on_a_terminal_status() -> None:
    calls: list[str] = []
    sleeps: list[float] = []

    def fetch(job_id: str) -> dict:
        calls.append(job_id)
        return {"status": "succeeded"}

    result = poll_import_job(fetch, "job-1", max_attempts=60, interval_seconds=2.0, sleep=sleeps.append)
    assert result == {"status": "succeeded"}
    assert calls == ["job-1"]
    assert sleeps == []


def test_poll_gives_up_after_exactly_sixty_attempts() -> None:
    calls: list[int] = []
    sleeps: list[float] = []
    snapshot = {
        "status": "running",
        "progress": {"processed_rows": 120, "total_rows": 360, "percent": 33.33},
    }

    def fetch(job_id: str) -> dict:
        calls.append(len(calls) + 1)
        return snapshot

    started = time.perf_counter()
    with pytest.raises(ImportTimeoutError) as excinfo:
        poll_import_job(fetch, "job-slow", max_attempts=60, interval_seconds=0.001, sleep=sleeps.append)
    elapsed = time.perf_counter() - started

    assert len(calls) == 60
    assert len(sleeps) == 59
    assert elapsed < 5.0
    message = str(excinfo.value)
    assert "已轮询 60 次" in message
    assert "job-slow" in message
    assert "最后状态=running" in message
    assert "120/360" in message
    assert "IMPORT_POLL_MAX_ATTEMPTS" in message


def test_poll_never_sleeps_after_the_last_attempt() -> None:
    sleeps: list[float] = []
    with pytest.raises(ImportTimeoutError):
        poll_import_job(
            lambda job_id: {"status": "running"},
            "job-2",
            max_attempts=3,
            interval_seconds=0.01,
            sleep=sleeps.append,
        )
    assert sleeps == [0.01, 0.01]


def test_slow_real_job_times_out_but_finishes_afterwards(slow_api, workbook_path) -> None:
    upload = slow_api.upload(workbook_path)
    job = slow_api.start_job(upload["upload_id"])
    with pytest.raises(ImportTimeoutError) as excinfo:
        poll_import_job(
            slow_api.job_status,
            job["job_id"],
            max_attempts=60,
            interval_seconds=0.002,
            sleep=time.sleep,
        )
    assert "已轮询 60 次" in str(excinfo.value)
    status = slow_api.job_status(job["job_id"])
    assert status["status"] in {"running", "succeeded"}

    deadline = time.time() + 60
    while status["status"] not in {"succeeded", "failed"} and time.time() < deadline:
        time.sleep(0.05)
        status = slow_api.job_status(job["job_id"])
    assert status["status"] == "succeeded"
    assert status["progress"]["processed_rows"] == 360


def test_stuck_status_source_is_reported_not_hidden(settings, api, workbook_path) -> None:
    upload = api.upload(workbook_path)
    job = api.start_job(upload["upload_id"])

    def always_running(job_id: str) -> dict:
        return {
            "job_id": job_id,
            "status": "running",
            "progress": {"processed_rows": 0, "total_rows": 360, "percent": 0.0},
        }

    with pytest.raises(ImportTimeoutError) as excinfo:
        poll_import_job(
            always_running,
            job["job_id"],
            max_attempts=60,
            interval_seconds=0.001,
            sleep=time.sleep,
        )
    assert "最后状态=running" in str(excinfo.value)


def test_job_endpoint_rejects_client_side_timing_options(client, api, admin_headers, workbook_path) -> None:
    """The public API has no knob that can stretch a server-side import."""
    upload = api.upload(workbook_path)
    bodies = (
        {"upload_id": upload["upload_id"], "options": {"slowdown_ms_per_row": 5}},
        {"upload_id": upload["upload_id"], "slowdown_ms_per_row": 5},
        {"upload_id": upload["upload_id"], "per_row_delay_seconds": 5},
    )
    for body in bodies:
        response = client.post("/admin/import/jobs", json=body, headers=admin_headers)
        assert response.status_code == 422
    assert "options" not in JobCreateRequest.model_fields
    assert "slowdown_ms_per_row" not in JobCreateRequest.model_fields


def test_invalid_budget_is_rejected() -> None:
    with pytest.raises(ValueError):
        poll_import_job(lambda job_id: {}, "job", max_attempts=0)
