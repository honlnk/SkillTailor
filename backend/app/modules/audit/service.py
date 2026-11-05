"""管理操作审计服务（P09-07）：record 独立事务落行、list_logs 查询。

- record：在业务事务之外独立提交——成功与业务失败（AppError 家族）都
  留行；审计写失败只记服务器日志，绝不影响业务操作结果或吞掉原错误；
- 失败口径：可预期的 4xx 业务错误（校验/冲突/未找到/权限）；未捕获异常
  （500）不落审计（此时数据库多半同样不可用，走服务器日志）；
- detail 只放必要事实（编号/开关/计数/原因摘要），不落口令、密钥或
  明文 Key——生成口令只记 password_generated 布尔值。
"""

from __future__ import annotations

import json
import logging
import uuid

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.infrastructure.db import session_scope
from app.infrastructure.errors import AppError
from app.modules.audit import models
from app.modules.identity import models as identity_models

logger = logging.getLogger(__name__)


def record(
    *,
    actor: identity_models.User,
    action: str,
    target_type: str,
    target_id: str,
    ok: bool,
    target_label: str | None = None,
    error: AppError | None = None,
    detail: dict | None = None,
) -> None:
    """独立事务写一条审计行（P09-07）。失败只记日志，不影响业务结果。"""
    payload = dict(detail or {})
    if error is not None:
        payload["error"] = str(error)
    row = models.AdminAuditLog(
        id=uuid.uuid4().hex,
        actor_user_id=actor.id,
        actor_username=actor.username,
        action=action,
        target_type=target_type,
        target_id=target_id or "",
        target_label=(target_label or None),
        ok=ok,
        error_code=(error.code if error is not None else None),
        detail=json.dumps(payload, ensure_ascii=False) if payload else None,
    )
    try:
        with session_scope() as session:
            session.add(row)
    except Exception:
        logger.exception(
            "审计写入失败：action=%s target=%s:%s", action, target_type, target_id)


def list_logs(
    session: Session,
    *,
    action: str | None = None,
    target_type: str | None = None,
    ok: bool | None = None,
    limit: int = 100,
) -> list[dict]:
    """审计查询（新在前）：按动作/对象类型/结果过滤。"""
    stmt = select(models.AdminAuditLog)
    if action:
        stmt = stmt.where(models.AdminAuditLog.action == action)
    if target_type:
        stmt = stmt.where(models.AdminAuditLog.target_type == target_type)
    if ok is not None:
        stmt = stmt.where(models.AdminAuditLog.ok.is_(ok))
    rows = session.execute(
        stmt.order_by(models.AdminAuditLog.created_at.desc(),
                      models.AdminAuditLog.id.desc())
        .limit(max(1, min(limit, 200)))).scalars().all()
    return [_view(row) for row in rows]


def _view(row: models.AdminAuditLog) -> dict:
    detail: dict | None = None
    if row.detail:
        try:
            detail = json.loads(row.detail)
        except ValueError:
            detail = None
    return {
        "log_id": row.id,
        "created_at": row.created_at.isoformat() if row.created_at else None,
        "actor_user_id": row.actor_user_id,
        "actor_username": row.actor_username,
        "action": row.action,
        "target_type": row.target_type,
        "target_id": row.target_id,
        "target_label": row.target_label,
        "ok": row.ok,
        "error_code": row.error_code,
        "detail": detail,
    }
