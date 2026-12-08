"""Independent completeness calculator - deliberately shares no code with the
service under test.

The point of this script is that it is a *second implementation*: it opens the
source workbook with openpyxl directly, re-implements the GB 32100 check
character, re-derives which rows the import must accept, and recomputes the
six completeness ratios. The system report is only read as JSON. If the two
implementations disagree by even one row, the diff is printed and the exit
code is 1.

Usage::

    python scripts/completeness_check.py \
        --workbook samples/history_members.xlsx \
        --report docs/evidence/import-report.json \
        --json-out docs/evidence/completeness-check.json
"""
from __future__ import annotations

import argparse
import json
import sys
from decimal import ROUND_HALF_UP, Decimal
from pathlib import Path

from openpyxl import load_workbook

ALPHABET = "0123456789ABCDEFGHJKLMNPQRTUWXY"
WEIGHTS = (1, 3, 9, 27, 19, 26, 16, 17, 20, 29, 25, 13, 8, 24, 10, 30, 28)

COMPANY_SHEET = "企业档案"
CONTACT_SHEET = "联系人"

COMPANY_COLUMNS = {
    "name": "企业名称",
    "credit_code": "统一社会信用代码",
    "industry": "产业方向",
    "tier": "会籍档位",
}
CONTACT_COLUMNS = {
    "name": "联系人姓名",
    "phone": "联系人手机号",
    "credit_code": "统一社会信用代码",
}

FIELD_ORDER = (
    ("company_name", "企业名称", "company"),
    ("credit_code", "统一社会信用代码", "company"),
    ("industry_direction", "产业方向", "company"),
    ("membership_tier", "会籍档位", "company"),
    ("contact_name", "联系人姓名", "contact"),
    ("contact_phone", "联系人手机号", "contact"),
)


def check_code(code: str) -> bool:
    if len(code) != 18:
        return False
    if any(char not in ALPHABET for char in code):
        return False
    total = 0
    for position in range(17):
        total += ALPHABET.find(code[position]) * WEIGHTS[position]
    return ALPHABET[(31 - total % 31) % 31] == code[17]


def text_of(value: object) -> str:
    if value is None:
        return ""
    return " ".join(str(value).replace("\u3000", " ").split())


def ratio_of(non_empty: int, total: int) -> str:
    if total == 0:
        return "0.000000"
    value = Decimal(non_empty) / Decimal(total)
    return str(value.quantize(Decimal("0.000001"), rounding=ROUND_HALF_UP))


def read_sheet(workbook, title: str, columns: dict[str, str]) -> tuple[dict[str, int], list[dict]]:
    if title not in workbook.sheetnames:
        raise SystemExit(f"工作簿缺少工作表「{title}」")
    sheet = workbook[title]
    header = [text_of(cell.value) for cell in sheet[1]]
    index: dict[str, int] = {}
    for key, column_name in columns.items():
        if column_name not in header:
            raise SystemExit(f"工作表「{title}」缺少列「{column_name}」，实际表头：{header}")
        index[key] = header.index(column_name)
    rows: list[dict] = []
    for row_number, row in enumerate(sheet.iter_rows(min_row=2, values_only=True), start=2):
        if all(cell is None or text_of(cell) == "" for cell in row):
            continue
        rows.append(
            {"row": row_number, "cells": {key: row[position] if position < len(row) else None for key, position in index.items()}}
        )
    return index, rows


def compute(workbook_path: Path) -> dict:
    workbook = load_workbook(workbook_path, read_only=True, data_only=True)
    try:
        _, company_rows = read_sheet(workbook, COMPANY_SHEET, COMPANY_COLUMNS)
        _, contact_rows = read_sheet(workbook, CONTACT_SHEET, CONTACT_COLUMNS)
    finally:
        workbook.close()

    accepted: list[dict] = []
    rejected: list[dict] = []
    seen: set[str] = set()
    for item in company_rows:
        cells = item["cells"]
        code = text_of(cells["credit_code"])
        name = text_of(cells["name"])
        if not check_code(code):
            rejected.append({"sheet": COMPANY_SHEET, "row": item["row"], "reason_code": "CREDIT_CODE_INVALID", "name": name})
            seen.add(code)
            continue
        if code in seen:
            rejected.append({"sheet": COMPANY_SHEET, "row": item["row"], "reason_code": "COMPANY_DUPLICATE", "name": name})
            continue
        seen.add(code)
        accepted.append({"row": item["row"], "name": name, "credit_code": code, "industry": text_of(cells["industry"]), "tier": text_of(cells["tier"])})

    accepted_codes = {row["credit_code"] for row in accepted}
    contacts: list[dict] = []
    for item in contact_rows:
        cells = item["cells"]
        code = text_of(cells["credit_code"])
        if code not in accepted_codes:
            continue
        contacts.append({"row": item["row"], "credit_code": code, "name": text_of(cells["name"]), "phone": text_of(cells["phone"])})

    counts = {
        "company_rows": len(company_rows),
        "contact_rows": len(contact_rows),
        "companies_imported": len(accepted),
        "companies_rejected": len(rejected),
        "contacts_imported": len(contacts),
        "contacts_missing_phone": sum(1 for row in contacts if not row["phone"]),
        "error_rows": len(rejected),
    }

    non_empty = {
        "company_name": sum(1 for row in accepted if row["name"]),
        "credit_code": sum(1 for row in accepted if row["credit_code"]),
        "industry_direction": sum(1 for row in accepted if row["industry"]),
        "membership_tier": sum(1 for row in accepted if row["tier"]),
        "contact_name": sum(1 for row in contacts if row["name"]),
        "contact_phone": sum(1 for row in contacts if row["phone"]),
    }
    fields = []
    overall_non_empty = 0
    overall_total = 0
    for key, label, level in FIELD_ORDER:
        total = len(accepted) if level == "company" else len(contacts)
        fields.append(
            {
                "key": key,
                "label": label,
                "level": level,
                "non_empty": non_empty[key],
                "total": total,
                "ratio": ratio_of(non_empty[key], total),
            }
        )
        overall_non_empty += non_empty[key]
        overall_total += total

    return {
        "counts": counts,
        "completeness": {
            "fields": fields,
            "overall": {
                "non_empty": overall_non_empty,
                "total": overall_total,
                "ratio": ratio_of(overall_non_empty, overall_total),
            },
        },
        "accepted_companies": accepted,
        "rejected_rows": rejected,
        "contacts": contacts,
    }


