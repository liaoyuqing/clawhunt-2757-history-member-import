"""Upload + field-mapping preview behaviour (AC1/AC2 negative paths)."""
from __future__ import annotations

from dataclasses import replace
from pathlib import Path

from fastapi.testclient import TestClient

from memberspace.main import create_app


def _upload(client, api, workbook_path):
    return api.upload(workbook_path, filename="history_members.xlsx")


def test_default_mapping_has_no_blocking_issues(client, api, admin_headers, workbook_path) -> None:
    upload = _upload(client, api, workbook_path)
    response = client.post(
        "/admin/import/previews", json={"upload_id": upload["upload_id"]}, headers=admin_headers
    )
    assert response.status_code == 200
    body = response.json()
    assert body["blocking_issue_count"] == 0
    assert body["issues"] == []
    assert body["preview"]["error_rows"] == 8
    for sheet, coverage in body["coverage"].items():
        assert coverage["missing"] == []


def test_missing_required_field_blocks_the_job(client, api, admin_headers, workbook_path) -> None:
    upload = _upload(client, api, workbook_path)
    mapping = {
        "企业档案": {"company_name": "企业名称", "industry_direction": "产业方向", "membership_tier": "会籍档位"},
        "联系人": {"contact_name": "联系人姓名", "credit_code": "统一社会信用代码"},
    }
    preview = client.post(
        "/admin/import/previews",
        json={"upload_id": upload["upload_id"], "mapping": mapping},
        headers=admin_headers,
    )
    assert preview.status_code == 200
    body = preview.json()
    assert body["blocking_issue_count"] >= 1
    codes = {issue["code"] for issue in body["issues"]}
    assert "required_field_unmapped" in codes
    assert body["preview"] is None

    job = client.post(
        "/admin/import/jobs",
        json={"upload_id": upload["upload_id"], "mapping": mapping},
        headers=admin_headers,
    )
    assert job.status_code == 422
    detail = job.json()["detail"]
    assert detail["message"]
    assert detail["issues"]


def test_unknown_field_and_column_are_reported(client, api, admin_headers, workbook_path) -> None:
    upload = _upload(client, api, workbook_path)
    mapping = {
        "企业档案": {
            "company_name": "企业名称",
            "credit_code": "统一社会信用代码",
            "industry_direction": "产业方向",
            "membership_tier": "会籍档位",
            "favourite_colour": "企业名称",
        },
        "联系人": {"contact_name": "联系人姓名", "credit_code": "不存在列"},
    }
    body = client.post(
        "/admin/import/previews",
        json={"upload_id": upload["upload_id"], "mapping": mapping},
        headers=admin_headers,
    ).json()
    codes = {issue["code"] for issue in body["issues"]}
    assert "unknown_field" in codes
    assert "column_missing" in codes
    assert body["blocking_issue_count"] == 1
    assert body["preview"] is None


def test_preview_limits_sample_rows(client, api, admin_headers, workbook_path) -> None:
    upload = _upload(client, api, workbook_path)
    too_many = client.post(
        "/admin/import/previews",
        json={"upload_id": upload["upload_id"], "sample_rows": 21},
        headers=admin_headers,
    )
    assert too_many.status_code == 422
    body = client.post(
        "/admin/import/previews",
        json={"upload_id": upload["upload_id"], "sample_rows": 0},
        headers=admin_headers,
    ).json()
    assert body["sample_rows"] == {"企业档案": [], "联系人": []}


def test_empty_and_corrupt_uploads_are_rejected(client, admin_headers) -> None:
    empty = client.post(
        "/admin/import/uploads",
        files={"file": ("empty.xlsx", b"", "application/octet-stream")},
        headers=admin_headers,
    )
    assert empty.status_code == 400
    assert "为空" in empty.json()["detail"]

    corrupt = client.post(
        "/admin/import/uploads",
        files={"file": ("broken.xlsx", b"not-an-excel-file", "application/octet-stream")},
        headers=admin_headers,
    )
    assert corrupt.status_code == 400
    assert "无法解析" in corrupt.json()["detail"]


def test_oversized_upload_is_rejected(settings, workbook_path) -> None:
    small = replace(settings, max_upload_bytes=1024)
    application = create_app(small)
    try:
        with TestClient(application) as client:
            response = client.post(
                "/admin/import/uploads",
                files={"file": ("big.xlsx", workbook_path.read_bytes(), "application/octet-stream")},
                headers={"X-Admin-Token": settings.admin_token},
            )
        assert response.status_code == 413
        assert "超出上限" in response.json()["detail"]
    finally:
        application.state.job_runner.shutdown(wait=False)


def test_slowdown_hook_requires_the_test_flag(settings, workbook_path, api, client, admin_headers) -> None:
    upload = _upload(client, api, workbook_path)
    guarded = replace(settings, allow_test_hooks=False)
    application = create_app(guarded)
    try:
        with TestClient(application) as other:
            other_upload = other.post(
                "/admin/import/uploads",
                files={"file": ("history_members.xlsx", workbook_path.read_bytes(), "application/octet-stream")},
                headers=admin_headers,
            ).json()
            response = other.post(
                "/admin/import/jobs",
                json={"upload_id": other_upload["upload_id"], "options": {"slowdown_ms_per_row": 5}},
                headers=admin_headers,
            )
        assert response.status_code == 400
        assert "IMPORT_ALLOW_TEST_HOOKS" in response.json()["detail"]
    finally:
        application.state.job_runner.shutdown(wait=False)
    assert upload["upload_id"]


def test_slowdown_bounds(api, client, admin_headers, workbook_path) -> None:
    upload = _upload(client, api, workbook_path)
    too_big = client.post(
        "/admin/import/jobs",
        json={"upload_id": upload["upload_id"], "options": {"slowdown_ms_per_row": 10_000}},
        headers=admin_headers,
    )
    assert too_big.status_code == 422
    assert "slowdown_ms_per_row" in too_big.json()["detail"]
