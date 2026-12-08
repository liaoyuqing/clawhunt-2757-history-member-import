"""Administrator import flow: upload -> mapping preview -> job -> report."""
from __future__ import annotations

import hashlib
import json
import os
from datetime import date, datetime
from pathlib import Path

from fastapi import APIRouter, Depends, File, HTTPException, Query, Request, Response, UploadFile, status
from sqlalchemy.orm import Session

from ..config import Settings
from ..models import ImportJob, ImportUpload, new_uuid
from ..schemas import JobCreateRequest, PreviewRequest
from ..services.excel_io import ExcelReadError, SheetData
from ..services.layout import read_import_workbook
from ..services.mapping import (
    COMPANY_SHEET,
    CONTACT_SHEET,
    blocking_issues,
    fields_for_sheet,
    mapping_issues,
    normalize_mapping,
    required_for_sheet,
    suggest_mapping,
)
from ..services.planning import build_plan
from ..services.reports import build_report, to_csv
from .deps import get_session, require_admin

router = APIRouter(prefix="/admin/import", tags=["admin-import"], dependencies=[Depends(require_admin)])

MAX_FILENAME_LENGTH = 120


def sanitize_filename(raw: str | None) -> str:
    """Keep only a plain basename: no directories, control characters or padding."""
    base = str(raw or "").replace("\\", "/").rsplit("/", 1)[-1]
    cleaned = "".join(ch for ch in base if ch.isprintable() and ch not in '<>:"|?*').strip(" .")
    cleaned = cleaned[:MAX_FILENAME_LENGTH]
    return cleaned or "upload.xlsx"


def _cell_text(value: object) -> str | None:
    if value is None:
        return None
    if isinstance(value, (datetime, date)):
        return value.isoformat()
    text = str(value).strip()
    return text or None


def _load_sheets(upload: ImportUpload) -> tuple[dict[str, SheetData], str, list[str]]:
    path = Path(upload.storage_path)
    if not path.exists():
        raise HTTPException(status_code=410, detail="上传文件已不在存储中，请重新上传")
    try:
        return read_import_workbook(path)
    except ExcelReadError as exc:
        raise HTTPException(status_code=400, detail=f"无法解析 Excel 文件：{exc}") from exc


def _require_upload(session: Session, upload_id: str) -> ImportUpload:
    upload = session.get(ImportUpload, upload_id)
    if upload is None:
        raise HTTPException(status_code=404, detail=f"上传记录 {upload_id} 不存在")
    return upload


def _resolve_mapping(payload: PreviewRequest, sheets: dict[str, SheetData]) -> dict[str, dict[str, str]]:
    if payload.mapping is None:
        return suggest_mapping(sheets)
    try:
        return normalize_mapping(payload.mapping)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


def _sample_rows(
    sheets: dict[str, SheetData],
    mapping: dict[str, dict[str, str]],
    limit: int,
) -> dict[str, list[dict]]:
    samples: dict[str, list[dict]] = {}
    for sheet_name in (COMPANY_SHEET, CONTACT_SHEET):
        sheet = sheets.get(sheet_name)
        if sheet is None:
            samples[sheet_name] = []
            continue
        sheet_mapping = mapping.get(sheet_name, {})
        rows: list[dict] = []
        for row in sheet.rows[:limit]:
            values = {
                field: _cell_text(sheet.value(row, sheet_mapping.get(field)))
                for field in fields_for_sheet(sheet_name)
            }
            rows.append({"row": row.number, "values": values})
        samples[sheet_name] = rows
    return samples


def _sheet_summaries(sheets: dict[str, SheetData], mapping: dict[str, dict[str, str]]) -> list[dict]:
    summaries = []
    for sheet_name in (COMPANY_SHEET, CONTACT_SHEET):
        sheet = sheets.get(sheet_name)
        if sheet is None:
            continue
        sheet_mapping = mapping.get(sheet_name, {})
        mapped_columns = {column for column in sheet_mapping.values() if column}
        summaries.append(
            {
                "name": sheet_name,
                "columns": list(sheet.headers),
                "row_count": len(sheet.rows),
                "mapped_fields": dict(sheet_mapping),
                "unmapped_columns": [column for column in sheet.headers if column and column not in mapped_columns],
            }
        )
    return summaries


def _coverage(mapping: dict[str, dict[str, str]]) -> dict:
    coverage = {}
    for sheet_name in (COMPANY_SHEET, CONTACT_SHEET):
        sheet_mapping = mapping.get(sheet_name, {})
        required = list(required_for_sheet(sheet_name))
        coverage[sheet_name] = {
            "required": required,
            "mapped": [field for field in required if sheet_mapping.get(field)],
            "missing": [field for field in required if not sheet_mapping.get(field)],
        }
    return coverage


