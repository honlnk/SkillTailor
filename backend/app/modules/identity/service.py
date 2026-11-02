"""身份服务：默认管理员初始化与用户维护（管理侧专用，无公开注册路径）。

- bootstrap_default_admin 只由初始化命令调用（`python -m app.modules.identity.bootstrap`，
  读 BOOTSTRAP_ADMIN_USERNAME/BOOTSTRAP_ADMIN_PASSWORD）：库中已有同名管理员即跳过，
  不改口令；未配置口令时生成一次性随机口令并要求首登重置——不写死任何可公开
  使用的默认口令。
- create_user 供管理 API（P03-03 接入会话鉴权）与初始化脚本调用，服务层强制
  actor 为管理员；初始口令无论代设还是生成都标记 must_reset_password。
- 用户名唯一冲突 → ConflictError；越权 → PermissionDeniedError。
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass

from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from app.infrastructure.errors import ConflictError, PermissionDeniedError, ValidationAppError
from app.modules.identity import models
from app.modules.identity.passwords import generate_password, hash_password, validate_password_strength


@dataclass(frozen=True)
class BootstrapResult:
    created: bool
    """已创建管理员的用户名。"""
    username: str
    """仅“生成随机口令”路径非 None：调用方一次性展示给运维，不落库、不写日志。"""
    generated_password: str | None
    user_id: str | None = None


def get_user_by_username(session: Session, username: str) -> models.User | None:
    return session.execute(
        select(models.User).where(models.User.username == username)
    ).scalar_one_or_none()


def bootstrap_default_admin(session: Session, *, username: str, password: str | None = None) -> BootstrapResult:
    """确保存在一个默认管理员；幂等，重复执行不重置已有口令。"""
    if not username or len(username) > 64:
        raise ValidationAppError("管理员用户名非法", detail="username must be 1..64 chars")
    existing = get_user_by_username(session, username)
    if existing is not None:
        return BootstrapResult(created=False, username=username, generated_password=None, user_id=existing.id)

    generated: str | None = None
    if password is None:
        password = generate_password()
        generated = password
    else:
        validate_password_strength(password)

    admin = models.User(
        id=uuid.uuid4().hex,
        username=username,
        display_name="默认管理员",
        role=models.ROLE_ADMIN,
        status=models.STATUS_ACTIVE,
        password_hash=hash_password(password),
        must_reset_password=generated is not None,
    )
    session.add(admin)
    session.commit()
    return BootstrapResult(created=True, username=username, generated_password=generated, user_id=admin.id)


def create_user(
    session: Session,
    *,
    actor_role: str,
    username: str,
    password: str | None,
    display_name: str | None = None,
    role: str = models.ROLE_USER,
    customer_ids: tuple[int, ...] | list[int] = (),
) -> tuple[models.User, str | None]:
    """管理员创建用户（普通用户或另一管理员）；返回 (用户, 生成的一次性口令或 None)。

    初始口令：password 为 None 时生成随机口令；两条路径都必须首登重置。
    """
    if actor_role != models.ROLE_ADMIN:
        raise PermissionDeniedError("仅管理员可创建用户")
    if role not in models.USER_ROLES:
        raise ValidationAppError(f"非法角色 {role}", detail=f"allowed={models.USER_ROLES}")
    if not username or len(username) > 64:
        raise ValidationAppError("用户名非法", detail="username must be 1..64 chars")
    if get_user_by_username(session, username) is not None:
        raise ConflictError(f"用户名已存在: {username}")

    generated: str | None = None
    if password is None:
        password = generate_password()
        generated = password
    else:
        validate_password_strength(password)

    user = models.User(
        id=uuid.uuid4().hex,
        username=username,
        display_name=display_name,
        role=role,
        status=models.STATUS_ACTIVE,
        password_hash=hash_password(password),
        must_reset_password=True,
    )
    session.add(user)
    session.flush()
    replace_customer_scope(session, user_id=user.id, customer_ids=customer_ids)
    session.commit()
    session.refresh(user)
    return user, generated


def replace_customer_scope(
    session: Session, *, user_id: str, customer_ids: tuple[int, ...] | list[int]
) -> list[int]:
    """整体替换用户客户白名单（幂等）；返回排序后的客户 id 列表。"""
    ids = sorted({int(c) for c in customer_ids})
    session.execute(
        delete(models.UserCustomerScope).where(models.UserCustomerScope.user_id == user_id)
    )
    for cid in ids:
        session.add(
            models.UserCustomerScope(id=uuid.uuid4().hex, user_id=user_id, customer_id=cid)
        )
    session.flush()
    return ids


def get_customer_scope(session: Session, user_id: str) -> list[int]:
    rows = session.execute(
        select(models.UserCustomerScope.customer_id)
        .where(models.UserCustomerScope.user_id == user_id)
        .order_by(models.UserCustomerScope.customer_id)
    ).scalars().all()
    return list(rows)
