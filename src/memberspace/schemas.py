"""Request bodies for the admin import API."""
from __future__ import annotations

from typing import Any

from pydantic import BaseModel, ConfigDict, Field


class PreviewRequest(BaseModel):
    upload_id: str = Field(min_length=1, max_length=64)
    mapping: dict[str, Any] | None = Field(
        default=None,
        description="字段映射；形如 {\"sheets\": {\"企业档案\": {\"company_name\": \"企业名称\"}}}，省略时用表头建议值",
    )
    sample_rows: int = Field(default=3, ge=0, le=20)


class JobCreateRequest(PreviewRequest):
    """Job creation. Deliberately has no timing options: the server never lets
    a client stretch an import. Slow jobs exist only as a Python-level test
    injection on the app factory: create_app(per_row_delay_seconds=...)."""

    model_config = ConfigDict(extra="forbid")
