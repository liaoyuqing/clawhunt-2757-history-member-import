"""End-to-end import through the real HTTP router (AC1-AC4)."""
from __future__ import annotations

import csv
import io
import random
from datetime import date, datetime
from pathlib import Path

from sqlalchemy import select

from memberspace.models import Company, Contact
from memberspace.services.excel_io import read_workbook
from memberspace.services.mapping import suggest_mapping

SAMPLE_SEED = 20260301


def _cell(value: object) -> str:
    if value is None:
        return ""
    if isinstance(value, datetime):
        return value.date().isoformat()
    if isinstance(value, date):
        return value.isoformat()
    return " ".join(str(value).replace("\u3000", " ").split())


def _load_companies(session_factory, job_id: str) -> list[Company]:
    session = session_factory()
    try:
        return list(
            session.execute(
                select(Company).where(Company.import_job_id == job_id).order_by(Company.source_row)
            ).scalars()
        )
    finally:
        session.close()


def _load_contacts(session_factory, job_id: str) -> list[Contact]:
    session = session_factory()
    try:
        return list(
            session.execute(select(Contact).where(Contact.import_job_id == job_id)).scalars()
        )
    finally:
        session.close()


def test_upload_exposes_both_sheets(import_run) -> None:
    upload = import_run["upload"]
    assert upload["filename"] == "history_members.xlsx"
    assert upload["sha256"] == __import__("hashlib").sha256(
        Path(import_run["workbook_path"]).read_bytes()
    ).hexdigest()
    sheets = {sheet["name"]: sheet for sheet in upload["sheets"]}
    assert sheets["企业档案"]["row_count"] == 100
    assert sheets["联系人"]["row_count"] == 260
    mapping = upload["suggested_mapping"]
    assert mapping["企业档案"]["credit_code"] == "统一社会信用代码"
    assert mapping["联系人"]["contact_phone"] == "联系人手机号"


def test_preview_predicts_the_import_outcome(import_run, manifest) -> None:
    preview = import_run["preview"]
    assert preview["blocking_issue_count"] == 0
    body = preview["preview"]
    assert body["companies"] == {"rows": 100, "valid": 92, "invalid_credit_code": 5, "duplicate": 3}
    assert body["contacts"] == {"rows": 260, "importable": 260, "missing_phone": 6, "skipped": 0}
    assert body["error_rows"] == 8
    assert len(preview["sample_rows"]["企业档案"]) == 2
    assert preview["sample_rows"]["企业档案"][0]["row"] == 2
    assert preview["coverage"]["企业档案"]["missing"] == []


def test_job_finishes_successfully(import_run) -> None:
    job = import_run["job"]
    assert job["status"] == "succeeded"
    assert job["failure_reason"] is None
    assert job["progress"]["processed_rows"] == job["progress"]["total_rows"] == 360
    assert job["progress"]["percent"] == 100.0
    assert job["counts"] == {
        "companies_imported": 92,
        "contacts_imported": 260,
        "contacts_missing_phone": 6,
        "contacts_skipped": 0,
        "error_rows": 8,
    }


def test_report_counts(import_run) -> None:
    counts = import_run["report"]["counts"]
    assert counts["companies_imported"] == 92
    assert counts["companies_in_db"] == 92
    assert counts["companies_rejected"] == 8
    assert counts["error_rows"] == 8
    assert counts["contacts_imported"] == 260
    assert counts["contacts_missing_phone"] == 6
    assert import_run["report"]["source_filename"] == "history_members.xlsx"


def test_error_report_lists_eight_rows_with_row_numbers_and_reasons(import_run, manifest) -> None:
    errors = import_run["report"]["errors"]
    assert len(errors) == 8
    expected = {
        item["row"]: item["reason_code"]
        for item in manifest["company_expectations"]
        if item["status"] == "rejected"
    }
    actual = {item["row"]: item["reason_code"] for item in errors}
    assert actual == expected
    assert set(actual.values()) == {"CREDIT_CODE_INVALID", "COMPANY_DUPLICATE"}
    for item in errors:
        assert item["sheet"] == "企业档案"
        assert item["reason"].strip()
        assert item["company_name"]
    duplicates = [item for item in errors if item["reason_code"] == "COMPANY_DUPLICATE"]
    assert len(duplicates) == 3
    assert all("重复" in item["reason"] for item in duplicates)
    credit_errors = [item for item in errors if item["reason_code"] == "CREDIT_CODE_INVALID"]
    assert len(credit_errors) == 5
    assert any("长度" in item["reason"] for item in credit_errors)
    assert any("校验位" in item["reason"] for item in credit_errors)
    assert any("非法字符" in item["reason"] for item in credit_errors)


def test_missing_phone_contacts_are_imported(import_run) -> None:
    contacts = _load_contacts(import_run["session_factory"], import_run["job_id"])
    assert len(contacts) == 260
    without_phone = [contact for contact in contacts if contact.phone is None]
    assert len(without_phone) == 6
    assert all(contact.name for contact in without_phone)
    companies = _load_companies(import_run["session_factory"], import_run["job_id"])
    company_ids = {company.id for company in companies}
    assert {contact.company_id for contact in without_phone} <= company_ids


