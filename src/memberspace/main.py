"""ASGI app factory for the member-import E2E fixture.

Run with ``uvicorn --factory memberspace.main:create_app``; tests call
``create_app(Settings(...))`` directly so every case gets an isolated SQLite
file and storage directory.
"""
from __future__ import annotations

from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse

from .api import admin_import
from .config import Settings
from .db import build_engine, build_session_factory
from .integrations.s2_imp import LocalJobStatusSource
from .models import Base
from .services.job_runner import ImportJobRunner


def create_app(settings: Settings | None = None, *, per_row_delay_seconds: float = 0.0) -> FastAPI:
    """Build the app.

    ``per_row_delay_seconds`` is a test-only injection: it slows the background
    importer so the polling budget can be exercised. It is a Python argument, not
    an HTTP field, so no client can influence server-side job duration.
    """
    settings = settings or Settings.from_env()
    settings.ensure_dirs()

    engine = build_engine(settings.database_url)
    Base.metadata.create_all(engine)
    session_factory = build_session_factory(engine)
    runner = ImportJobRunner(session_factory, settings, per_row_delay_seconds=per_row_delay_seconds)

    @asynccontextmanager
    async def lifespan(_app: FastAPI):
        yield
        runner.shutdown(wait=False)

    app = FastAPI(
        title="Member-space import fixture",
        version="1.0.0",
        description="历史会员批量导入与核对报告的端到端夹具（全部数据为虚构）",
        lifespan=lifespan,
    )
    app.state.settings = settings
    app.state.engine = engine
    app.state.session_factory = session_factory
    app.state.status_source = LocalJobStatusSource(session_factory)
    app.state.job_runner = runner

    app.include_router(admin_import.router)

    @app.middleware("http")
    async def _admin_auth_gate(request: Request, call_next):
        """Fail closed before the body is read when no admin token is configured."""
        if settings.admin_token is None and request.url.path.startswith("/admin/import"):
            return JSONResponse(
                status_code=503,
                content={
                    "detail": {
                        "code": "import_admin_token_missing",
                        "message": "未配置管理令牌：请设置环境变量 IMPORT_ADMIN_TOKEN 后重启服务；未配置时 /admin/import/* 一律 503，且不读取请求体。",
                    }
                },
            )
        return await call_next(request)

    @app.get("/healthz", tags=["ops"])
    def healthz() -> dict:
        return {
            "status": "ok",
            "admin_auth": "configured" if settings.admin_token else "unconfigured",
            "poll": {
                "max_attempts": settings.poll_max_attempts,
                "interval_seconds": settings.poll_interval_seconds,
            },
        }

    return app
