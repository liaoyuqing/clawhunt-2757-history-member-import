"""Background execution for import jobs (single process, bounded pool)."""
from __future__ import annotations

import logging
from concurrent.futures import ThreadPoolExecutor

from sqlalchemy.orm import Session, sessionmaker

from ..config import Settings
from ..models import ImportJob, utcnow
from .importer import run_import

logger = logging.getLogger(__name__)


class ImportJobRunner:
    """Runs jobs off the request thread and keeps ``status`` truthful."""

    def __init__(
        self,
        session_factory: sessionmaker[Session],
        settings: Settings,
        max_workers: int = 2,
        per_row_delay_seconds: float = 0.0,
    ) -> None:
        self._session_factory = session_factory
        self._settings = settings
        self._per_row_delay_seconds = per_row_delay_seconds
        self._executor = ThreadPoolExecutor(max_workers=max_workers, thread_name_prefix="import-job")

    def submit(self, job_id: str) -> None:
        self._executor.submit(self._run, job_id)

    def _run(self, job_id: str) -> None:
        try:
            run_import(
                self._session_factory,
                job_id,
                self._settings,
                per_row_delay_seconds=self._per_row_delay_seconds,
            )
        except Exception:  # pragma: no cover - run_import already marks the job
            logger.exception("import job %s crashed", job_id)
            self._mark_failed(job_id)

    def _mark_failed(self, job_id: str) -> None:
        session = self._session_factory()
        try:
            job = session.get(ImportJob, job_id)
            if job is not None and job.status not in {"succeeded", "failed"}:
                job.status = "failed"
                job.failure_reason = "导入任务异常终止（详见服务日志）"
                job.finished_at = utcnow()
                session.commit()
        finally:
            session.close()

    def shutdown(self, wait: bool = True) -> None:
        self._executor.shutdown(wait=wait, cancel_futures=False)
