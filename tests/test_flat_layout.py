"""Flat single-sheet layout: same 100/260 data, same 92/8/6 outcome (AC1)."""
from __future__ import annotations

from pathlib import Path

from fastapi.testclient import TestClient

from memberspace.client import AdminImportClient
from memberspace.config import Settings
from memberspace.main import create_app
from memberspace.polling import poll_import_job
from scripts.build_fixture import build_manifest, write_flat_workbook

ADMIN_TOKEN = "test-admin-token"


def test_flat_sheet_imports_exactly_like_the_two_sheet_template(tmp_path: Path, manifest: dict) -> None:
    _, records, contacts = build_manifest()
    workbook = tmp_path / "history_members_flat.xlsx"
    write_flat_workbook(workbook, records, contacts)

    settings = Settings(
        database_url="sqlite+pysqlite:///" + (tmp_path / "app.db").as_posix(),
        storage_dir=tmp_path / "storage",
        admin_token=ADMIN_TOKEN,
        poll_interval_seconds=0.005,
        import_batch_size=25,
    )
    app = create_app(settings)
    try:
        with TestClient(app) as client:
            api = AdminImportClient(http=client, token=ADMIN_TOKEN)
            upload = api.upload(workbook, filename="history_members_flat.xlsx")
            assert upload["layout"] == "flat"
            assert upload["source_sheets"] == ["历史会员"]
            assert [(sheet["name"], sheet["row_count"]) for sheet in upload["sheets"]] == [
                ("企业档案", 100),
                ("联系人", 260),
            ]
            preview = api.preview(upload["upload_id"])
            assert preview["layout"] == "flat"
            assert preview["preview"] == {
                "companies": {"rows": 100, "valid": 92, "invalid_credit_code": 5, "duplicate": 3},
                "contacts": {"rows": 260, "importable": 260, "missing_phone": 6, "skipped": 0},
                "error_rows": 8,
            }
            job = api.start_job(upload["upload_id"])
            final = poll_import_job(api.job_status, job["job_id"], max_attempts=60, interval_seconds=0.005)
            report = api.report(job["job_id"])
    finally:
        app.state.job_runner.shutdown(wait=False)

    assert final["status"] == "succeeded"
    assert final["progress"]["processed_rows"] == 360
    assert final["progress"]["processed_rows"] == final["progress"]["total_rows"]
    counts = report["counts"]
    assert counts["companies_imported"] == 92
    assert counts["companies_rejected"] == counts["error_rows"] == 8
    assert counts["contacts_imported"] == 260
    assert counts["contacts_missing_phone"] == 6
    assert report["layout"] == "flat"
    assert report["source_filename"] == "history_members_flat.xlsx"

    expected = {
        row["row"]: row["reason_code"]
        for row in manifest["company_expectations"]
        if row["status"] == "rejected"
    }
    assert {error["row"]: error["reason_code"] for error in report["errors"]} == expected
    assert [error["row"] for error in report["errors"]] == [11, 15, 37, 44, 71, 74, 86, 94]

    fields = {field["key"]: field for field in report["completeness"]["fields"]}
    assert fields["contact_phone"]["ratio"] == "0.976923"
    assert report["completeness"]["overall"]["ratio"] == "0.993243"
