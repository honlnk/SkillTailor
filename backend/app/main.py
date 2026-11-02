"""应用工厂：API 进程与 Worker 进程共用模块导入路径。"""

from __future__ import annotations

import uuid
from contextlib import asynccontextmanager

from fastapi import FastAPI

from app.infrastructure.config import get_settings
from app.infrastructure.errors import register_exception_handlers
from app.infrastructure.logging import configure_logging, get_logger

logger = get_logger(__name__)


def create_app(*, process: str = "api") -> FastAPI:
    """构建 FastAPI 应用。

    process="api" 挂载用户端与管理端路由；Worker 进程只导入服务层，
    不需要 HTTP 入口（Worker 通过独立启动脚本运行）。
    """
    configure_logging()
    settings = get_settings()

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        logger.info("process_start", process=process, env=settings.env)
        yield
        logger.info("process_stop", process=process)

    app = FastAPI(
        title="Agent 平台 API",
        version="0.1.0",
        lifespan=lifespan,
        # 生产由反代提供对外入口；文档仅限内部调试
        docs_url="/api/docs",
        openapi_url="/api/openapi.json",
    )

    @app.middleware("http")
    async def request_context(request, call_next):
        request.state.request_id = uuid.uuid4().hex[:16]
        response = await call_next(request)
        response.headers["X-Request-Id"] = request.state.request_id
        return response

    register_exception_handlers(app)

    if process == "api":
        from app.api.user.main import router as user_router
        from app.api.admin.main import router as admin_router
        from app.api.meta import router as meta_router
        from app.api.auth import router as auth_router

        app.include_router(auth_router, prefix="/api")
        app.include_router(meta_router, prefix="/api")
        app.include_router(user_router, prefix="/api/user")
        app.include_router(admin_router, prefix="/api/admin")

    return app
