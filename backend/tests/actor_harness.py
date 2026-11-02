"""P03-04 测试身份迁移公用件。

P01/P02 验收脚本的 user-a/user-b 静态测试身份，自 P03-04 起替换为 identity
服务创建的真实用户：客户范围与原映射一致（A=1,3,4,27 含订单 30 锚点；B=6,7,8），
授权解析走 user_customer_scopes 身份表（get_actor_scope）。管理台 HTTP 调用
使用真实管理员会话（Bearer），X-Debug-User 调试头已移除。
"""

from __future__ import annotations

import sys
from pathlib import Path

BACKEND = Path(__file__).resolve().parents[1]
if str(BACKEND) not in sys.path:
    sys.path.insert(0, str(BACKEND))

from sqlalchemy import delete, select  # noqa: E402

from app.infrastructure.db import get_session_factory  # noqa: E402
from app.modules.identity import models, service, sessions  # noqa: E402

A_CUSTOMERS = (1, 3, 4, 27)  # Company A/C/D + Company AA（订单 30、57）
B_CUSTOMERS = (6, 7, 8)  # Company F/G/H

ACTOR_PASSWORD = "actor-pass-123456"


def _drop_by_prefix(prefix: str) -> None:
    session = get_session_factory()()
    try:
        ids = list(
            session.execute(
                select(models.User.id).where(models.User.username.like(f"{prefix}%"))
            ).scalars()
        )
        if ids:
            session.execute(delete(models.AuthSession).where(models.AuthSession.user_id.in_(ids)))
            session.execute(
                delete(models.UserCustomerScope).where(models.UserCustomerScope.user_id.in_(ids))
            )
            session.execute(delete(models.User).where(models.User.id.in_(ids)))
        session.commit()
    finally:
        session.close()


def ensure_actor_pair(prefix: str):
    """创建真实用户 A/B（范围与 P01 静态映射一致）；返回 (id_a, id_b, cleanup)。

    幂等：先清理同前缀残留再创建，脚本重跑不冲突。
    """
    _drop_by_prefix(prefix)
    session = get_session_factory()()
    try:
        user_a, _ = service.create_user(
            session, actor_role=models.ROLE_ADMIN, username=f"{prefix}-actor-a",
            password=ACTOR_PASSWORD, customer_ids=A_CUSTOMERS,
        )
        user_b, _ = service.create_user(
            session, actor_role=models.ROLE_ADMIN, username=f"{prefix}-actor-b",
            password=ACTOR_PASSWORD, customer_ids=B_CUSTOMERS,
        )
        return user_a.id, user_b.id, lambda: _drop_by_prefix(prefix)
    finally:
        session.close()


def ensure_admin(prefix: str):
    """创建真实管理员并开管理台会话；返回 (admin_headers, cleanup)。

    admin_headers 携带 Authorization: Bearer（无 Cookie，纯 API 客户端形态，
    不触发来源检查）。
    """
    _drop_by_prefix(prefix)
    session = get_session_factory()()
    try:
        admin, _ = service.create_user(
            session, actor_role=models.ROLE_ADMIN, username=f"{prefix}-admin",
            password="admin-pass-123456", role=models.ROLE_ADMIN,
        )
        token = sessions.login(
            session, username=admin.username, password="admin-pass-123456",
            purpose=models.SESSION_PURPOSE_ADMIN,
        ).token
        return {"Authorization": f"Bearer {token}"}, lambda: _drop_by_prefix(prefix)
    finally:
        session.close()
