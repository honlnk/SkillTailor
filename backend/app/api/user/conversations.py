"""用户端会话路由（P05-03）：建会话、提交消息、提交问题答案。

写路径的完整语义在 app.modules.conversations.service：
- 同一会话任务串行：进行中（queued/running/waiting_user）提交下一轮 → 409
  conversation_busy；
- 答案只能经 questions/{id}/answers 提交——普通消息提交（输入框草稿）不构成
  答案；
- 读取/SSE/快照恢复在 P05-04 提供。
"""

from __future__ import annotations

from fastapi import APIRouter, Depends
from pydantic import BaseModel, Field

from app.infrastructure.db import session_scope
from app.infrastructure.security import require_user_session
from app.modules import conversations as service
from app.modules.identity import models

router = APIRouter()


class CreateConversationBody(BaseModel):
    title: str | None = Field(default=None, max_length=255)


class SubmitMessageBody(BaseModel):
    content: str = Field(min_length=1, max_length=8000)


class SubmitAnswerBody(BaseModel):
    answer: str = Field(min_length=1, max_length=2000)


@router.post("/conversations")
async def create_conversation(
    body: CreateConversationBody,
    user: models.User = Depends(require_user_session),
) -> dict:
    with session_scope() as session:
        conversation = service.create_conversation(
            session, owner_user_id=user.id, title=body.title)
        return {"conversation_id": conversation.id, "title": conversation.title}


@router.post("/conversations/{conversation_id}/messages")
async def submit_message(
    conversation_id: str,
    body: SubmitMessageBody,
    user: models.User = Depends(require_user_session),
) -> dict:
    with session_scope() as session:
        return service.submit_message(
            session, conversation_id=conversation_id,
            owner_user_id=user.id, content=body.content)


@router.post("/conversations/{conversation_id}/questions/{question_id}/answers")
async def submit_answer(
    conversation_id: str,
    question_id: str,
    body: SubmitAnswerBody,
    user: models.User = Depends(require_user_session),
) -> dict:
    with session_scope() as session:
        return service.accept_conversation_answer(
            session, conversation_id=conversation_id,
            question_id=question_id, owner_user_id=user.id, answer=body.answer)
