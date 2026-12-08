"""Deterministic data factory for the historical-member import fixture.

Everything here is fictional: company names are generated from a fixed word
pool, credit codes follow the GB 32100 checksum but are invented, and phone
numbers are synthetic sequences reserved for tests.

The workbook deliberately contains the defects the work order asks for:

* 5 company rows with a broken unified social credit code (3 defect shapes:
  wrong check character, wrong length, illegal character);
* 3 company rows that repeat a company already listed earlier (a classic
  double export from a legacy system);
* 6 contacts without a phone number - imported, but they cost completeness.

Usage::

    python scripts/build_fixture.py --out-dir samples
"""
from __future__ import annotations

import argparse
import hashlib
import json
import random
from datetime import date, datetime
from pathlib import Path

from openpyxl import Workbook
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter

SEED = 20260301
COMPANY_COUNT = 100
CONTACT_COUNT = 260
INVALID_CREDIT_COUNT = 5
DUPLICATE_COMPANY_COUNT = 3
MISSING_PHONE_COUNT = 6

COMPANY_SHEET = "企业档案"
CONTACT_SHEET = "联系人"
COMPANY_HEADERS = ("企业名称", "统一社会信用代码", "产业方向", "会籍档位", "所在城市", "会员起始日期")
CONTACT_HEADERS = ("企业名称", "统一社会信用代码", "联系人姓名", "联系人手机号", "联系人邮箱", "是否主联系人")
FLAT_SHEET = "历史会员"
FLAT_HEADERS = COMPANY_HEADERS + ("联系人姓名", "联系人手机号", "联系人邮箱", "是否主联系人")
PROJECT_ROOT = Path(__file__).resolve().parents[1]

ALPHABET = "0123456789ABCDEFGHJKLMNPQRTUWXY"
WEIGHTS = (1, 3, 9, 27, 19, 26, 16, 17, 20, 29, 25, 13, 8, 24, 10, 30, 28)

PREFIXES = (
    "星澜", "云栖", "汇岭", "澜川", "智谷", "清越", "木野", "拓界", "恒屿", "蓝湾",
    "启棠", "拾贝", "南渡", "远岑", "凝川", "沐石", "嘉树", "澄海", "百川", "比邻",
    "长风", "归禾", "朗润", "青屿", "见微",
)
SECTORS = ("智能制造", "数字科技", "产业服务", "绿色能源")
INDUSTRIES = ("智能制造", "数字内容", "跨境电商", "绿色能源", "企业服务", "生物医药", "文旅融合", "低空经济")
TIERS = ("铂金", "金卡", "银卡", "基础")
CITIES = (
    ("苏州工业园区", "320594"),
    ("深圳南山区", "440305"),
    ("杭州余杭区", "330110"),
    ("成都高新区", "510109"),
    ("武汉东湖高新区", "420115"),
    ("南京江北新区", "320111"),
)
SURNAMES = "张王李赵陈刘杨黄周吴徐孙马朱胡郭何高林罗"
GIVEN_NAMES = ("靖", "澜", "沐", "芊", "屿", "朗", "澈", "宁", "桐", "禾", "舟", "眠", "岚", "弈", "星", "珂", "予", "砚", "知", "岁")


def _checksum(payload: str) -> str:
    total = sum(ALPHABET.index(char) * weight for char, weight in zip(payload, WEIGHTS))
    return ALPHABET[(31 - total % 31) % 31]


def make_credit_code(rng: random.Random, region: str) -> str:
    body = "".join(rng.choice(ALPHABET) for _ in range(9))
    payload = "91" + region + body
    return payload + _checksum(payload)


def _break_check_digit(code: str) -> str:
    replacement = ALPHABET[(ALPHABET.index(code[-1]) + 1) % len(ALPHABET)]
    return code[:17] + replacement


def _truncate(code: str) -> str:
    return code[:17]


def _too_long(code: str) -> str:
    return code + "0"


def _lowercase_letter(code: str) -> str:
    return code[:10] + "a" + code[11:]


def _illegal_letter(code: str) -> str:
    return code[:12] + "I" + code[13:]


