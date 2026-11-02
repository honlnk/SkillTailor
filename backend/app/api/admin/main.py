"""管理端路由：P03-03 起全路由挂管理台访问控制，P03-04 起无凭据一律 401。

require_admin_access：管理台会话（用途+角色双校验）必需；用户端会话 Cookie
直接 401；变更操作同时做来源白名单（CSRF）校验。用户维护 API 见 users.py。
"""

from __future__ import annotations

from fastapi import APIRouter, Depends

from app.api.admin.tools import router as tools_router
from app.api.admin.users import router as users_router
from app.infrastructure.security import require_admin_access

router = APIRouter(dependencies=[Depends(require_admin_access)])
router.include_router(tools_router)
router.include_router(users_router)


@router.get("/ping")
async def ping() -> dict:
    return {"pong": True}
