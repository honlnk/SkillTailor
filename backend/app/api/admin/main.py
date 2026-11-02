"""管理端路由：P03-03 起全路由挂管理台访问控制。

require_admin_access：管理台会话（用途+角色双校验）优先；开发环境保留
X-Debug-User 调试回退（P02 既有测试依赖，P03-04 替换为正式执行上下文）；
非开发环境无会话一律 401。变更操作同时做来源白名单（CSRF）校验。
"""

from __future__ import annotations

from fastapi import APIRouter, Depends

from app.api.admin.tools import router as tools_router
from app.infrastructure.security import require_admin_access

router = APIRouter(dependencies=[Depends(require_admin_access)])
router.include_router(tools_router)


@router.get("/ping")
async def ping() -> dict:
    return {"pong": True}
