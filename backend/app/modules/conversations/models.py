"""会话模型：conversations、conversation_messages。

- 会话是用户端对话的持久容器：消息按提交顺序追加，跨任务保留；
- 消息只有 user / assistant 两类——工具调用、轮次等过程细节属于运行事件
  （run_events），不进消息表；
- assistant 消息在运行完成落库时写入并携带 run_id（答案与产出的运行对账）；
  user 消息在提交时写入并携带其触发的 run_id；
- 同一会话任务串行推进：service 层在会话行锁内校验无非终态运行才允许新提交。
"""

from __future__ import annotations

import datetime as dt

from sqlalchemy import (
    DateTime,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    func,
)
from sqlalchemy.orm import Mapped, mapped_column

from app.infrastructure.db import Base


class Conversation(Base):
    __tablename__ = "conversations"

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    owner_user_id: Mapped[str] = mapped_column(String(36), nullable=False, index=True)
    """首次提交时取用户消息前缀；会话列表展示用。"""
    title: Mapped[str | None] = mapped_column(String(255), nullable=True)
    created_at: Mapped[dt.datetime] = mapped_column(
        DateTime, nullable=False, server_default=func.now())
    updated_at: Mapped[dt.datetime] = mapped_column(
        DateTime, nullable=False, server_default=func.now(), onupdate=func.now())


class ConversationMessage(Base):
    __tablename__ = "conversation_messages"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    """自增主键即提交顺序；created_at 秒级精度不做排序依据。"""
    conversation_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("conversations.id"), nullable=False)
    role: Mapped[str] = mapped_column(String(16), nullable=False)
    content: Mapped[str] = mapped_column(Text, nullable=False)
    """user：其触发的运行；assistant：产出该消息的运行。"""
    run_id: Mapped[str | None] = mapped_column(
        String(36), ForeignKey("runs.id"), nullable=True, index=True)
    created_at: Mapped[dt.datetime] = mapped_column(
        DateTime, nullable=False, server_default=func.now())

    __table_args__ = (
        Index("ix_conversation_messages_conversation", "conversation_id", "id"),
    )
