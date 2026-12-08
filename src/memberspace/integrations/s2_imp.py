"""S2-IMP seam: where an import job's progress comes from.

The fixture runs the import in-process and reports progress from its own job
table. In the integrated deployment S2-IMP owns the batch job and exposes
``GET /internal/import/jobs/{id}``; replacing ``LocalJobStatusSource`` with
``S2ImpHttpStatusSource`` keeps the admin API and the polling contract intact.
"""
from __future__ import annotations

from typing import Protocol

from sqlalchemy.orm import Session, sessionmaker

from ..models import ImportJob


class JobStatusSource(Protocol):
    def fetch(self, job_id: str) -> dict:
        ...


def _iso(value) -> str | None:
    return value.isoformat() if value is not None else None


def serialize_job(job: ImportJob) -> dict:
    total = job.total_rows or 0
    processed = job.processed_rows or 0
    return {
        "job_id": job.id,
        "status": job.status,
        "progress": {
            "processed_rows": processed,
            "total_rows": total,
            "percent": round(processed * 100 / total, 2) if total else 0.0,
        },
        "counts": {
            "companies_imported": job.companies_imported,
            "contacts_imported": job.contacts_imported,
            "contacts_missing_phone": job.contacts_missing_phone,
            "contacts_skipped": job.contacts_skipped,
            "error_rows": job.error_count,
        },
        "failure_reason": job.failure_reason,
        "started_at": _iso(job.started_at),
        "finished_at": _iso(job.finished_at),
    }


class LocalJobStatusSource:
    """Reads the job row the in-process runner keeps up to date."""

    def __init__(self, session_factory: sessionmaker[Session]) -> None:
        self._session_factory = session_factory

    def fetch(self, job_id: str) -> dict:
        session = self._session_factory()
        try:
            job = session.get(ImportJob, job_id)
            if job is None:
                raise KeyError(job_id)
            return serialize_job(job)
        finally:
            session.close()


class S2ImpHttpStatusSource:  # pragma: no cover - integration sketch, not used by tests
    """Production adapter: GET {base}/internal/import/jobs/{job_id}."""

    def __init__(self, base_url: str, token: str, timeout: float = 10.0) -> None:
        self._base_url = base_url.rstrip("/")
        self._token = token
        self._timeout = timeout

    def fetch(self, job_id: str) -> dict:
        raise NotImplementedError("call S2-IMP job status endpoint and map its payload to serialize_job shape")
