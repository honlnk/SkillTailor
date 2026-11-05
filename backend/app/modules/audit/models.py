"""管理操作审计数据模型：admin_audit_log（P09-07）。

审计行只追加不更新（append-only 事实行）；detail 仅记录必要事实
（编号/开关/计数/失败原因），不落口令、密钥或明文 Key。
"""

from __future__ import annotations

import datetime as dt

from sqlalchemy import (
    Boolean,
    DateTime,
    Index,
    String,
    Text,
    func,
)
from sqlalchemy.orm import Mapped, mapped_column

from app.infrastructure.db import Base


class AdminAuditLog(Base):
    """一条管理端写操作记录（P09-07）：成功与业务失败（AppError）同样落行。"""

    __tablename__ = "admin_audit_log"
    __table_args__ = (
        Index("ix_admin_audit_created", "created_at"),
        Index("ix_admin_audit_action", "action"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    created_at: Mapped[dt.datetime] = mapped_column(
        DateTime(), server_default=func.now(), nullable=False)
    """操作者 id。不设外键——审计行独立存续，不随用户生命周期受限；
    用户名另作快照（展示不依赖关联查询，改名不丢追溯）。"""
    actor_user_id: Mapped[str | None] = mapped_column(
        String(36), nullable=True)
    actor_username: Mapped[str] = mapped_column(String(64), nullable=False)
    """动作标识：provider.create / provider.config_revision /
    provider.price_revision / provider.switch / user.create / user.scopes /
    user.status / user.reset_password / repository.version_status /
    repository.recommended_set / repository.recommended_clear。"""
    action: Mapped[str] = mapped_column(String(64), nullable=False)
    """对象类型：provider / user / repository_skill / repository_version。"""
    target_type: Mapped[str] = mapped_column(String(32), nullable=False)
    """对象 id；失败请求可能只有请求入参（如修订 id），允许为空串。"""
    target_id: Mapped[str] = mapped_column(String(64), nullable=False)
    """对象人类可读名（如「技能名 #2（v2.0-demo）」）；失败时可能未知。"""
    target_label: Mapped[str | None] = mapped_column(String(255), nullable=True)
    ok: Mapped[bool] = mapped_column(Boolean(), nullable=False)
    """失败代码（AppError.code，如 conflict/validation_failed/not_found）。"""
    error_code: Mapped[str | None] = mapped_column(String(64), nullable=True)
    """必要事实（JSON 对象文本）；不含口令、密钥或明文 Key。"""
    detail: Mapped[str | None] = mapped_column(Text, nullable=True)
