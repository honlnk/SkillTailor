"""用户端路由：P03-03 起挂用户端会话守卫（仅用户端用途会话可访问）。

P28/F1：全部业务写接口（会话、答案、停止、技能、安装、升级、上传）统一
接入 Cookie 写请求来源检查——携带会话 Cookie 的变更操作必须通过来源白名单
（csrf_origin_rejected）；Bearer（无 Cookie）与安全读方法不受影响。
"""

from __future__ import annotations

from fastapi import APIRouter, Depends

from app.api.user.conversations import router as conversations_router
from app.api.user.repository import router as repository_router
from app.api.user.runs import router as runs_router
from app.api.user.skills import router as skills_router
from app.infrastructure.security import enforce_mutation_origin, require_user_session
from app.modules.identity import models

router = APIRouter(dependencies=[Depends(enforce_mutation_origin)])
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
