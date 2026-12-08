"""Small client for the admin import API (used by tests and the evidence run)."""
from __future__ import annotations

from pathlib import Path

import httpx

from .polling import poll_import_job


class AdminImportClient:
    """Thin wrapper that keeps auth headers and the polling contract in one place."""

    def __init__(
        self,
        http: httpx.Client | None = None,
        *,
        base_url: str | None = None,
        token: str | None = None,
        timeout: float = 60.0,
    ) -> None:
        if http is None:
            if base_url is None:
                raise ValueError("需要传入 http 客户端或 base_url")
            http = httpx.Client(base_url=base_url, timeout=timeout)
        self._http = http
        self._token = token

    def _headers(self) -> dict[str, str]:
        return {"X-Admin-Token": self._token} if self._token else {}

    def upload(self, path: Path | str, filename: str | None = None) -> dict:
        file_path = Path(path)
        files = {
            "file": (
                filename or file_path.name,
                file_path.read_bytes(),
                "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
            )
        }
        response = self._http.post("/admin/import/uploads", files=files, headers=self._headers())
        response.raise_for_status()
        return response.json()

    def preview(self, upload_id: str, mapping: dict | None = None, sample_rows: int = 3) -> dict:
        body: dict = {"upload_id": upload_id, "sample_rows": sample_rows}
        if mapping is not None:
            body["mapping"] = mapping
        response = self._http.post("/admin/import/previews", json=body, headers=self._headers())
        response.raise_for_status()
        return response.json()

    def start_job(self, upload_id: str, mapping: dict | None = None, options: dict | None = None) -> dict:
        body: dict = {"upload_id": upload_id}
        if mapping is not None:
            body["mapping"] = mapping
        if options is not None:
            body["options"] = options
        response = self._http.post("/admin/import/jobs", json=body, headers=self._headers())
        response.raise_for_status()
        return response.json()

    def job_status(self, job_id: str) -> dict:
        response = self._http.get(f"/admin/import/jobs/{job_id}", headers=self._headers())
        response.raise_for_status()
        return response.json()

    def report(self, job_id: str, fmt: str = "json") -> dict | str:
        response = self._http.get(
            f"/admin/import/jobs/{job_id}/report", params={"format": fmt}, headers=self._headers()
        )
        response.raise_for_status()
        return response.text if fmt == "csv" else response.json()

    def wait_for_job(self, job_id: str, *, max_attempts: int | None = None, interval_seconds: float | None = None) -> dict:
        return poll_import_job(
            self.job_status,
            job_id,
            max_attempts=max_attempts,
            interval_seconds=interval_seconds,
        )

    def close(self) -> None:
        self._http.close()