@router.post("/uploads", status_code=status.HTTP_201_CREATED)
async def upload_workbook(
    request: Request,
    file: UploadFile = File(...),
    session: Session = Depends(get_session),
) -> dict:
    settings: Settings = request.app.state.settings
    payload = await file.read()
    if not payload:
        raise HTTPException(status_code=400, detail="上传文件为空")
    if len(payload) > settings.max_upload_bytes:
        raise HTTPException(
            status_code=413,
            detail=f"文件超出上限（{len(payload)} 字节 > {settings.max_upload_bytes} 字节）",
        )

    display_name = sanitize_filename(file.filename)
    upload_id = new_uuid()
    target = settings.storage_dir / "uploads" / f"{upload_id}.xlsx"
    part = target.with_name(target.name + ".part")
    try:
        part.write_bytes(payload)
        os.replace(part, target)
    except OSError:
        part.unlink(missing_ok=True)
        raise
    try:
        sheets, layout, source_sheets = read_import_workbook(target)
    except ExcelReadError as exc:
        target.unlink(missing_ok=True)
        part.unlink(missing_ok=True)
        raise HTTPException(status_code=400, detail=f"无法解析 Excel 文件：{exc}") from exc

    upload = ImportUpload(
        id=upload_id,
        org_id=settings.org_id,
        site_id=settings.site_id,
        filename=display_name,
        sha256=hashlib.sha256(payload).hexdigest(),
        size_bytes=len(payload),
        storage_path=str(target),
        layout=layout,
        sheets_json=json.dumps(
            {
                "layout": layout,
                "source_sheets": source_sheets,
                "sheets": {
                    name: {"columns": list(sheet.headers), "row_count": len(sheet.rows)}
                    for name, sheet in sheets.items()
                },
            },
            ensure_ascii=False,
        ),
        created_by="admin",
    )
    session.add(upload)
    session.commit()

    return {
        "upload_id": upload.id,
        "filename": upload.filename,
        "layout": layout,
        "source_sheets": source_sheets,
        "sha256": upload.sha256,
        "size_bytes": upload.size_bytes,
        "sheets": _sheet_summaries(sheets, {}),
        "suggested_mapping": suggest_mapping(sheets),
    }


@router.post("/previews")
def preview_mapping(
    payload: PreviewRequest,
    request: Request,
    session: Session = Depends(get_session),
) -> dict:
    upload = _require_upload(session, payload.upload_id)
    sheets, layout, source_sheets = _load_sheets(upload)
    mapping = _resolve_mapping(payload, sheets)
    issues = mapping_issues(mapping, sheets)
    blocking = blocking_issues(issues)

    preview: dict | None = None
    if not blocking:
        plan = build_plan(sheets, mapping)
        preview = {
            "companies": {
                "rows": plan.company_rows,
                "valid": len(plan.companies),
                "invalid_credit_code": plan.invalid_credit_rows,
                "duplicate": plan.duplicate_rows,
            },
            "contacts": {
                "rows": plan.contact_rows,
                "importable": len(plan.contacts),
                "missing_phone": plan.contacts_missing_phone,
                "skipped": plan.skipped_contacts,
            },
            "error_rows": len(plan.issues),
        }

    return {
        "upload_id": upload.id,
        "layout": layout,
        "source_sheets": source_sheets,
        "mapping": {"sheets": mapping},
        "sheets": _sheet_summaries(sheets, mapping),
        "coverage": _coverage(mapping),
        "issues": issues,
        "blocking_issue_count": len(blocking),
        "preview": preview,
        "sample_rows": _sample_rows(sheets, mapping, payload.sample_rows) if not blocking else {},
    }


@router.post("/jobs", status_code=status.HTTP_202_ACCEPTED)
def create_job(
    payload: JobCreateRequest,
    request: Request,
    session: Session = Depends(get_session),
) -> dict:
    settings: Settings = request.app.state.settings
    upload = _require_upload(session, payload.upload_id)
    sheets, _layout, _source_sheets = _load_sheets(upload)
    mapping = _resolve_mapping(payload, sheets)
    blocking = blocking_issues(mapping_issues(mapping, sheets))
    if blocking:
        raise HTTPException(
            status_code=422,
            detail={"message": "字段映射未通过校验，未创建导入任务", "issues": blocking},
        )

    job = ImportJob(
        org_id=settings.org_id,
        site_id=settings.site_id,
        upload_id=upload.id,
        status="pending",
        mapping_json=json.dumps(mapping, ensure_ascii=False),
        options_json="{}",
        created_by="admin",
    )
    session.add(job)
    session.commit()

    request.app.state.job_runner.submit(job.id)
    return {
        "job_id": job.id,
        "status": job.status,
        "poll": {
            "max_attempts": settings.poll_max_attempts,
            "interval_seconds": settings.poll_interval_seconds,
        },
    }


@router.get("/jobs/{job_id}")
def get_job(job_id: str, request: Request) -> dict:
    try:
        return request.app.state.status_source.fetch(job_id)
    except KeyError as exc:
        raise HTTPException(status_code=404, detail=f"导入任务 {job_id} 不存在") from exc


@router.get("/jobs/{job_id}/report")
def get_report(
    job_id: str,
    session: Session = Depends(get_session),
    report_format: str = Query(default="json", alias="format", pattern="^(json|csv)$"),
) -> Response:
    job = session.get(ImportJob, job_id)
    if job is None:
        raise HTTPException(status_code=404, detail=f"导入任务 {job_id} 不存在")
    if job.status != "succeeded":
        raise HTTPException(
            status_code=409,
            detail=f"任务尚未成功完成（当前状态 {job.status}），无法下载核对报告",
        )
    report = build_report(session, job)
    if report_format == "csv":
        return Response(
            content=to_csv(report),
            media_type="text/csv; charset=utf-8",
            headers={"Content-Disposition": f'attachment; filename="import-report-{job.id}.csv"'},
        )
    return Response(
        content=json.dumps(report, ensure_ascii=False, indent=2),
        media_type="application/json; charset=utf-8",
        headers={"Content-Disposition": f'inline; filename="import-report-{job.id}.json"'},
    )