CREDIT_DEFECTS = (
    ("checksum", _break_check_digit, "CREDIT_CODE_INVALID"),
    ("too_short", _truncate, "CREDIT_CODE_INVALID"),
    ("too_long", _too_long, "CREDIT_CODE_INVALID"),
    ("lowercase", _lowercase_letter, "CREDIT_CODE_INVALID"),
    ("illegal_char", _illegal_letter, "CREDIT_CODE_INVALID"),
)


def _company_name(index: int) -> str:
    return f"{PREFIXES[index % len(PREFIXES)]}{SECTORS[(index // len(PREFIXES)) % len(SECTORS)]}有限公司"


def _phone(index: int) -> str:
    second = ("3", "5", "7", "8", "9")[index % 5]
    tail = f"{(index * 7919 + 104729) % 1000000000:09d}"
    return f"1{second}{tail}"


def _contact_name(index: int) -> str:
    return SURNAMES[index % len(SURNAMES)] + GIVEN_NAMES[(index // len(SURNAMES)) % len(GIVEN_NAMES)]


def build_records(seed: int = SEED) -> dict:
    rng = random.Random(seed)

    distinct_valid = COMPANY_COUNT - INVALID_CREDIT_COUNT - DUPLICATE_COMPANY_COUNT
    valid: list[dict] = []
    for index in range(distinct_valid):
        city, region = CITIES[index % len(CITIES)]
        valid.append(
            {
                "uid": f"C{index:03d}",
                "name": _company_name(index),
                "credit_code": make_credit_code(rng, region),
                "industry": INDUSTRIES[index % len(INDUSTRIES)],
                "tier": TIERS[(index * 3) % len(TIERS)],
                "city": city,
                "member_since": date(2020 + index % 6, 1 + index % 12, 1 + (index * 3) % 28),
                "defect": None,
            }
        )

    invalid: list[dict] = []
    for offset, (defect, mutate, _code) in enumerate(CREDIT_DEFECTS):
        index = len(valid) + offset
        city, region = CITIES[index % len(CITIES)]
        good = make_credit_code(rng, region)
        invalid.append(
            {
                "uid": f"X{offset:03d}",
                "name": _company_name(index),
                "credit_code": mutate(good),
                "industry": INDUSTRIES[(index + 3) % len(INDUSTRIES)],
                "tier": TIERS[(index + 1) % len(TIERS)],
                "city": city,
                "member_since": date(2021 + offset % 4, 2 + offset, 1),
                "defect": defect,
            }
        )

    records = valid + invalid
    rng.shuffle(records)

    duplicate_uids = [valid[index]["uid"] for index in rng.sample(range(len(valid)), DUPLICATE_COMPANY_COUNT)]
    for uid in duplicate_uids:
        source = next(record for record in records if record["uid"] == uid)
        source_position = records.index(source)
        clone = dict(source)
        clone["uid"] = source["uid"] + "-copy"
        clone["defect"] = "duplicate"
        clone["duplicate_of"] = source["uid"]
        insert_at = rng.randint(source_position + 1, len(records))
        records.insert(insert_at, clone)

    imported_codes: list[str] = []
    seen: set[str] = set()
    for record in records:
        if record["defect"] in {"checksum", "too_short", "too_long", "lowercase", "illegal_char"}:
            continue
        if record["credit_code"] in seen:
            continue
        seen.add(record["credit_code"])
        imported_codes.append(record["credit_code"])

    per_company = {code: 2 for code in imported_codes}
    for code in rng.sample(imported_codes, 76):
        per_company[code] = 3

    contact_rows: list[dict] = []
    sequence = 0
    emitted: set[str] = set()
    for record in records:
        code = record["credit_code"]
        if code in emitted or code not in per_company:
            continue
        emitted.add(code)
        for slot in range(per_company[code]):
            contact_rows.append(
                {
                    "company_name": record["name"],
                    "credit_code": code,
                    "name": _contact_name(sequence),
                    "phone": _phone(sequence),
                    "email": f"member{sequence:03d}@example.com",
                    "is_primary": slot == 0,
                    "sequence": sequence,
                }
            )
            sequence += 1

    missing_phone_codes = rng.sample(imported_codes, MISSING_PHONE_COUNT)
    for code in missing_phone_codes:
        for row in contact_rows:
            if row["credit_code"] == code:
                row["phone"] = None
                break

    return {
        "seed": seed,
        "company_records": records,
        "contact_rows": contact_rows,
        "imported_codes": imported_codes,
        "missing_phone_codes": missing_phone_codes,
    }


def fixture_digest(company_records: list[dict], contact_rows: list[dict]) -> str:
    """Content digest used to prove that the seed reproduces the same data."""
    canonical = {
        "companies": [
            {
                "row": position + 2,
                "name": record["name"],
                "credit_code": record["credit_code"],
                "industry": record["industry"],
                "tier": record["tier"],
                "city": record["city"],
                "member_since": record["member_since"].isoformat() if isinstance(record["member_since"], date) else record["member_since"],
            }
            for position, record in enumerate(company_records)
        ],
        "contacts": [
            {
                "row": position + 2,
                "credit_code": row["credit_code"],
                "name": row["name"],
                "phone": row["phone"],
            }
            for position, row in enumerate(contact_rows)
        ],
    }
    payload = json.dumps(canonical, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


def build_manifest(seed: int = SEED) -> tuple[dict, list[dict], list[dict]]:
    built = build_records(seed)
    records: list[dict] = built["company_records"]
    contacts: list[dict] = built["contact_rows"]

    seen: set[str] = set()
    expectations: list[dict] = []
    imported = 0
    for position, record in enumerate(records):
        row_number = position + 2
        defect = record["defect"]
        if defect in {"checksum", "too_short", "too_long", "lowercase", "illegal_char"}:
            status, reason_code = "rejected", "CREDIT_CODE_INVALID"
        elif record["credit_code"] in seen:
            status, reason_code = "rejected", "COMPANY_DUPLICATE"
        else:
            status, reason_code = "imported", None
            imported += 1
        seen.add(record["credit_code"])
        expectations.append(
            {
                "row": row_number,
                "name": record["name"],
                "credit_code": record["credit_code"],
                "defect": defect,
                "status": status,
                "reason_code": reason_code,
            }
        )

    contact_expectations = [
        {
            "row": position + 2,
            "credit_code": row["credit_code"],
            "name": row["name"],
            "phone": row["phone"],
        }
        for position, row in enumerate(contacts)
    ]

    rejected = len(records) - imported
    missing_phone = sum(1 for row in contacts if row["phone"] is None)
    manifest = {
        "seed": seed,
        "generator": "scripts/build_fixture.py",
        "fixture_digest": fixture_digest(records, contacts),
        "sheets": {"companies": COMPANY_SHEET, "contacts": CONTACT_SHEET},
        "headers": {"companies": list(COMPANY_HEADERS), "contacts": list(CONTACT_HEADERS)},
        "counts": {
            "company_rows": len(records),
            "contact_rows": len(contacts),
            "companies_expected_imported": imported,
            "companies_expected_rejected": rejected,
            "invalid_credit_code_rows": sum(1 for record in records if record["defect"] in {"checksum", "too_short", "too_long", "lowercase", "illegal_char"}),
            "duplicate_company_rows": sum(1 for record in records if record["defect"] == "duplicate"),
            "contacts_expected_imported": len(contacts),
            "contacts_missing_phone": missing_phone,
        },
        "company_expectations": expectations,
        "contact_expectations": contact_expectations,
        "notes": [
            "全部企业与联系人均为虚构数据，不对应任何真实主体。",
            "统一社会信用代码按 GB 32100 校验位规则生成，仅用于测试。",
            "同一份种子生成的 fixture_digest 恒定，可复现。",
        ],
    }
    return manifest, records, contacts


def _style_workbook(workbook: Workbook) -> None:
    header_fill = PatternFill("solid", fgColor="1F3864")
    header_font = Font(bold=True, color="FFFFFF")
    for sheet in workbook.worksheets:
        sheet.freeze_panes = "A2"
        for cell in sheet[1]:
            cell.fill = header_fill
            cell.font = header_font
            cell.alignment = Alignment(horizontal="center", vertical="center")
        for column_index, header in enumerate(sheet[1], start=1):
            width = max(12, min(28, len(str(header)) * 2 + 6))
            sheet.column_dimensions[get_column_letter(column_index)].width = width
        sheet.auto_filter.ref = sheet.dimensions

    workbook.properties.creator = "member-space fixture factory"
    workbook.properties.lastModifiedBy = "member-space fixture factory"
    workbook.properties.created = datetime(2026, 1, 1, 0, 0, 0)
    workbook.properties.modified = datetime(2026, 1, 1, 0, 0, 0)


def write_workbook(path: Path, records: list[dict], contacts: list[dict]) -> None:
    workbook = Workbook()
    company_sheet = workbook.active
    company_sheet.title = COMPANY_SHEET
    company_sheet.append(list(COMPANY_HEADERS))
    for record in records:
        company_sheet.append(
            [
                record["name"],
                record["credit_code"],
                record["industry"],
                record["tier"],
                record["city"],
                record["member_since"],
            ]
        )

    contact_sheet = workbook.create_sheet(CONTACT_SHEET)
    contact_sheet.append(list(CONTACT_HEADERS))
    for row in contacts:
        contact_sheet.append(
            [
                row["company_name"],
                row["credit_code"],
                row["name"],
                row["phone"],
                row["email"],
                "是" if row["is_primary"] else "否",
            ]
        )

    _style_workbook(workbook)
    workbook.save(path)


def write_flat_workbook(path: Path, records: list[dict], contacts: list[dict]) -> None:
    """Write the same 100/260 data as one flat sheet (company columns repeated)."""
    workbook = Workbook()
    sheet = workbook.active
    sheet.title = FLAT_SHEET
    sheet.append(list(FLAT_HEADERS))
    by_code: dict[str, dict] = {}
    for record in records:
        by_code.setdefault(record["credit_code"], record)

    for record in records:
        sheet.append(
            [
                record["name"],
                record["credit_code"],
                record["industry"],
                record["tier"],
                record["city"],
                record["member_since"],
                None,
                None,
                None,
                None,
            ]
        )

    for row in contacts:
        record = by_code[row["credit_code"]]
        sheet.append(
            [
                record["name"],
                record["credit_code"],
                record["industry"],
                record["tier"],
                record["city"],
                record["member_since"],
                row["name"],
                row["phone"],
                row["email"],
                "是" if row["is_primary"] else "否",
            ]
        )

    _style_workbook(workbook)
    workbook.save(path)


def write_manifest(path: Path, manifest: dict) -> None:
    path.write_text(json.dumps(manifest, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def ensure_samples(directory: Path | None = None) -> bool:
    """Create samples only when missing; return True when files were written."""
    out_dir = Path(directory) if directory else PROJECT_ROOT / "samples"
    workbook_path = out_dir / "history_members.xlsx"
    if workbook_path.exists():
        return False
    out_dir.mkdir(parents=True, exist_ok=True)
    manifest, records, contacts = build_manifest()
    write_workbook(workbook_path, records, contacts)
    write_flat_workbook(out_dir / "history_members_flat.xlsx", records, contacts)
    write_manifest(out_dir / "history_members.manifest.json", manifest)
    return True


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="生成虚构历史会员 Excel 与期望清单")
    parser.add_argument("--out-dir", default="samples", help="输出目录（默认 samples/）")
    parser.add_argument("--seed", type=int, default=SEED, help=f"随机种子（默认 {SEED}）")
    parser.add_argument("--workbook-name", default="history_members.xlsx")
    args = parser.parse_args(argv)

    out_dir = Path(args.out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    manifest, records, contacts = build_manifest(args.seed)
    workbook_path = out_dir / args.workbook_name
    write_workbook(workbook_path, records, contacts)
    flat_path = out_dir / (Path(args.workbook_name).stem + "_flat.xlsx")
    write_flat_workbook(flat_path, records, contacts)
    manifest_path = out_dir / (Path(args.workbook_name).stem + ".manifest.json")
    write_manifest(manifest_path, manifest)

    summary = {
        "workbook": str(workbook_path).replace("\\", "/"),
        "flat_workbook": str(flat_path).replace("\\", "/"),
        "manifest": str(manifest_path).replace("\\", "/"),
        "counts": manifest["counts"],
        "fixture_digest": manifest["fixture_digest"],
    }
    print(json.dumps(summary, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
