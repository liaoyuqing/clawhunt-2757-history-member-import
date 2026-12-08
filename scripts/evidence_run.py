"""Regenerate every piece of evidence quoted in the delivery document.

One command reproduces the fixture, runs the real import through the FastAPI
router (TestClient), downloads the JSON/CSV reconciliation reports, re-runs the
independent completeness calculation, samples ten companies against the source
workbook, captures a genuine slow-job timeout transcript, and finally runs the
pytest suite into docs/evidence/pytest.txt::

    python scripts/evidence_run.py --out docs/evidence

Everything is written under the output directory; nothing is uploaded.
"""
from __future__ import annotations

import argparse
import json
import random
import subprocess
import sys
import tempfile
import time
from dataclasses import replace
from datetime import date, datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "src"))

from fastapi.testclient import TestClient  # noqa: E402
from sqlalchemy import select  # noqa: E402

from memberspace.client import AdminImportClient  # noqa: E402
from memberspace.config import Settings  # noqa: E402
from memberspace.main import create_app  # noqa: E402
from memberspace.models import Company, Contact  # noqa: E402
from memberspace.polling import ImportTimeoutError, poll_import_job  # noqa: E402
from memberspace.services.excel_io import read_workbook  # noqa: E402
from memberspace.services.mapping import suggest_mapping  # noqa: E402

TOKEN = "evidence-admin-token"
SAMPLE_SEED = 20260301
SAMPLE_SIZE = 10


def _cell(value: object) -> str:
    if value is None:
        return ""
    if isinstance(value, datetime):
        return value.date().isoformat()
    if isinstance(value, date):
        return value.isoformat()
    return " ".join(str(value).replace("\u3000", " ").split())


def _settings(work: Path, **overrides) -> Settings:
    base = Settings(
        database_url="sqlite+pysqlite:///" + (work / "app.db").as_posix(),
        storage_dir=work / "storage",
        admin_token=TOKEN,
        import_batch_size=200,
    )
    return replace(base, **overrides) if overrides else base


def step_fixture(out_dir: Path) -> dict:
    from scripts.build_fixture import main as build_main

    fixture_dir = out_dir / "fixture"
    fixture_dir.mkdir(parents=True, exist_ok=True)
    build_main(["--out-dir", str(fixture_dir)])
    return {
        "workbook": fixture_dir / "history_members.xlsx",
        "flat_workbook": fixture_dir / "history_members_flat.xlsx",
        "manifest": json.loads(
            (fixture_dir / "history_members.manifest.json").read_text(encoding="utf-8")
        ),
    }


