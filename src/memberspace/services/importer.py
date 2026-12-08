"""Execute one import job: validate, persist, record issues, update progress."""
from __future__ import annotations

import json
import time
from pathlib import Path

from sqlalchemy import delete, select
from sqlalchemy.orm import Session, sessionmaker

from ..config import Settings
from ..integrations.s2_crm import LocalCrmGateway
from ..models import Company, Contact, ImportJob, ImportJobError, ImportUpload, utcnow
from .layout import read_import_workbook
from .planning import ImportPlan, build_plan


def _reset_job_rows(session: Session, job_id: str) -> None:
    """Make a job re-runnable without leaving half-written rows behind."""
    session.execute(delete(Contact).where(Contact.import_job_id == job_id))
    session.execute(delete(Company).where(Company.import_job_id == job_id))
    session.execute(delete(ImportJobError).where(ImportJobError.job_id == job_id))
    session.commit()


def _pause(batch_size: int, per_row_delay_seconds: float) -> None:
    """Simulate upstream cleansing latency.

    The delay is injected from Python when the app is built for a test; no HTTP
    request can influence it, so a client can never stretch a server-side job.
    """
    if per_row_delay_seconds > 0:
        time.sleep(batch_size * per_row_delay_seconds)


def run_import(
    session_factory: sessionmaker[Session],
    job_id: str,
    settings: Settings,
    per_row_delay_seconds: float = 0.0,
) -> None:
    session = session_factory()
    try:
        job = session.get(ImportJob, job_id)
        if job is None or job.status != "pending":
            return
        job.status = "running"
        job.started_at = utcnow()
        session.commit()

        upload = session.get(ImportUpload, job.upload_id)
        if upload is None:
            raise RuntimeError(f"上传记录 {job.upload_id} 不存在")
        mapping = json.loads(job.mapping_json or "{}")

        sheets, _layout, _source_sheets = read_import_workbook(Path(upload.storage_path))
        plan = build_plan(sheets, mapping)
        job.company_rows = plan.company_rows
        job.contact_rows = plan.contact_rows
        job.total_rows = plan.company_rows + plan.contact_rows
        job.contacts_missing_phone = plan.contacts_missing_phone
        # Rows rejected by validation are already processed: the progress bar
        # must reach 100% for a finished job even though those rows never land
        # in the CRM tables.
        job.processed_rows = (plan.company_rows - len(plan.companies)) + (
            plan.contact_rows - len(plan.contacts)
        )
        session.commit()

        _reset_job_rows(session, job_id)
        gateway = LocalCrmGateway(session)

        for offset in range(0, len(plan.companies), settings.import_batch_size):
            batch = plan.companies[offset : offset + settings.import_batch_size]
            for record in batch:
                gateway.upsert_company(job, record)
            session.commit()
            job.processed_rows += len(batch)
            job.companies_imported += len(batch)
            session.commit()
            _pause(len(batch), per_row_delay_seconds)

        company_ids = dict(
            session.execute(
                select(Company.credit_code, Company.id).where(Company.import_job_id == job_id)
            ).all()
        )
        for offset in range(0, len(plan.contacts), settings.import_batch_size):
            batch = plan.contacts[offset : offset + settings.import_batch_size]
            for record in batch:
                gateway.upsert_contact(job, record, company_ids[record.credit_code])
            session.commit()
            job.processed_rows += len(batch)
            job.contacts_imported += len(batch)
            session.commit()
            _pause(len(batch), per_row_delay_seconds)

        _record_issues(session, job, plan)
        job.status = "succeeded"
        job.finished_at = utcnow()
        session.commit()
    except Exception as exc:  # the job row must never stay stuck in running
        session.rollback()
        try:
            job = session.get(ImportJob, job_id)
            if job is not None:
                job.status = "failed"
                job.failure_reason = f"{type(exc).__name__}: {exc}"
                job.finished_at = utcnow()
                session.commit()
        except Exception:  # pragma: no cover - database already unusable
            session.rollback()
        raise
    finally:
        session.close()


def _record_issues(session: Session, job: ImportJob, plan: ImportPlan) -> None:
    for issue in plan.issues:
        session.add(
            ImportJobError(
                job_id=job.id,
                sheet=issue.sheet,
                row_number=issue.row,
                reason_code=issue.code,
                reason=issue.reason,
                company_name=issue.company_name,
                credit_code=issue.credit_code,
            )
        )
    job.error_count = len(plan.issues)
    job.contacts_skipped = sum(1 for issue in plan.issues if issue.sheet != "企业档案")
    session.commit()
