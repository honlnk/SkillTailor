"""管理端路由占位：P03 前仅提供契约一致的最小实现。"""

from __future__ import annotations

from fastapi import APIRouter

router = APIRouter()


@router.get("/ping")
async def ping() -> dict:
    return {"pong": True}