def step_import(workbook_path: Path, out_dir: Path, work: Path) -> dict:
    # The job takes a few hundred milliseconds; 60 attempts x 50 ms gives it a
    # comfortable budget while still exercising the documented retry loop.
    settings = _settings(work, poll_interval_seconds=0.05)
    app = create_app(settings)
    with TestClient(app) as client:
        api = AdminImportClient(http=client, token=TOKEN)
        upload = api.upload(workbook_path, filename="history_members.xlsx")
        preview = api.preview(upload["upload_id"], sample_rows=2)
        job = api.start_job(upload["upload_id"])
        job_id = job["job_id"]
        final = poll_import_job(
            api.job_status,
            job_id,
            max_attempts=settings.poll_max_attempts,
            interval_seconds=settings.poll_interval_seconds,
            sleep=time.sleep,
        )
        report = api.report(job_id)
        csv_body = api.report(job_id, fmt="csv")
        session_factory = app.state.session_factory

    (out_dir / "import-report.json").write_text(
        json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    (out_dir / "import-report.csv").write_text("\ufeff" + csv_body, encoding="utf-8")
    (out_dir / "job-status.json").write_text(
        json.dumps(
            {"upload": upload, "preview": preview, "job": final},
            ensure_ascii=False,
            indent=2,
        )
        + "\n",
        encoding="utf-8",
    )
    return {
        "upload": upload,
        "preview": preview,
        "job": final,
        "job_id": job_id,
        "report": report,
        "session_factory": session_factory,
    }




def step_flat_import(workbook_path: Path, out_dir: Path, work: Path) -> dict:
    """Same 100/260 data as one flat sheet: the outcome must not change."""
    settings = _settings(work, poll_interval_seconds=0.05)
    app = create_app(settings)
    with TestClient(app) as client:
        api = AdminImportClient(http=client, token=TOKEN)
        upload = api.upload(workbook_path, filename="history_members_flat.xlsx")
        preview = api.preview(upload["upload_id"], sample_rows=1)
        job = api.start_job(upload["upload_id"])
        final = poll_import_job(
            api.job_status,
            job["job_id"],
            max_attempts=settings.poll_max_attempts,
            interval_seconds=settings.poll_interval_seconds,
            sleep=time.sleep,
        )
        report = api.report(job["job_id"])

    payload = {
        "layout": upload.get("layout"),
        "source_sheets": upload.get("source_sheets"),
        "status": final["status"],
        "counts": report["counts"],
        "error_rows": [error["row"] for error in report["errors"]],
        "error_codes": [error["reason_code"] for error in report["errors"]],
        "completeness_overall": report["completeness"]["overall"],
    }
    (out_dir / "flat-report.json").write_text(
        json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    return payload


def step_completeness(workbook_path: Path, report_path: Path, out_dir: Path) -> dict:
    from scripts.completeness_check import compare, compute

    computed = compute(workbook_path)
    report = json.loads(report_path.read_text(encoding="utf-8"))
    checks, diffs = compare(computed, report)
    payload = {
        "workbook": workbook_path.name,
        "report": report_path.name,
        "ok": not diffs,
        "computed": {"counts": computed["counts"], "completeness": computed["completeness"]},
        "system": {"counts": report.get("counts"), "completeness": report.get("completeness")},
        "checks": checks,
        "diffs": diffs,
    }
    (out_dir / "completeness-check.json").write_text(
        json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    lines = [
        f"独立重算：企业 {computed['counts']['companies_imported']} 家，"
        f"联系人 {computed['counts']['contacts_imported']} 人，"
        f"缺手机号 {computed['counts']['contacts_missing_phone']} 人",
    ]
    for field in computed["completeness"]["fields"]:
        lines.append(
            f"  {field['key']:<20} {field['non_empty']:>4}/{field['total']:<4} ratio={field['ratio']}"
        )
    lines.append(f"  总体 ratio={computed['completeness']['overall']['ratio']}")
    lines.append(f"比对项 {len(checks)} 个，差异 {len(diffs)} 个")
    for diff in diffs:
        lines.append(f"  DIFF {diff['name']}: 独立={diff['computed']!r} 系统={diff['system']!r}")
    (out_dir / "completeness-check.txt").write_text("\n".join(lines) + "\n", encoding="utf-8")
    return payload


def step_sample(workbook_path: Path, job_id: str, session_factory, out_dir: Path) -> dict:
    sheets = read_workbook(workbook_path)
    mapping = suggest_mapping(sheets)
    company_sheet = sheets["企业档案"]
    contact_sheet = sheets["联系人"]
    company_mapping = mapping["企业档案"]
    contact_mapping = mapping["联系人"]

    session = session_factory()
    try:
        companies = session.execute(
            select(Company).where(Company.import_job_id == job_id).order_by(Company.source_row)
        ).scalars().all()
        contacts = session.execute(
            select(Contact).where(Contact.import_job_id == job_id)
        ).scalars().all()
    finally:
        session.close()

    by_row = {company.source_row: company for company in companies}
    contacts_by_company: dict[str, list[Contact]] = {}
    for contact in contacts:
        contacts_by_company.setdefault(contact.company_id, []).append(contact)

    sampled_rows = random.Random(SAMPLE_SEED).sample(sorted(by_row), min(SAMPLE_SIZE, len(by_row)))
    samples = []
    for row_number in sampled_rows:
        company = by_row[row_number]
        source_row = next(row for row in company_sheet.rows if row.number == row_number)
        checks = []
        for attribute, field in (
            ("name", "company_name"),
            ("credit_code", "credit_code"),
            ("industry_direction", "industry_direction"),
            ("membership_tier", "membership_tier"),
            ("city", "city"),
            ("member_since", "member_since"),
        ):
            column = company_mapping.get(field)
            index = company_sheet.column_index(column) if column else None
            expected = _cell(source_row.values[index]) if index is not None else ""
            actual = _cell(getattr(company, attribute))
            checks.append(
                {"field": field, "source": expected, "imported": actual, "ok": expected == actual}
            )
        expected_contacts = [
            row
            for row in contact_sheet.rows
            if _cell(row.values[contact_sheet.column_index(contact_mapping["credit_code"])])
            == company.credit_code
        ]
        actual_contacts = contacts_by_company.get(company.id, [])
        checks.append(
            {
                "field": "contact_count",
                "source": len(expected_contacts),
                "imported": len(actual_contacts),
                "ok": len(expected_contacts) == len(actual_contacts),
            }
        )
        samples.append({"row": row_number, "credit_code": company.credit_code, "checks": checks})

    payload = {
        "seed": SAMPLE_SEED,
        "sample_size": len(samples),
        "samples": samples,
        "ok": all(check["ok"] for sample in samples for check in sample["checks"]),
    }
    (out_dir / "sample-compare.json").write_text(
        json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    return payload


def step_slow_job(workbook_path: Path, out_dir: Path, work: Path) -> dict:
    # A genuinely slow job: the per-row delay is injected when the app is built
    # (test-only Python argument; the HTTP API has no timing knob), and 360 rows
    # x 3 ms is roughly one second while the 60-poll budget below is 300 ms.
    settings = _settings(
        work,
        import_batch_size=40,
        poll_interval_seconds=0.005,
        poll_max_attempts=60,
    )
    app = create_app(settings, per_row_delay_seconds=0.003)
    lines: list[str] = []
    attempts = 0
    with TestClient(app) as client:
        api = AdminImportClient(http=client, token=TOKEN)
        upload = api.upload(workbook_path, filename="history_members.xlsx")
        job = api.start_job(upload["upload_id"])
        job_id = job["job_id"]
        lines.append(
            f"提交慢任务 job_id={job_id}（延迟由 create_app(per_row_delay_seconds=0.003) 注入，HTTP 无耗时参数，批大小 {settings.import_batch_size}）"
        )
        try:
            poll_import_job(
                api.job_status,
                job_id,
                max_attempts=settings.poll_max_attempts,
                interval_seconds=settings.poll_interval_seconds,
                sleep=time.sleep,
            )
            lines.append("未触发超时（不符合预期）")
        except ImportTimeoutError as exc:
            attempts = settings.poll_max_attempts
            lines.append(f"轮询 {attempts} 次后抛出 ImportTimeoutError：{exc}")
        status = api.job_status(job_id)
        lines.append(
            f"超时瞬间任务状态={status['status']}，进度 {status['progress']['processed_rows']}/{status['progress']['total_rows']}"
        )
        deadline = time.time() + 30
        while status["status"] not in {"succeeded", "failed"} and time.time() < deadline:
            time.sleep(0.05)
            status = api.job_status(job_id)
        lines.append(
            f"慢任务最终状态={status['status']}，进度 {status['progress']['processed_rows']}/{status['progress']['total_rows']}，"
            f"失败原因={status['failure_reason']!r}"
        )
    (out_dir / "slow-job.txt").write_text("\n".join(lines) + "\n", encoding="utf-8")
    return {"attempts": attempts, "lines": lines}


def step_pytest(out_dir: Path) -> int:
    process = subprocess.run(
        [sys.executable, "-m", "pytest", "-o", "addopts=", "-v", "--strict-markers", "--no-header"],
        cwd=str(ROOT),
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
    )
    output = (process.stdout or "") + (process.stderr or "")
    (out_dir / "pytest.txt").write_text(output, encoding="utf-8")
    return process.returncode


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="重建全部交付证据")
    parser.add_argument("--out", default="docs/evidence")
    parser.add_argument("--skip-tests", action="store_true")
    args = parser.parse_args(argv)

    out_dir = (ROOT / args.out).resolve()
    out_dir.mkdir(parents=True, exist_ok=True)
    work = Path(tempfile.mkdtemp(prefix="evidence-"))

    fixture = step_fixture(out_dir)
    imported = step_import(fixture["workbook"], out_dir, work)
    flat = step_flat_import(fixture["flat_workbook"], out_dir, work)
    check = step_completeness(fixture["workbook"], out_dir / "import-report.json", out_dir)
    sample = step_sample(fixture["workbook"], imported["job_id"], imported["session_factory"], out_dir)
    slow = step_slow_job(fixture["workbook"], out_dir, work)

    exit_code = 0
    if not args.skip_tests:
        exit_code = step_pytest(out_dir)

    summary = {
        "counts": imported["report"]["counts"],
        "completeness_overall": imported["report"]["completeness"]["overall"],
        "independent_check_ok": check["ok"],
        "flat_counts": flat["counts"],
        "flat_error_rows": flat["error_rows"],
        "independent_diffs": len(check["diffs"]),
        "sample_ok": sample["ok"],
        "slow_job_attempts": slow["attempts"],
        "pytest_exit_code": exit_code if not args.skip_tests else None,
        "evidence_dir": str(out_dir).replace("\\", "/"),
    }
    print(json.dumps(summary, ensure_ascii=False, indent=2))
    if not check["ok"] or not sample["ok"] or flat["counts"]["companies_imported"] != 92 or exit_code != 0:
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
