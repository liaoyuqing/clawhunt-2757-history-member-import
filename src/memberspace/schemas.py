"""Request bodies for the admin import API."""
from __future__ import annotations

from typing import Any

from pydantic import BaseModel, Field


class PreviewRequest(BaseModel):
    upload_id: str = Field(min_length=1, max_length=64)
    mapping: dict[str, Any] | None = Field(
        default=None,
        description="字段映射；形如 {\"sheets\": {\"企业档案\": {\"company_name\": \"企业名称\"}}}，省略时用表头建议值",
    )
    sample_rows: int = Field(default=3, ge=0, le=20)


class JobCreateRequest(PreviewRequest):
    options: dict[str, Any] | None = Field(default=None, description="导入选项；slowdown_ms_per_row 仅在测试钩子开启时生效")
