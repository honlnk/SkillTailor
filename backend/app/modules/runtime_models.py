"""运行模型：runs、run_steps、run_events、user_questions。

P00 先创建技术验证所需的基础表；conversation/skill 等表在对应阶段补充迁移。
"""

from __future__ import annotations

import datetime as dt

from sqlalchemy import (
    DateTime,
    ForeignKey,
    Index,
    Integer,
    JSON,
    String,
    Text,
    UniqueConstraint,
    func,
)
from sqlalchemy.orm import Mapped, mapped_column

from app.infrastructure.db import Base


class Run(Base):
    __tablename__ = "runs"

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    """运行对象：conversation_task 或 workflow_run。"""
    kind: Mapped[str] = mapped_column(String(32), nullable=False, default="workflow_run")
    """六种对外状态之一；终态不可恢复。"""
    status: Mapped[str] = mapped_column(String(32), nullable=False, default="queued")
    mode: Mapped[str] = mapped_column(String(16), nullable=False, default="formal")
    owner_user_id: Mapped[str | None] = mapped_column(String(36), nullable=True)
    conversation_id: Mapped[str | None] = mapped_column(String(36), nullable=True)
    parent_task_id: Mapped[str | None] = mapped_column(String(36), nullable=True)
    """父任务内触发本子运行的工具调用 ID（P06-10 幂等键的一半，与父任务唯一）。"""
    parent_call_key: Mapped[str | None] = mapped_column(String(128), nullable=True)
    """父任务等待的子运行（调度依赖，不新增对外状态）。"""
    waiting_on_run_id: Mapped[str | None] = mapped_column(String(36), ForeignKey("runs.id"), nullable=True)
    skill_revision_id: Mapped[str | None] = mapped_column(String(36), nullable=True)
    installed_version_id: Mapped[str | None] = mapped_column(String(36), nullable=True)
    """内容哈希：锁定启动时的技能内容快照。"""
    content_hash: Mapped[str | None] = mapped_column(String(64), nullable=True)
    """技能运行的内容快照（P06-08/09）：文件集 + 流程定义 + 协议/执行器/工具
    契约版本；运行自带快照，不依赖技能表存活。"""
    skill_snapshot: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    """已执行节点路径（P06-09）：按执行顺序的节点 ID。"""
    executed_path: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    """首个执行时段固定的模型配置快照（P10-04/A12）：恢复/接管重建工厂
    复用同一 pinned，指针中途切换只影响新任务；技能运行不用模型，恒空。"""
    model_pinned: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    inputs: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    output: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    error: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    provider_revision_id: Mapped[str | None] = mapped_column(String(36), nullable=True)
    created_at: Mapped[dt.datetime] = mapped_column(DateTime, nullable=False, server_default=func.now())
    finished_at: Mapped[dt.datetime | None] = mapped_column(DateTime, nullable=True)
    """取消请求时间（P05-07）：running 先落请求，节点边界收敛 cancelled。"""
    cancel_requested_at: Mapped[dt.datetime | None] = mapped_column(DateTime, nullable=True)

    __table_args__ = (
        Index("ix_runs_status_owner", "status", "owner_user_id"),
        Index("ix_runs_conversation", "conversation_id"),
        UniqueConstraint("parent_task_id", "parent_call_key",
                         name="uq_runs_parent_call"),
    )


class RunStep(Base):
    __tablename__ = "run_steps"

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    run_id: Mapped[str] = mapped_column(String(36), ForeignKey("runs.id"), nullable=False)
    node_id: Mapped[str] = mapped_column(String(191), nullable=False)
    node_type: Mapped[str] = mapped_column(String(32), nullable=False)
    status: Mapped[str] = mapped_column(String(32), nullable=False)
    order_index: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    input_summary: Mapped[str | None] = mapped_column(Text, nullable=True)
    output_summary: Mapped[str | None] = mapped_column(Text, nullable=True)
    error: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    started_at: Mapped[dt.datetime | None] = mapped_column(DateTime, nullable=True)
    finished_at: Mapped[dt.datetime | None] = mapped_column(DateTime, nullable=True)

    __table_args__ = (
        UniqueConstraint("run_id", "node_id", "order_index", name="uq_run_step_node"),
        Index("ix_run_steps_run", "run_id", "order_index"),
    )


class RunEvent(Base):
    __tablename__ = "run_events"

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    task_id: Mapped[str] = mapped_column(String(36), nullable=False, index=True)
    run_id: Mapped[str | None] = mapped_column(String(36), nullable=True)
    """任务内单调递增；SSE 游标按此补发。"""
    sequence: Mapped[int] = mapped_column(Integer, nullable=False)
    event_type: Mapped[str] = mapped_column(String(48), nullable=False)
    payload: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    occurred_at: Mapped[dt.datetime] = mapped_column(DateTime, nullable=False, server_default=func.now())

    __table_args__ = (
        UniqueConstraint("task_id", "sequence", name="uq_run_event_sequence"),
    )


class UserQuestion(Base):
    """ask_user 产生的问题记录。

    响应规则（架构文档）：question_id 稳定幂等（运行 + 节点 + 序号）；
    同一答案并发只接受一次；冲突答案返回冲突；取消后问题失效。
    """

    __tablename__ = "user_questions"

    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    run_id: Mapped[str] = mapped_column(String(36), ForeignKey("runs.id"), nullable=False, index=True)
    task_id: Mapped[str | None] = mapped_column(String(36), nullable=True)
    node_id: Mapped[str | None] = mapped_column(String(191), nullable=True)
    """同节点多次询问的序号；构成幂等键。"""
    sequence_no: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    owner_user_id: Mapped[str] = mapped_column(String(36), nullable=False)
    kind: Mapped[str] = mapped_column(String(24), nullable=False)
    question_text: Mapped[str] = mapped_column(Text, nullable=False)
    options: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    response_schema: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    action: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    snapshot_hash: Mapped[str | None] = mapped_column(String(64), nullable=True)
    """interrupt 标识：与 checkpoint 中的 interrupt_id 对账。"""
    interrupt_id: Mapped[str | None] = mapped_column(String(128), nullable=True)
    status: Mapped[str] = mapped_column(String(24), nullable=False, default="open")
    answer: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    answered_at: Mapped[dt.datetime | None] = mapped_column(DateTime, nullable=True)
    created_at: Mapped[dt.datetime] = mapped_column(DateTime, nullable=False, server_default=func.now())

    __table_args__ = (
        UniqueConstraint("run_id", "node_id", "sequence_no", name="uq_question_idempotent"),
    )
