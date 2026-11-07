"""身份数据模型：users、user_customer_scopes、auth_sessions。

规则：
- users 唯一用户名；role=admin/user；status=active/disabled（P03-05 停用）。
- 口令只存 argon2id 哈希，绝不存明文；must_reset_password 标记 bootstrap 生成口令
  与管理员代设初始口令，首登后清除（P03-02 凭据重置）。
- 数据授权（P01 A/B 客户范围）落 user_customer_scopes 表，P03-04 起从会话解析
  actor 时按 user_id 读取，替代 authorization 里的开发期 X-Debug-User 映射。
- auth_sessions 只存会话令牌的 sha256 哈希；purpose 区分用户端/管理台两套会话
  （P03-03），revoked_at+revoked_reason 支持退出、凭据重置与停用级联失效。
"""

from __future__ import annotations

import datetime as dt

from sqlalchemy import (
    text as sa_text,
    Boolean,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    String,
    UniqueConstraint,
    func,
)
from sqlalchemy.orm import Mapped, mapped_column

from app.infrastructure.db import Base

ROLE_ADMIN = "admin"
ROLE_USER = "user"
USER_ROLES = (ROLE_ADMIN, ROLE_USER)

STATUS_ACTIVE = "active"
STATUS_DISABLED = "disabled"
USER_STATUSES = (STATUS_ACTIVE, STATUS_DISABLED)

SESSION_PURPOSE_USER = "user"
SESSION_PURPOSE_ADMIN = "admin"
SESSION_PURPOSES = (SESSION_PURPOSE_USER, SESSION_PURPOSE_ADMIN)


class User(Base):
    __tablename__ = "users"

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    username: Mapped[str] = mapped_column(String(64), nullable=False)
    display_name: Mapped[str | None] = mapped_column(String(128), nullable=True)
    role: Mapped[str] = mapped_column(String(16), nullable=False, default=ROLE_USER)
    status: Mapped[str] = mapped_column(String(16), nullable=False, default=STATUS_ACTIVE)
    password_hash: Mapped[str] = mapped_column(String(255), nullable=False)
    password_updated_at: Mapped[dt.datetime] = mapped_column(DateTime, nullable=False, server_default=func.now())
    """bootstrap 生成口令/管理员代设初始口令为 True：首次登录后必须改密。"""
    must_reset_password: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    """持久化授权版本（P21/F1）：客户范围/账号状态变化在同一事务内递增。

    执行上下文与订单白名单缓存按此版本隔离，跨进程改权即时收敛；
    既有数据从初始版本 1 开始。
    """
    authorization_version: Mapped[int] = mapped_column(
        Integer, nullable=False, default=1, server_default=sa_text("1"))
    last_login_at: Mapped[dt.datetime | None] = mapped_column(DateTime, nullable=True)
    created_at: Mapped[dt.datetime] = mapped_column(DateTime, nullable=False, server_default=func.now())
    updated_at: Mapped[dt.datetime] = mapped_column(DateTime, nullable=False, server_default=func.now(), onupdate=func.now())

    __table_args__ = (
        UniqueConstraint("username", name="uq_users_username"),
    )


class UserCustomerScope(Base):
    """用户可见客户白名单（P01 授权范围的正式载体；order_details 经订单派生，不在此表）。"""

    __tablename__ = "user_customer_scopes"

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    user_id: Mapped[str] = mapped_column(String(36), ForeignKey("users.id"), nullable=False)
    customer_id: Mapped[int] = mapped_column(Integer, nullable=False)
    granted_at: Mapped[dt.datetime] = mapped_column(DateTime, nullable=False, server_default=func.now())

    __table_args__ = (
        UniqueConstraint("user_id", "customer_id", name="uq_user_customer_scope"),
        Index("ix_user_customer_scopes_user", "user_id"),
    )


class AuthSession(Base):
    __tablename__ = "auth_sessions"

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    """会话令牌 sha256 十六进制；原始令牌只下发客户端，不落库。"""
    token_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    user_id: Mapped[str] = mapped_column(String(36), ForeignKey("users.id"), nullable=False)
    """会话用途：user=用户端，admin=管理台；两套会话互不通用（P03-03）。"""
    purpose: Mapped[str] = mapped_column(String(16), nullable=False)
    created_at: Mapped[dt.datetime] = mapped_column(DateTime, nullable=False, server_default=func.now())
    expires_at: Mapped[dt.datetime] = mapped_column(DateTime, nullable=False)
    last_seen_at: Mapped[dt.datetime | None] = mapped_column(DateTime, nullable=True)
    revoked_at: Mapped[dt.datetime | None] = mapped_column(DateTime, nullable=True)
    """撤销原因：logout / credential_reset / account_disabled / admin_op。"""
    revoked_reason: Mapped[str | None] = mapped_column(String(64), nullable=True)

    __table_args__ = (
        UniqueConstraint("token_hash", name="uq_auth_sessions_token"),
        Index("ix_auth_sessions_user", "user_id"),
        Index("ix_auth_sessions_expires", "expires_at"),
    )
