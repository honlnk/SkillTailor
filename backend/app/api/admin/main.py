"""管理端路由占位：P03 前仅提供契约一致的最小实现。"""

from __future__ import annotations

from fastapi import APIRouter

from app.api.admin.tools import router as tools_router

router = APIRouter()
router.include_router(tools_router)


@router.get("/ping")
async def ping() -> dict:
    return {"pong": True}
