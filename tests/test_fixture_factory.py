"""Data-factory contracts: volumes, injected defects, reproducibility (AC1)."""
from __future__ import annotations

import json

from openpyxl import load_workbook

from scripts.build_fixture import (
    COMPANY_COUNT,
    CONTACT_COUNT,
    DUPLICATE_COMPANY_COUNT,
    INVALID_CREDIT_COUNT,
    MISSING_PHONE_COUNT,
    SEED,
    build_manifest,
    build_records,
    fixture_digest,
    write_workbook,
)
from memberspace.validators import credit_code_is_valid


def test_factory_constants_match_the_work_order() -> None:
    assert (COMPANY_COUNT, CONTACT_COUNT) == (100, 260)
    assert (INVALID_CREDIT_COUNT, DUPLICATE_COMPANY_COUNT, MISSING_PHONE_COUNT) == (5, 3, 6)


def test_manifest_counts() -> None:
    manifest, records, contacts = build_manifest()
    counts = manifest["counts"]
    assert counts["company_rows"] == 100
    assert counts["contact_rows"] == 260
    assert counts["companies_expected_imported"] == 92
    assert counts["companies_expected_rejected"] == 8
    assert counts["invalid_credit_code_rows"] == 5
    assert counts["duplicate_company_rows"] == 3
    assert counts["contacts_missing_phone"] == 6
    assert len(records) == 100 and len(contacts) == 260


def test_five_rows_have_a_broken_credit_code_with_distinct_defects() -> None:
    built = build_records()
    records = built["company_records"]
    broken = [record for record in records if not credit_code_is_valid(record["credit_code"])]
    assert len(broken) == 5
    defects = sorted(record["defect"] for record in broken)
    assert defects == ["checksum", "illegal_char", "lowercase", "too_long", "too_short"]


def test_three_company_rows_are_exact_copies_of_an_earlier_row() -> None:
    manifest, records, _ = build_manifest()
    duplicates = [item for item in manifest["company_expectations"] if item["reason_code"] == "COMPANY_DUPLICATE"]
    assert len(duplicates) == 3
    rows = {(record["credit_code"], record["name"]) for record in records}
    for duplicate in duplicates:
        earlier = [
            item
            for item in manifest["company_expectations"]
            if item["row"] < duplicate["row"] and item["credit_code"] == duplicate["credit_code"]
        ]
        assert earlier, "重复行必须在首次出现之后"
        assert (duplicate["credit_code"], duplicate["name"]) in rows


def test_six_contacts_have_no_phone_and_the_rest_have_valid_numbers() -> None:
    built = build_records()
    phones = [row["phone"] for row in built["contact_rows"]]
    missing = [phone for phone in phones if phone is None]
    assert len(missing) == 6
    present = [phone for phone in phones if phone]
    assert len(present) == 254
    assert all(len(phone) == 11 and phone[0] == "1" and phone[1] in "35789" for phone in present)


def test_same_seed_reproduces_the_same_digest() -> None:
    first = build_records(SEED)
    second = build_records(SEED)
    other = build_records(SEED + 1)
    assert fixture_digest(first["company_records"], first["contact_rows"]) == fixture_digest(
        second["company_records"], second["contact_rows"]
    )
    assert fixture_digest(first["company_records"], first["contact_rows"]) != fixture_digest(
        other["company_records"], other["contact_rows"]
    )


def test_workbook_layout_and_cell_values(workbook_path, manifest) -> None:
    workbook = load_workbook(workbook_path, read_only=True, data_only=True)
    try:
        assert workbook.sheetnames == ["企业档案", "联系人"]
        company_sheet = workbook["企业档案"]
        contact_sheet = workbook["联系人"]
        rows = list(company_sheet.iter_rows(min_row=2, values_only=True))
        contact_rows = list(contact_sheet.iter_rows(min_row=2, values_only=True))
        headers = [cell.value for cell in company_sheet[1]]
    finally:
        workbook.close()

    assert headers == [
        "企业名称",
        "统一社会信用代码",
        "产业方向",
        "会籍档位",
        "所在城市",
        "会员起始日期",
    ]
    assert len(rows) == 100
    assert len(contact_rows) == 260
    blank_phones = [row for row in contact_rows if row[3] in (None, "")]
    assert len(blank_phones) == 6
    assert sum(1 for row in rows if not credit_code_is_valid(str(row[1]))) == 5


def test_manifest_rows_are_excel_one_based() -> None:
    manifest, _, _ = build_manifest()
    rows = [item["row"] for item in manifest["company_expectations"]]
    assert rows == list(range(2, 102))
    assert min(item["row"] for item in manifest["contact_expectations"]) == 2
    assert len(manifest["contact_expectations"]) == 260


def test_manifest_has_no_real_personal_data() -> None:
    manifest, records, contacts = build_manifest()
    emails = {row["email"] for row in contacts}
    assert all(email.endswith("@example.com") for email in emails)
    assert all(record["name"].endswith("有限公司") for record in records)
    assert all("@" not in json.dumps(manifest["company_expectations"], ensure_ascii=False) for _ in (0,))

def test_sample_workbook_bootstraps_only_when_missing(tmp_path) -> None:
    from scripts.build_fixture import ensure_samples

    assert ensure_samples(tmp_path) is True
    assert (tmp_path / "history_members.xlsx").exists()
    assert (tmp_path / "history_members_flat.xlsx").exists()
    assert (tmp_path / "history_members.manifest.json").exists()

    stamp = (tmp_path / "history_members.xlsx").stat().st_mtime_ns
    assert ensure_samples(tmp_path) is False
    assert (tmp_path / "history_members.xlsx").stat().st_mtime_ns == stamp
