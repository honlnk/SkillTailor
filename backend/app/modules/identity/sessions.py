"""会话生命周期：登录、校验、退出、撤销。

规则：
- 令牌 secrets.token_urlsafe(32) 仅在登录响应出现一次；库中只存 sha256 哈希。
- 校验顺序（每次请求）：会话存在 → 未撤销 → 未过期 → purpose 匹配 → 账号 active。
  时间比较用 MySQL NOW()（与 P02 租约同一纪律，避免应用时钟偏差）。
- 登录失败不区分"用户不存在/口令错误"（统一 401 login_failed，并做一次哑哈希
  消耗等长时间）；停用账号 403 account_disabled。
- 凭据重置/停用的会话级联撤销见 service.change_own_password /
  service.admin_reset_password / revoke_user_sessions。
"""

from __future__ import annotations

import hashlib
import secrets
import uuid
from dataclasses import dataclass
from datetime import timedelta

from sqlalchemy import select, text, update
from sqlalchemy.orm import Session

from app.infrastructure.config import get_settings
from app.infrastructure.errors import PermissionDeniedError, UnauthorizedError
from app.modules.identity import models
from app.modules.identity.passwords import hash_password, verify_password

# 未知用户也做一次真实 argon2 验证，登录耗时与口令错误路径一致（导入期哈希一次）
_DUMMY_HASH = hash_password("timing-equalizer-dummy")


def select_now():
    """完整语句：SELECT NOW()（返回 MySQL 服务器时间，scalar_one 取值）。"""
    return text("SELECT NOW()")


def hash_token(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


@dataclass(frozen=True)
class LoginResult:
    token: str
    user_id: str
    username: str
    role: str
    must_reset_password: bool
    expires_at: object  # datetime（由 DB NOW() 推出）


def login(
    session: Session, *, username: str, password: str, purpose: str,
    ttl_hours: int | None = None,
) -> LoginResult:
    if purpose not in models.SESSION_PURPOSES:
        raise UnauthorizedError("会话用途非法", detail="session_purpose_invalid")
    user = session.execute(
        select(models.User).where(models.User.username == username)
    ).scalar_one_or_none()
    if user is None:
        verify_password(_DUMMY_HASH, password)
        raise UnauthorizedError("用户名或口令不正确", detail="login_failed")
    if not verify_password(user.password_hash, password):
        raise UnauthorizedError("用户名或口令不正确", detail="login_failed")
    if user.status != models.STATUS_ACTIVE:
        raise PermissionDeniedError("账号已停用", detail="account_disabled")
    if purpose == models.SESSION_PURPOSE_ADMIN and user.role != models.ROLE_ADMIN:
        # 管理台会话在入口即拒（普通账号不得持有 admin 用途会话；资源侧再有角色双保险）
        raise PermissionDeniedError("仅管理员可登录管理台", detail="admin_role_required")

    db_now = session.execute(select_now()).scalar_one()
    expires_at = db_now + timedelta(hours=get_settings().session_ttl_hours if ttl_hours is None else ttl_hours)
    token = secrets.token_urlsafe(32)
    session.add(models.AuthSession(
        id=uuid.uuid4().hex,
        token_hash=hash_token(token),
        user_id=user.id,
        purpose=purpose,
        expires_at=expires_at,
        last_seen_at=db_now,
    ))
    user.last_login_at = db_now
    session.commit()
    return LoginResult(
        token=token, user_id=user.id, username=user.username, role=user.role,
        must_reset_password=user.must_reset_password, expires_at=expires_at,
    )


def authenticate(session: Session, *, token: str, purpose: str | None) -> models.User:
    """校会话并返回用户；任何不满足都抛 401/403（detail 区分原因）。

    purpose=None 只验会话与账号本身（如 /me 自识别）；具体端点必须传用途
    （用户端 user / 管理台 admin）实现两会话域隔离。
    """
    row = session.execute(
        select(models.AuthSession, models.User)
        .join(models.User, models.AuthSession.user_id == models.User.id)
        .where(models.AuthSession.token_hash == hash_token(token))
    ).first()
    if row is None:
        raise UnauthorizedError("会话无效", detail="session_invalid")
    auth_session, user = row
    db_now = session.execute(select_now()).scalar_one()
    if auth_session.revoked_at is not None:
        raise UnauthorizedError("会话已失效", detail="session_revoked")
    if auth_session.expires_at <= db_now:
        raise UnauthorizedError("会话已过期", detail="session_expired")
    if purpose is not None and auth_session.purpose != purpose:
        raise UnauthorizedError("会话用途不匹配", detail="session_purpose_mismatch")
    if user.status != models.STATUS_ACTIVE:
        raise PermissionDeniedError("账号已停用", detail="account_disabled")
    session.execute(
        update(models.AuthSession)
        .where(models.AuthSession.id == auth_session.id)
        .values(last_seen_at=db_now)
    )
    session.commit()
    return user


def logout(session: Session, *, token: str) -> bool:
    """撤销当前会话；幂等（已撤销/不存在返回 False）。"""
    db_now = session.execute(select_now()).scalar_one()
    res = session.execute(
        update(models.AuthSession)
        .where(
            models.AuthSession.token_hash == hash_token(token),
            models.AuthSession.revoked_at.is_(None),
        )
        .values(revoked_at=db_now, revoked_reason="logout")
    )
    session.commit()
    return res.rowcount == 1


def revoke_user_sessions(
    session: Session, *, user_id: str, reason: str,
    except_session_id: str | None = None,
) -> int:
    """撤销该用户全部有效会话（凭据重置/停用/管理员操作）；返回撤销数。"""
    db_now = session.execute(select_now()).scalar_one()
    stmt = (
        update(models.AuthSession)
        .where(
            models.AuthSession.user_id == user_id,
            models.AuthSession.revoked_at.is_(None),
        )
        .values(revoked_at=db_now, revoked_reason=reason[:64])
    )
    if except_session_id is not None:
        stmt = stmt.where(models.AuthSession.id != except_session_id)
    res = session.execute(stmt)
    session.commit()
    return res.rowcount
