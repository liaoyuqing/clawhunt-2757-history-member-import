"""Turn raw worksheet rows into an import plan (accepted rows + row issues).

Planning is pure: it reads :class:`SheetData` and returns dataclasses, so the
same code powers the mapping preview (dry run) and the real import. Nothing
here touches the database, which is why the preview can promise exact counts
before an administrator submits the job.
"""
from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field

from ..validators import PhoneFormatError, credit_code_problem, normalize_bool, normalize_date, normalize_phone, normalize_text
from .excel_io import SheetData
from .mapping import COMPANY_SHEET, CONTACT_SHEET


@dataclass(frozen=True)
class CompanyRecord:
    row: int
    name: str
    credit_code: str
    industry_direction: str | None
    membership_tier: str | None
    city: str | None
    member_since: str | None


@dataclass(frozen=True)
class ContactRecord:
    row: int
    credit_code: str
    name: str
    phone: str | None
    email: str | None
    is_primary: bool


@dataclass(frozen=True)
class RowIssue:
    sheet: str
    row: int
    code: str
    reason: str
    company_name: str | None = None
    credit_code: str | None = None


@dataclass
class ImportPlan:
    companies: list[CompanyRecord] = field(default_factory=list)
    contacts: list[ContactRecord] = field(default_factory=list)
    issues: list[RowIssue] = field(default_factory=list)
    company_rows: int = 0
    contact_rows: int = 0
    contacts_missing_phone: int = 0

    @property
    def invalid_credit_rows(self) -> int:
        return sum(1 for issue in self.issues if issue.code == "CREDIT_CODE_INVALID")

    @property
    def duplicate_rows(self) -> int:
        return sum(1 for issue in self.issues if issue.code == "COMPANY_DUPLICATE")

    @property
    def skipped_contacts(self) -> int:
        return sum(1 for issue in self.issues if issue.sheet == CONTACT_SHEET)


def _value(sheet: SheetData, row, column: str | None) -> object:
    return sheet.value(row, column)


def build_plan(sheets: Mapping[str, SheetData], mapping: Mapping[str, Mapping[str, str]]) -> ImportPlan:
    """Compute accepted companies/contacts and every rejected row."""
    plan = ImportPlan()
    company_sheet = sheets[COMPANY_SHEET]
    contact_sheet = sheets[CONTACT_SHEET]
    company_mapping = mapping.get(COMPANY_SHEET, {})
    contact_mapping = mapping.get(CONTACT_SHEET, {})
    plan.company_rows = len(company_sheet.rows)
    plan.contact_rows = len(contact_sheet.rows)

    seen: dict[str, int] = {}
    for row in company_sheet.rows:
        name = normalize_text(_value(company_sheet, row, company_mapping.get("company_name")))
        credit_code = normalize_text(_value(company_sheet, row, company_mapping.get("credit_code")))
        industry = normalize_text(_value(company_sheet, row, company_mapping.get("industry_direction")))
        tier = normalize_text(_value(company_sheet, row, company_mapping.get("membership_tier")))
        city = normalize_text(_value(company_sheet, row, company_mapping.get("city"))) or None
        try:
            member_since = normalize_date(_value(company_sheet, row, company_mapping.get("member_since")))
        except ValueError as exc:
            plan.issues.append(
                RowIssue(COMPANY_SHEET, row.number, "MEMBER_SINCE_INVALID", str(exc), name or None, credit_code or None)
            )
            continue

        if not name:
            plan.issues.append(
                RowIssue(COMPANY_SHEET, row.number, "COMPANY_NAME_REQUIRED", "企业名称为空", None, credit_code or None)
            )
            continue
        problem = credit_code_problem(credit_code)
        if problem is not None:
            plan.issues.append(RowIssue(COMPANY_SHEET, row.number, "CREDIT_CODE_INVALID", problem, name, credit_code or None))
            continue
        if credit_code in seen:
            plan.issues.append(
                RowIssue(
                    COMPANY_SHEET,
                    row.number,
                    "COMPANY_DUPLICATE",
                    f"重复企业：统一社会信用代码已出现在第 {seen[credit_code]} 行（{name}）",
                    name,
                    credit_code,
                )
            )
            continue

        seen[credit_code] = row.number
        plan.companies.append(
            CompanyRecord(
                row=row.number,
                name=name,
                credit_code=credit_code,
                industry_direction=industry or None,
                membership_tier=tier or None,
                city=city,
                member_since=member_since,
            )
        )

    accepted_codes = set(seen)
    contact_keys: set[tuple[str, str, str]] = set()
    for row in contact_sheet.rows:
        credit_code = normalize_text(_value(contact_sheet, row, contact_mapping.get("credit_code")))
        name = normalize_text(_value(contact_sheet, row, contact_mapping.get("contact_name")))
        raw_phone = _value(contact_sheet, row, contact_mapping.get("contact_phone"))
        email = normalize_text(_value(contact_sheet, row, contact_mapping.get("contact_email"))) or None
        is_primary = normalize_bool(_value(contact_sheet, row, contact_mapping.get("is_primary")))

        if credit_code not in accepted_codes:
            plan.issues.append(
                RowIssue(
                    CONTACT_SHEET,
                    row.number,
                    "CONTACT_COMPANY_UNKNOWN",
                    f"联系人所属企业未导入：统一社会信用代码「{credit_code or '空'}」不在已导入企业中",
                    None,
                    credit_code or None,
                )
            )
            continue
        if not name:
            plan.issues.append(
                RowIssue(CONTACT_SHEET, row.number, "CONTACT_NAME_REQUIRED", "联系人姓名为空", None, credit_code)
            )
            continue
        try:
            phone = normalize_phone(raw_phone)
        except PhoneFormatError as exc:
            plan.issues.append(RowIssue(CONTACT_SHEET, row.number, "CONTACT_PHONE_INVALID", str(exc), None, credit_code))
            continue
        key = (credit_code, name, phone or "")
        if key in contact_keys:
            plan.issues.append(
                RowIssue(
                    CONTACT_SHEET,
                    row.number,
                    "CONTACT_DUPLICATE",
                    "重复联系人：同一企业下姓名与手机号完全相同",
                    None,
                    credit_code,
                )
            )
            continue
        contact_keys.add(key)
        if phone is None:
            plan.contacts_missing_phone += 1
        plan.contacts.append(
            ContactRecord(
                row=row.number,
                credit_code=credit_code,
                name=name,
                phone=phone,
                email=email,
                is_primary=is_primary,
            )
        )

    plan.issues.sort(key=lambda issue: (issue.sheet, issue.row))
    return plan
