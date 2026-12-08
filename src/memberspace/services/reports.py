"""Reconciliation report (JSON + CSV) built from one finished import job."""
from __future__ import annotations

import csv
import io
import json

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from ..models import Company, ImportJob, ImportJobError, ImportUpload
from .completeness import compute_completeness

CSV_COLUMNS = (
    "record_type",
    "sheet",
    "row_number",
    "field_key",
    "field_label",
    "non_empty",
    "total",
    "ratio",
    "company_name",
    "credit_code",
    "reason_code",
    "reason",
)


def _iso(value) -> str | None:
    return value.isoformat() if value is not None else None


def build_report(session: Session, job: ImportJob) -> dict:
    upload = session.get(ImportUpload, job.upload_id)
    errors = session.scalars(
        select(ImportJobError)
        .where(ImportJobError.job_id == job.id)
        .order_by(ImportJobError.sheet, ImportJobError.row_number)
    ).all()
    companies_total = session.scalar(
        select(func.count()).select_from(Company).where(Company.import_job_id == job.id)
    ) or 0

    return {
        "report_version": "1.0",
        "job_id": job.id,
        "org_id": job.org_id,
        "site_id": job.site_id,
        "source_filename": upload.filename if upload else None,
        "layout": upload.layout if upload else None,
        "source_sha256": upload.sha256 if upload else None,
        "status": job.status,
        "started_at": _iso(job.started_at),
        "finished_at": _iso(job.finished_at),
        "counts": {
            "company_rows": job.company_rows,
            "contact_rows": job.contact_rows,
            "companies_imported": job.companies_imported,
            "companies_in_db": int(companies_total),
            "companies_rejected": job.error_count,
            "error_rows": job.error_count,
            "contacts_imported": job.contacts_imported,
            "contacts_missing_phone": job.contacts_missing_phone,
            "contacts_skipped": job.contacts_skipped,
        },
        "completeness": compute_completeness(session, job.id),
        "errors": [
            {
                "sheet": error.sheet,
                "row": error.row_number,
                "reason_code": error.reason_code,
                "reason": error.reason,
                "company_name": error.company_name,
                "credit_code": error.credit_code,
            }
            for error in errors
        ],
        "mapping": json.loads(job.mapping_json or "{}"),
    }


def to_csv(report: dict) -> str:
    buffer = io.StringIO()
    writer = csv.DictWriter(buffer, fieldnames=CSV_COLUMNS, lineterminator="\n")
    writer.writeheader()

    counts = report["counts"]
    for key in (
        "company_rows",
        "contact_rows",
        "companies_imported",
        "companies_rejected",
        "error_rows",
        "contacts_imported",
        "contacts_missing_phone",
        "contacts_skipped",
    ):
        writer.writerow({"record_type": "summary", "field_key": key, "non_empty": counts.get(key)})

    for field in report["completeness"]["fields"]:
        writer.writerow(
            {
                "record_type": "completeness",
                "field_key": field["key"],
                "field_label": field["label"],
                "non_empty": field["non_empty"],
                "total": field["total"],
                "ratio": field["ratio"],
            }
        )
    overall = report["completeness"]["overall"]
    writer.writerow(
        {
            "record_type": "completeness",
            "field_key": "overall",
            "field_label": "六项关键字段总体",
            "non_empty": overall["non_empty"],
            "total": overall["total"],
            "ratio": overall["ratio"],
        }
    )

    for error in report["errors"]:
        writer.writerow(
            {
                "record_type": "error",
                "sheet": error["sheet"],
                "row_number": error["row"],
                "company_name": error["company_name"],
                "credit_code": error["credit_code"],
                "reason_code": error["reason_code"],
                "reason": error["reason"],
            }
        )
    return buffer.getvalue()
