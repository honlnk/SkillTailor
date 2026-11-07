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

from app.infrastructure.errors import (
    ConflictError,
    NotFoundError,
    PermissionDeniedError,
    ValidationAppError,
)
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


def _bump_authorization_version(session: Session, user_id: str) -> None:
    """同一事务内递增授权版本（P21/F1）。

    客户范围与账号状态变化必须调用；角色当前仅创建时设定，若未来引入
    角色变更路径同样必须调用——订单白名单缓存按版本隔离，漏调即跨进程
    沿用旧范围。
    """
    from sqlalchemy import update

    session.execute(
        update(models.User)
        .where(models.User.id == user_id)
        .values(authorization_version=models.User.authorization_version + 1)
    )


def replace_customer_scope(
    session: Session, *, user_id: str, customer_ids: tuple[int, ...] | list[int]
) -> list[int]:
    """整体替换用户客户白名单（幂等）；返回排序后的客户 id 列表。

    替换后同步失效授权层的订单白名单缓存（P03-04）。
    """
    from app.modules.tools.authorization import invalidate_actor_cache

    ids = sorted({int(c) for c in customer_ids})
    previous = set(session.execute(
        select(models.UserCustomerScope.customer_id)
        .where(models.UserCustomerScope.user_id == user_id)
    ).scalars())
    session.execute(
        delete(models.UserCustomerScope).where(models.UserCustomerScope.user_id == user_id)
    )
    for cid in ids:
        session.add(
            models.UserCustomerScope(id=uuid.uuid4().hex, user_id=user_id, customer_id=cid)
        )
    session.flush()
    if previous and previous != set(ids):
        # 同一事务递增，跨进程由版本号收敛。首次授予（∅→非空）与同集幂等
        # 重放不递增：授权状态未变化，且空范围从未产生可缓存的执行上下文。
        _bump_authorization_version(session, user_id)
    invalidate_actor_cache(user_id)  # 本进程内存优化；跨进程由版本号收敛
    return ids


def get_customer_scope(session: Session, user_id: str) -> list[int]:
    rows = session.execute(
        select(models.UserCustomerScope.customer_id)
        .where(models.UserCustomerScope.user_id == user_id)
        .order_by(models.UserCustomerScope.customer_id)
    ).scalars().all()
    return list(rows)


def set_user_status(
    session: Session,
    *,
    actor_user_id: str,
    actor_role: str,
    target_user_id: str,
    status: str,
) -> tuple[models.User, int]:
    """管理员启停账号（P03-05）；返回 (用户, 本次撤销的会话数)。

    停用即撤销该用户全部会话（reason=account_disabled——不能借旧会话继续操作）
    并失效授权层缓存（ActorScope 解析与订单白名单立即 fail-closed）；
    重新启用只翻状态，会话需重新登录建立。重复设置同一状态幂等（撤销数为 0）。
    不允许停用自己：管理台会话随停用被撤销，自停将造成管理台自锁。
    """
    from sqlalchemy import update

    from app.modules.identity import sessions as identity_sessions
    from app.modules.tools.authorization import invalidate_actor_cache

    if actor_role != models.ROLE_ADMIN:
        raise PermissionDeniedError("仅管理员可启停账号")
    if status not in models.USER_STATUSES:
        raise ValidationAppError(f"非法状态 {status}", detail=f"allowed={models.USER_STATUSES}")
    if status == models.STATUS_DISABLED and target_user_id == actor_user_id:
        raise ConflictError("不能停用自己的账号", detail="self_disable_forbidden")

    user = session.execute(
        select(models.User)
        .where(models.User.id == target_user_id)
        .with_for_update()
        # 身份映射里的旧对象属性可能是过期值（expire_on_commit=False 不刷新），
        # 不刷新会把状态翻转误判成幂等无操作——停用侧读到旧 active 值尤其危险
        .execution_options(populate_existing=True)
    ).scalar_one_or_none()
    if user is None:
        raise NotFoundError("用户不存在", detail="user_not_found")

    revoked = 0
    if user.status != status:
        # 显式列 UPDATE（与 change_own_password 同一写侧纪律）；updated_at 由列级 onupdate 补
        session.execute(
            update(models.User)
            .where(models.User.id == target_user_id)
            .values(status=status)
        )
        _bump_authorization_version(session, target_user_id)
        if status == models.STATUS_DISABLED:
            # revoke_user_sessions 内部提交：状态翻转与会话撤销同一原子事务
            revoked = identity_sessions.revoke_user_sessions(
                session, user_id=target_user_id, reason="account_disabled"
            )
        else:
            session.commit()
        invalidate_actor_cache(target_user_id)
    session.refresh(user)
    return user, revoked


def change_own_password(
    session: Session, *, user_id: str, old_password: str, new_password: str,
    current_token: str | None = None,
) -> None:
    """本人改密：校验原口令 → 置新哈希、清除 must_reset → 撤销其他全部会话。

    当前会话（current_token 对应）保留，其余一律撤销（reason=credential_reset）；
    旧口令错误统一 401，不泄露账号状态。
    """
    from sqlalchemy import update

    from app.modules.identity import sessions as identity_sessions
    from app.modules.identity.passwords import verify_password
    from app.infrastructure.errors import UnauthorizedError

    user = session.execute(
        select(models.User).where(models.User.id == user_id).with_for_update()
    ).scalar_one()
    if not verify_password(user.password_hash, old_password):
        raise UnauthorizedError("原口令不正确", detail="old_password_mismatch")

    keep_session_id: str | None = None
    if current_token is not None:
        keep_session_id = session.execute(
            select(models.AuthSession.id).where(
                models.AuthSession.token_hash == identity_sessions.hash_token(current_token)
            )
        ).scalar_one_or_none()

    # 显式列 UPDATE：身份映射里的旧对象可能已是同值（不产生脏标记），不能依赖
    # ORM 属性赋值把 must_reset_password 写进 UPDATE（与 P02 读回教训同源）
    db_now = session.execute(identity_sessions.select_now()).scalar_one()
    session.execute(
        update(models.User)
        .where(models.User.id == user_id)
        .values(
            password_hash=hash_password(new_password),
            must_reset_password=False,
            password_updated_at=db_now,
        )
    )
    identity_sessions.revoke_user_sessions(
        session, user_id=user_id, reason="credential_reset", except_session_id=keep_session_id
    )


def admin_reset_password(
    session: Session, *, actor_role: str, user_id: str, new_password: str | None = None,
) -> tuple[models.User, str | None]:
    """管理员重置用户口令：撤销该用户全部会话（含当前），标记必须首登重置。

    未提供新口令时生成一次性口令（仅返回值出现一次）。
    """
    from app.modules.identity import sessions as identity_sessions

    if actor_role != models.ROLE_ADMIN:
        raise PermissionDeniedError("仅管理员可重置口令")
    from sqlalchemy import update

    user = session.execute(
        select(models.User).where(models.User.id == user_id).with_for_update()
    ).scalar_one()
    generated: str | None = None
    if new_password is None:
        new_password = generate_password()
        generated = new_password
    else:
        validate_password_strength(new_password)
    # 同 change_own_password：显式列 UPDATE，避免身份映射同值赋值漏写
    session.execute(
        update(models.User)
        .where(models.User.id == user_id)
        .values(
            password_hash=hash_password(new_password),
            must_reset_password=True,
            password_updated_at=session.execute(identity_sessions.select_now()).scalar_one(),
        )
    )
    identity_sessions.revoke_user_sessions(session, user_id=user_id, reason="credential_reset")
    session.commit()
    session.refresh(user)
    return user, generated
