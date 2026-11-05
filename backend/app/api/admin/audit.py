"""管理端审计日志查询 API（P09-07）：只读，无写端点。

审计行由各管理端写端点经 app.modules.audit.service.record 落库（成功
与业务失败同样留行）；此处提供新在前的过滤查询（动作/对象类型/结果）。
守卫与其他管理端点一致（管理台会话 + 管理员角色）。
"""

from __future__ import annotations

from fastapi import APIRouter, Depends

from app.infrastructure.db import session_scope
from app.infrastructure.security import require_admin_session
from app.modules.audit import service as audit_service
from app.modules.identity import models

router = APIRouter()


@router.get("/audit-logs")
async def list_audit_logs(
    action: str | None = None,
    target_type: str | None = None,
    ok: bool | None = None,
    limit: int = 100,
    admin: models.User = Depends(require_admin_session),
) -> dict:
    """管理端写操作审计（新在前）：按动作/对象类型/结果过滤。"""
    with session_scope() as session:
        return {"logs": audit_service.list_logs(
            session, action=action or None, target_type=target_type or None,
            ok=ok, limit=limit)}