def test_completeness_reports_six_fields_and_the_expected_ratios(import_run) -> None:
    completeness = import_run["report"]["completeness"]
    assert completeness["denominators"] == {"companies": 92, "contacts": 260}
    fields = {field["key"]: field for field in completeness["fields"]}
    assert list(fields) == [
        "company_name",
        "credit_code",
        "industry_direction",
        "membership_tier",
        "contact_name",
        "contact_phone",
    ]
    for key in ("company_name", "credit_code", "industry_direction", "membership_tier", "contact_name"):
        assert fields[key]["non_empty"] == fields[key]["total"]
        assert fields[key]["ratio"] == "1.000000"
    assert fields["contact_phone"]["non_empty"] == 254
    assert fields["contact_phone"]["total"] == 260
    assert fields["contact_phone"]["ratio"] == "0.976923"
    assert completeness["overall"] == {"non_empty": 882, "total": 888, "ratio": "0.993243"}


def test_independent_calculator_agrees_with_the_system_report(import_run) -> None:
    from scripts.completeness_check import compare, compute

    computed = compute(Path(import_run["workbook_path"]))
    checks, diffs = compare(computed, import_run["report"])
    assert diffs == []
    assert len(checks) >= 26
    assert all(check["ok"] for check in checks)


def test_ten_sampled_companies_match_the_source_file(import_run) -> None:
    sheets = read_workbook(Path(import_run["workbook_path"]))
    mapping = suggest_mapping(sheets)
    company_sheet = sheets["企业档案"]
    contact_sheet = sheets["联系人"]
    companies = _load_companies(import_run["session_factory"], import_run["job_id"])
    by_row = {company.source_row: company for company in companies}
    contacts = _load_contacts(import_run["session_factory"], import_run["job_id"])
    contacts_by_company: dict[str, int] = {}
    for contact in contacts:
        contacts_by_company[contact.company_id] = contacts_by_company.get(contact.company_id, 0) + 1

    sampled = random.Random(SAMPLE_SEED).sample(sorted(by_row), 10)
    assert len(sampled) == 10
    for row_number in sampled:
        company = by_row[row_number]
        source = next(row for row in company_sheet.rows if row.number == row_number)
        for attribute, field in (
            ("name", "company_name"),
            ("credit_code", "credit_code"),
            ("industry_direction", "industry_direction"),
            ("membership_tier", "membership_tier"),
            ("city", "city"),
            ("member_since", "member_since"),
        ):
            column = mapping["企业档案"].get(field)
            index = company_sheet.column_index(column) if column else None
            expected = _cell(source.values[index]) if index is not None else ""
            assert _cell(getattr(company, attribute)) == expected, f"行 {row_number} 字段 {field} 不一致"
        expected_contacts = [
            row
            for row in contact_sheet.rows
            if _cell(row.values[contact_sheet.column_index(mapping["联系人"]["credit_code"])])
            == company.credit_code
        ]
        assert contacts_by_company.get(company.id, 0) == len(expected_contacts)


def test_csv_report_contains_summary_completeness_and_errors(import_run) -> None:
    rows = list(csv.DictReader(io.StringIO(import_run["csv"])))
    kinds = [row["record_type"] for row in rows]
    assert kinds.count("summary") == 8
    assert kinds.count("completeness") == 7
    assert kinds.count("error") == 8
    summary = {row["field_key"]: row["non_empty"] for row in rows if row["record_type"] == "summary"}
    assert summary["company_rows"] == "100"
    assert summary["companies_imported"] == "92"
    assert summary["companies_rejected"] == "8"
    assert summary["contacts_missing_phone"] == "6"
    completeness = {row["field_key"]: row for row in rows if row["record_type"] == "completeness"}
    assert completeness["contact_phone"]["ratio"] == "0.976923"
    assert completeness["overall"]["ratio"] == "0.993243"
    errors = [row for row in rows if row["record_type"] == "error"]
    assert all(int(row["row_number"]) >= 2 for row in errors)
    assert {row["reason_code"] for row in errors} == {"CREDIT_CODE_INVALID", "COMPANY_DUPLICATE"}


def test_report_is_unavailable_until_the_job_succeeds(client, api, admin_headers, workbook_path) -> None:
    upload = api.upload(workbook_path)
    job = api.start_job(upload["upload_id"], options={"slowdown_ms_per_row": 5})
    response = client.get(f"/admin/import/jobs/{job['job_id']}/report", headers=admin_headers)
    assert response.status_code == 409
    assert "尚未成功完成" in response.json()["detail"]


def test_admin_token_is_required(client, workbook_path) -> None:
    assert client.get("/admin/import/jobs/unknown").status_code == 401
    assert client.post("/admin/import/previews", json={"upload_id": "x"}).status_code == 401
    assert client.get("/healthz").status_code == 200


def test_unknown_job_and_upload_are_404(client, api, admin_headers) -> None:
    assert client.get("/admin/import/jobs/does-not-exist", headers=admin_headers).status_code == 404
    response = client.post(
        "/admin/import/previews",
        json={"upload_id": "does-not-exist"},
        headers=admin_headers,
    )
    assert response.status_code == 404
