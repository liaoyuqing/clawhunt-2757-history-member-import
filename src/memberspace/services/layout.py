"""Workbook layout detection: canonical two-sheet template or one flat sheet.

A flat export repeats the company columns on every contact row. Folding turns
that into the same logical company/contact pair the two-sheet template uses,
so both layouts go through exactly the same ``build_plan`` validation.
"""
from __future__ import annotations

from collections.abc import Mapping
from pathlib import Path

from .excel_io import DataRow, SheetData, read_workbook
from .mapping import COMPANY_FIELDS, COMPANY_SHEET, CONTACT_FIELDS, CONTACT_SHEET, HEADER_ALIASES

TWO_SHEET = "two_sheet"
FLAT = "flat"


def _field_columns(sheet: SheetData, fields: Mapping[str, str]) -> dict[str, str]:
    """Map canonical field names to real headers, honouring header aliases."""
    columns: dict[str, str] = {}
    used: set[str] = set()
    for field, labels in HEADER_ALIASES.items():
        if field not in fields:
            continue
        for header in sheet.headers:
            if header and header not in used and header in labels:
                columns[field] = header
                used.add(header)
                break
    return columns


def _looks_flat(sheet: SheetData) -> bool:
    columns = _field_columns(sheet, {**COMPANY_FIELDS, **CONTACT_FIELDS})
    return all(field in columns for field in ("company_name", "credit_code", "contact_name"))


def detect_layout(sheets: Mapping[str, SheetData]) -> str:
    if COMPANY_SHEET in sheets and CONTACT_SHEET in sheets:
        return TWO_SHEET
    for sheet in sheets.values():
        if _looks_flat(sheet):
            return FLAT
    return TWO_SHEET


def _cell(sheet: SheetData, row: DataRow, column: str | None) -> object:
    return sheet.value(row, column) if column else None


def _text(value: object) -> str:
    return "" if value is None else str(value).strip()


def fold_flat(sheet: SheetData) -> dict[str, SheetData]:
    """Split a flat sheet into logical company and contact tables."""
    company_columns = _field_columns(sheet, COMPANY_FIELDS)
    contact_columns = _field_columns(sheet, CONTACT_FIELDS)
    companies: list[DataRow] = []
    contacts: list[DataRow] = []
    seen_codes: set[str] = set()
    for row in sheet.rows:
        has_contact = any(
            _text(_cell(sheet, row, contact_columns.get(field)))
            for field in ("contact_name", "contact_phone", "contact_email", "is_primary")
        )
        code = _text(_cell(sheet, row, company_columns.get("credit_code")))
        if has_contact and code in seen_codes:
            contacts.append(
                DataRow(row.number, tuple(_cell(sheet, row, contact_columns.get(field)) for field in CONTACT_FIELDS))
            )
            continue
        # No contact cells (company-only row) or the first row of a company:
        # emit a company row. A repeated company keeps its own row so the
        # duplicate check still fires with the right row number.
        companies.append(
            DataRow(row.number, tuple(_cell(sheet, row, company_columns.get(field)) for field in COMPANY_FIELDS))
        )
        if code:
            seen_codes.add(code)
        if has_contact:
            contacts.append(
                DataRow(row.number, tuple(_cell(sheet, row, contact_columns.get(field)) for field in CONTACT_FIELDS))
            )
    return {
        COMPANY_SHEET: SheetData(COMPANY_SHEET, tuple(COMPANY_FIELDS.values()), tuple(companies)),
        CONTACT_SHEET: SheetData(CONTACT_SHEET, tuple(CONTACT_FIELDS.values()), tuple(contacts)),
    }


def normalize_workbook(
    sheets: Mapping[str, SheetData],
    layout: str | None = None,
) -> tuple[dict[str, SheetData], str, list[str]]:
    """Return canonical sheets, the detected layout and the source sheet names."""
    detected = layout or detect_layout(sheets)
    source_names = list(sheets.keys())
    if detected == FLAT:
        sheet = next(sheet for sheet in sheets.values() if _looks_flat(sheet))
        return fold_flat(sheet), FLAT, [sheet.name]
    return dict(sheets), TWO_SHEET, source_names


def read_import_workbook(path: Path) -> tuple[dict[str, SheetData], str, list[str]]:
    return normalize_workbook(read_workbook(path))