def compare(computed: dict, report: dict) -> tuple[list[dict], list[dict]]:
    checks: list[dict] = []
    diffs: list[dict] = []

    def record(name: str, expected, actual) -> None:
        ok = expected == actual
        checks.append({"name": name, "computed": expected, "system": actual, "ok": ok})
        if not ok:
            diffs.append({"name": name, "computed": expected, "system": actual})

    system_counts = report.get("counts", {})
    for key in ("company_rows", "contact_rows", "companies_imported", "companies_rejected", "contacts_imported", "contacts_missing_phone", "error_rows"):
        record(f"counts.{key}", computed["counts"][key], system_counts.get(key))

    system_fields = {field["key"]: field for field in report.get("completeness", {}).get("fields", [])}
    for field in computed["completeness"]["fields"]:
        key = field["key"]
        system_field = system_fields.get(key)
        if system_field is None:
            record(f"completeness.{key}.present", True, False)
            continue
        record(f"completeness.{key}.non_empty", field["non_empty"], system_field.get("non_empty"))
        record(f"completeness.{key}.total", field["total"], system_field.get("total"))
        record(f"completeness.{key}.ratio", field["ratio"], system_field.get("ratio"))

    system_overall = report.get("completeness", {}).get("overall", {})
    record("completeness.overall.non_empty", computed["completeness"]["overall"]["non_empty"], system_overall.get("non_empty"))
    record("completeness.overall.total", computed["completeness"]["overall"]["total"], system_overall.get("total"))
    record("completeness.overall.ratio", computed["completeness"]["overall"]["ratio"], system_overall.get("ratio"))

    system_errors = {
        (item.get("sheet"), item.get("row")): item.get("reason_code")
        for item in report.get("errors", [])
    }
    computed_errors = {(item["sheet"], item["row"]): item["reason_code"] for item in computed["rejected_rows"]}
    record("errors.rows", sorted(computed_errors), sorted(system_errors))
    for key in sorted(set(computed_errors) | set(system_errors)):
        record(f"errors.reason[{key[0]}!{key[1]}]", computed_errors.get(key), system_errors.get(key))

    return checks, diffs


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="独立重算历史会员导入的关键字段完整度并与系统报告比对")
    parser.add_argument("--workbook", required=True, help="源 Excel 路径")
    parser.add_argument("--report", required=True, help="系统核对报告 JSON 路径")
    parser.add_argument("--json-out", default=None, help="可选：把比对结果写入 JSON")
    parser.add_argument("--quiet", action="store_true")
    args = parser.parse_args(argv)

    workbook_path = Path(args.workbook)
    report_path = Path(args.report)
    for path in (workbook_path, report_path):
        if not path.exists():
            raise SystemExit(f"文件不存在：{path}")

    computed = compute(workbook_path)
    report = json.loads(report_path.read_text(encoding="utf-8"))
    checks, diffs = compare(computed, report)

    result = {
        "workbook": workbook_path.name,
        "report": report_path.name,
        "ok": not diffs,
        "computed": {"counts": computed["counts"], "completeness": computed["completeness"]},
        "system": {"counts": report.get("counts"), "completeness": report.get("completeness")},
        "checks": checks,
        "diffs": diffs,
    }
    if args.json_out:
        out = Path(args.json_out)
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    if not args.quiet:
        print(f"独立重算：企业 {computed['counts']['companies_imported']} 家，联系人 {computed['counts']['contacts_imported']} 人，缺手机号 {computed['counts']['contacts_missing_phone']} 人")
        for field in computed["completeness"]["fields"]:
            print(f"  {field['key']:<20} {field['non_empty']:>4}/{field['total']:<4} ratio={field['ratio']}")
        print(f"  总体 ratio={computed['completeness']['overall']['ratio']}")
        print(f"比对项 {len(checks)} 个，差异 {len(diffs)} 个")
        for diff in diffs:
            print(f"  DIFF {diff['name']}: 独立={diff['computed']!r} 系统={diff['system']!r}")
    return 0 if not diffs else 1


if __name__ == "__main__":
    sys.exit(main())
