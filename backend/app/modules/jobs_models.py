"""调度模型：jobs 与 task_notifications。

规则（架构文档“数据模型与版本”）：
- jobs 幂等创建（idempotency_key 唯一），租约领取，每次领取 ownership+1。
- 旧 Worker 的写入带所有权条件更新，不能覆盖新 Worker 状态。
- task_notifications 可重放：完成通知重复消费不重复推进。
"""

from __future__ import annotations

import datetime as dt

from sqlalchemy import (
    DECIMAL,
    Boolean,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
    func,
)
from sqlalchemy.orm import Mapped, mapped_column

from app.infrastructure.db import Base

# 注册 jobs.run_id 外键指向的 runs 等目标表（导入即加入同一 Base 元数据）
from app.modules import runtime_models  # noqa: E402,F401


class Job(Base):
    __tablename__ = "jobs"

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    """任务类型：advance_conversation / resume_run / advance_run / notify_parent。"""
    kind: Mapped[str] = mapped_column(String(64), nullable=False)
    """任务负载 JSON：任务 ID、运行 ID、答案等。"""
    payload: Mapped[dict] = mapped_column(Text, nullable=False)
    status: Mapped[str] = mapped_column(String(32), nullable=False, default="queued")
    """状态机：queued/running/waiting_user/succeeded/failed/cancelled 之外的调度态：
    claimable（可被领取）、claimed（已被领取）、done 等。首版沿用六种对外状态，
    调度细节用 claimed_by/lease 字段表达。"""
    run_id: Mapped[str | None] = mapped_column(String(36), ForeignKey("runs.id"), nullable=True)
    task_id: Mapped[str | None] = mapped_column(String(36), nullable=True)
    """幂等键：同键重复创建只保留一个任务。"""
    idempotency_key: Mapped[str | None] = mapped_column(String(191), nullable=True)
    """当前持有者标识（Worker 实例 ID）。"""
    claimed_by: Mapped[str | None] = mapped_column(String(64), nullable=True)
    """所有权标识：每次领取递增；旧 Worker 用它做条件更新。"""
    ownership: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    lease_expires_at: Mapped[dt.datetime | None] = mapped_column(DateTime, nullable=True)
    attempt: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    max_attempts: Mapped[int] = mapped_column(Integer, nullable=False, default=3)
    last_error: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[dt.datetime] = mapped_column(DateTime, nullable=False, server_default=func.now())
    updated_at: Mapped[dt.datetime] = mapped_column(DateTime, nullable=False, server_default=func.now(), onupdate=func.now())

    __table_args__ = (
        UniqueConstraint("idempotency_key", name="uq_jobs_idempotency"),
        Index("ix_jobs_status_lease", "status", "lease_expires_at"),
    )


class TaskNotification(Base):
    """父子任务完成通知；重放安全。"""

    __tablename__ = "task_notifications"

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    run_id: Mapped[str] = mapped_column(String(36), ForeignKey("runs.id"), nullable=False)
    """通知目标：等待该子运行的父任务。"""
    parent_task_id: Mapped[str] = mapped_column(String(36), nullable=False)
    outcome: Mapped[str] = mapped_column(String(32), nullable=False)
    delivered: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    created_at: Mapped[dt.datetime] = mapped_column(DateTime, nullable=False, server_default=func.now())

    __table_args__ = (
        UniqueConstraint("run_id", "parent_task_id", "outcome", name="uq_task_notification"),
    )
