"""用户端路由：P03-03 起挂用户端会话守卫（仅用户端用途会话可访问）。"""

from __future__ import annotations

from fastapi import APIRouter, Depends

from app.api.user.conversations import router as conversations_router
from app.api.user.repository import router as repository_router
from app.api.user.runs import router as runs_router
from app.api.user.skills import router as skills_router
from app.infrastructure.security import require_user_session
from app.modules.identity import models

router = APIRouter()
router.include_router(conversations_router)
router.include_router(skills_router)
router.include_router(runs_router)
router.include_router(repository_router)


@router.get("/ping")
async def ping() -> dict:
    return {"pong": True}


@router.get("/me")
async def me(user: models.User = Depends(require_user_session)) -> dict:
    """用户端自识别：仅接受用户端用途会话（Cookie 优先，Bearer 兼容）。"""
    return {
        "user_id": user.id,
        "username": user.username,
        "display_name": user.display_name,
        "role": user.role,
        "must_reset_password": user.must_reset_password,
    }
