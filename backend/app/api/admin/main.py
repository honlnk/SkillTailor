"""管理端路由：P03-03 起全路由挂管理台访问控制，P03-04 起无凭据一律 401。

require_admin_access：管理台会话（用途+角色双校验）必需；用户端会话 Cookie
直接 401；变更操作同时做来源白名单（CSRF）校验。用户维护 API 见 users.py。
P03-06 增加 /api/admin/me：管理台前端刷新后的路由状态恢复入口（用途正确，
不受用户端 Cookie 并存影响）。
"""

from __future__ import annotations

from fastapi import APIRouter, Depends

from app.api.admin.audit import router as audit_router
from app.api.admin.providers import router as providers_router
from app.api.admin.repository import router as repository_router
from app.api.admin.tools import router as tools_router
from app.api.admin.usage import router as usage_router
from app.api.admin.users import router as users_router
from app.infrastructure.security import require_admin_access, require_admin_session
from app.modules.identity import models

router = APIRouter(dependencies=[Depends(require_admin_access)])
router.include_router(tools_router)
router.include_router(users_router)
router.include_router(providers_router)
router.include_router(usage_router)
router.include_router(repository_router)
router.include_router(audit_router)


@router.get("/ping")
async def ping() -> dict:
    return {"pong": True}


@router.get("/me")
async def me(user: models.User = Depends(require_admin_session)) -> dict:
    """管理台自识别：仅接受管理台用途会话 + 管理员角色（与 /api/user/me 对称）。"""
    return {
        "user_id": user.id,
        "username": user.username,
        "display_name": user.display_name,
        "role": user.role,
        "must_reset_password": user.must_reset_password,
    }

