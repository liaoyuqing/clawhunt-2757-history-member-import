"""Canonical field catalogue, header heuristics and mapping validation.

The upload endpoint suggests a mapping from header names; the admin reviews it
in the mapping-preview step and may override any column before submitting the
job. Validation here is what turns a wrong mapping into an explicit blocking
issue instead of a silently empty import.
"""
from __future__ import annotations

from collections.abc import Mapping

from .excel_io import SheetData

COMPANY_SHEET = "企业档案"
CONTACT_SHEET = "联系人"

COMPANY_FIELDS: dict[str, str] = {
    "company_name": "企业名称",
    "credit_code": "统一社会信用代码",
    "industry_direction": "产业方向",
    "membership_tier": "会籍档位",
    "city": "所在城市",
    "member_since": "会员起始日期",
}
CONTACT_FIELDS: dict[str, str] = {
    "company_name": "企业名称",
    "credit_code": "统一社会信用代码",
    "contact_name": "联系人姓名",
    "contact_phone": "联系人手机号",
    "contact_email": "联系人邮箱",
    "is_primary": "是否主联系人",
}
REQUIRED_COMPANY_FIELDS = ("company_name", "credit_code", "industry_direction", "membership_tier")
REQUIRED_CONTACT_FIELDS = ("contact_name", "credit_code")

HEADER_ALIASES: dict[str, tuple[str, ...]] = {
    "company_name": ("企业名称", "公司名称", "会员企业", "企业"),
    "credit_code": ("统一社会信用代码", "信用代码", "统一信用代码", "社会信用代码"),
    "industry_direction": ("产业方向", "产业领域", "行业方向", "产业赛道"),
    "membership_tier": ("会籍档位", "会籍级别", "会员档位", "会员级别"),
    "city": ("所在城市", "城市", "所属城市"),
    "member_since": ("会员起始日期", "入会日期", "起始日期", "加入日期"),
    "contact_name": ("联系人姓名", "联系人", "姓名"),
    "contact_phone": ("联系人手机号", "手机号", "手机号码", "联系电话", "电话"),
    "contact_email": ("联系人邮箱", "邮箱", "电子邮箱"),
    "is_primary": ("是否主联系人", "主联系人", "首要联系人"),
}


def fields_for_sheet(sheet: str) -> dict[str, str]:
    return COMPANY_FIELDS if sheet == COMPANY_SHEET else CONTACT_FIELDS


def required_for_sheet(sheet: str) -> tuple[str, ...]:
    return REQUIRED_COMPANY_FIELDS if sheet == COMPANY_SHEET else REQUIRED_CONTACT_FIELDS


def suggest_mapping(sheets: Mapping[str, SheetData]) -> dict[str, dict[str, str]]:
    """Best-effort mapping from workbook headers to canonical field names."""
    suggestion: dict[str, dict[str, str]] = {}
    for sheet_name in (COMPANY_SHEET, CONTACT_SHEET):
        sheet = sheets.get(sheet_name)
        if sheet is None:
            continue
        mapped: dict[str, str] = {}
        used_columns: set[str] = set()
        for field, labels in HEADER_ALIASES.items():
            if field not in fields_for_sheet(sheet_name):
                continue
            for column in sheet.headers:
                if not column or column in used_columns:
                    continue
                if column in labels:
                    mapped[field] = column
                    used_columns.add(column)
                    break
        suggestion[sheet_name] = mapped
    return suggestion


def normalize_mapping(payload: object) -> dict[str, dict[str, str]]:
    """Accept either ``{sheet: {field: column}}`` or ``{"sheets": {...}}``."""
    if payload is None:
        return {}
    if not isinstance(payload, Mapping):
        raise ValueError("mapping 必须是对象")
    raw = payload.get("sheets", payload)
    if not isinstance(raw, Mapping):
        raise ValueError("mapping.sheets 必须是对象")
    normalized: dict[str, dict[str, str]] = {}
    for sheet_name, sheet_mapping in raw.items():
        if not isinstance(sheet_mapping, Mapping):
            raise ValueError(f"工作表「{sheet_name}」的映射必须是对象")
        normalized[str(sheet_name)] = {
            str(field): str(column) for field, column in sheet_mapping.items() if column
        }
    return normalized


def mapping_issues(mapping: Mapping[str, Mapping[str, str]], sheets: Mapping[str, SheetData]) -> list[dict]:
    """Return blocking/warning issues for a proposed mapping."""
    issues: list[dict] = []
    for sheet_name in (COMPANY_SHEET, CONTACT_SHEET):
        sheet = sheets.get(sheet_name)
        sheet_mapping = mapping.get(sheet_name, {})
        if sheet is None:
            issues.append({
                "severity": "blocking",
                "code": "sheet_missing",
                "sheet": sheet_name,
                "field": None,
                "message": f"工作簿缺少工作表「{sheet_name}」",
            })
            continue
        known = fields_for_sheet(sheet_name)
        for field, column in sheet_mapping.items():
            if field not in known:
                issues.append({
                    "severity": "warning",
                    "code": "unknown_field",
                    "sheet": sheet_name,
                    "field": field,
                    "message": f"工作表「{sheet_name}」的字段「{field}」不在契约内，已忽略",
                })
                continue
            if sheet.column_index(column) is None:
                issues.append({
                    "severity": "blocking",
                    "code": "column_missing",
                    "sheet": sheet_name,
                    "field": field,
                    "message": f"工作表「{sheet_name}」不存在列「{column}」",
                })
        for field in required_for_sheet(sheet_name):
            if not sheet_mapping.get(field):
                issues.append({
                    "severity": "blocking",
                    "code": "required_field_unmapped",
                    "sheet": sheet_name,
                    "field": field,
                    "message": f"必填字段「{known.get(field, field)}」未映射到任何列",
                })
        unmapped = [
            column
            for column in sheet.headers
            if column and column not in set(sheet_mapping.values())
        ]
        if unmapped:
            issues.append({
                "severity": "warning",
                "code": "column_unmapped",
                "sheet": sheet_name,
                "field": None,
                "message": "未映射的列（按需导入时可忽略）：" + "、".join(unmapped),
            })
    return issues


def blocking_issues(issues: list[dict]) -> list[dict]:
    return [issue for issue in issues if issue["severity"] == "blocking"]
