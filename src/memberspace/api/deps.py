"""Shared FastAPI dependencies (settings, session, admin token)."""
from __future__ import annotations

import hmac
from collections.abc import Iterator

from fastapi import Header, HTTPException, Request, status
from sqlalchemy.orm import Session

from ..config import Settings


def get_settings(request: Request) -> Settings:
    return request.app.state.settings


def get_session(request: Request) -> Iterator[Session]:
    factory = request.app.state.session_factory
    session = factory()
    try:
        yield session
    finally:
        session.close()


def require_admin(
    request: Request,
    x_admin_token: str | None = Header(default=None, alias="X-Admin-Token"),
) -> None:
    settings: Settings = request.app.state.settings
    if settings.admin_token is None:
        # Fail closed: an unconfigured deployment must not expose admin routes.
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail={
                "code": "import_admin_token_missing",
                "message": "未配置管理令牌：请设置环境变量 IMPORT_ADMIN_TOKEN 后重启服务；未配置时 /admin/import/* 一律 503。",
            },
        )
    provided = x_admin_token or ""
    if not hmac.compare_digest(provided, settings.admin_token):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="缺少或错误的管理员令牌（请求头 X-Admin-Token）",
        )
