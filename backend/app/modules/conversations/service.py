"""P05-03 会话服务：建会话、提交消息（同会话任务串行）、接受问题答案。

- 提交在会话行锁内完成四件事（同一事务一次提交）：写 user 消息、建
  kind=conversation_task 的 Run（queued）、首条消息命名会话、入队
  conversation_run 任务（幂等键 convrun:{run_id}）；
- 串行规则：会话存在非终态运行（queued/running/waiting_user）即拒绝新提交
  （ConversationBusy）——等待回答时在输入框里打字提交是"下一轮对话"而非答案，
  不会误答问题；答案只能经 accept_conversation_answer 提交；
- 答案接受与 P02-05 同语义：行锁问题行 → 归属/状态/choices 校验 → 问题置
  answered + conversation_resume 任务入队，同一事务提交；同答案重复=幂等成功，
  不同答案=冲突。P03-05：提交答案前复查执行上下文（停用/授权收回即拒绝）。
"""

from __future__ import annotations

import datetime as dt
import json
import uuid

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.infrastructure.errors import AppError, NotFoundError, ValidationAppError
from app.modules.conversations.models import Conversation, ConversationMessage
from app.modules.ownership import ensure_owned
from app.modules.runtime_models import Run, UserQuestion
from app.modules.scheduler import enqueue_job_in_tx
from app.modules.tools.authorization import get_actor_scope, require_actor_scope

CONVERSATION_RUN_KIND = "conversation_task"
CONVERSATION_RUN_JOB = "conversation_run"
CONVERSATION_RESUME_JOB = "conversation_resume"

ACTIVE_RUN_STATUSES = ("queued", "running", "waiting_user")


class ConversationBusy(AppError):
    """同一会话存在进行中的任务，不能提交下一轮。"""

    status_code = 409
    code = "conversation_busy"


class AnswerRejected(AppError):
    """问题/运行状态不允许接受该答案。"""

    status_code = 400
    code = "answer_rejected"


class AnswerConflict(AppError):
    """同一问题提交了不同的答案。"""

    status_code = 409
    code = "answer_conflict"


def create_conversation(session: Session, *, owner_user_id: str,
                        title: str | None = None) -> Conversation:
    """建会话；执行上下文不可解析（停用/无授权）即拒绝。"""
    require_actor_scope(owner_user_id)
    conversation = Conversation(
        id=uuid.uuid4().hex, owner_user_id=owner_user_id, title=title)
    session.add(conversation)
    session.commit()
    return conversation


def load_conversation(session: Session, conversation_id: str, *,
                      owner_user_id: str, for_update: bool = False) -> Conversation:
    query = select(Conversation).where(Conversation.id == conversation_id)
    if for_update:
        query = query.with_for_update()
    conversation = session.execute(query).scalar_one_or_none()
    if conversation is None:
        raise NotFoundError("会话不存在")
    ensure_owned(
        owner_user_id=conversation.owner_user_id, actor_user_id=owner_user_id,
        what="会话", exc_factory=AnswerRejected,
    )
    return conversation


def submit_message(session: Session, *, conversation_id: str, owner_user_id: str,
                   content: str) -> dict:
    """提交一轮对话：串行校验 + user 消息 + conversation_task 运行 + 执行任务入队。

    拒绝（含串行冲突）即回滚：会话行锁不泄漏给调用方，避免阻塞后续任务。
    """
    try:
        return _submit_message(session, conversation_id=conversation_id,
                               owner_user_id=owner_user_id, content=content)
    except AppError:
        session.rollback()
        raise


def _submit_message(session: Session, *, conversation_id: str, owner_user_id: str,
                    content: str) -> dict:
    text = (content or "").strip()
    if not text:
        raise ValidationAppError("消息内容不能为空")
    require_actor_scope(owner_user_id)

    conversation = load_conversation(session, conversation_id,
                                     owner_user_id=owner_user_id, for_update=True)
    active = session.execute(
        select(Run).where(
            Run.conversation_id == conversation_id,
            Run.status.in_(ACTIVE_RUN_STATUSES),
        ).order_by(Run.created_at.desc()).limit(1)
    ).scalar_one_or_none()
    if active is not None:
        raise ConversationBusy(
            "当前对话任务仍在进行中，完成或停止后再提交下一轮",
            detail=f"run_status={active.status}")

    run_id = uuid.uuid4().hex
    session.add(Run(
        id=run_id, kind=CONVERSATION_RUN_KIND, status="queued", mode="formal",
        owner_user_id=owner_user_id, conversation_id=conversation_id,
        inputs={"conversation_id": conversation_id, "user_text": text},
    ))
    session.flush()  # Run 先落（消息的 run_id 外键依赖它存在）
    message = ConversationMessage(
        conversation_id=conversation_id, role="user", content=text, run_id=run_id)
    session.add(message)
    session.flush()  # 取自增 id 作为返回凭据
    if conversation.title is None:
        conversation.title = text[:50]
    job = enqueue_job_in_tx(
        session,
        kind=CONVERSATION_RUN_JOB,
        payload=json.dumps({"run_id": run_id, "conversation_id": conversation_id},
                           ensure_ascii=False),
        run_id=run_id,
        idempotency_key=f"convrun:{run_id}",
    )
    session.commit()
    return {"conversation_id": conversation_id, "run_id": run_id,
            "message_id": message.id, "job_id": job.id}


def list_messages(session: Session, conversation_id: str, *,
                  owner_user_id: str) -> list[ConversationMessage]:
    load_conversation(session, conversation_id, owner_user_id=owner_user_id)
    return list(session.execute(
        select(ConversationMessage)
        .where(ConversationMessage.conversation_id == conversation_id)
        .order_by(ConversationMessage.id)
    ).scalars())


def accept_conversation_answer(session: Session, *, conversation_id: str,
                               question_id: str, owner_user_id: str,
                               answer: str) -> dict:
    """接受对话问题的答案：问题 answered + 恢复任务入队，同一事务提交。

    答案只经本入口生效——普通消息提交（含输入框草稿内容）不构成答案。
    非接受路径（重复/拒绝/冲突）即回滚：问题与运行行锁立刻释放，
    恢复任务随后要更新运行行，持锁返回会把它阻塞到锁等待超时。
    """
    try:
        return _accept_conversation_answer(
            session, conversation_id=conversation_id, question_id=question_id,
            owner_user_id=owner_user_id, answer=answer)
    except AppError:
        session.rollback()
        raise


def _accept_conversation_answer(session: Session, *, conversation_id: str,
                                question_id: str, owner_user_id: str,
                                answer: str) -> dict:
    question = session.execute(
        select(UserQuestion).where(UserQuestion.id == question_id).with_for_update()
    ).scalar_one_or_none()
    if question is None:
        raise AnswerRejected("问题不存在")
    if get_actor_scope(owner_user_id) is None:
        raise AnswerRejected("账号已停用或授权已收回，不能提交答案")
    ensure_owned(
        owner_user_id=question.owner_user_id, actor_user_id=owner_user_id,
        what="问题", exc_factory=AnswerRejected,
    )

    run = session.execute(
        select(Run).where(Run.id == question.run_id).with_for_update()
    ).scalar_one()
    if run.conversation_id != conversation_id:
        raise AnswerRejected("问题不属于该会话")
    ensure_owned(
        owner_user_id=run.owner_user_id, actor_user_id=owner_user_id,
        what="运行", exc_factory=AnswerRejected,
    )

    text = (answer or "").strip()
    choices = ((question.options or {}).get("choices")) if question.options else None
    if choices:
        if text not in choices:
            raise AnswerRejected(f"答案必须是 {choices} 之一")
    elif not text:
        raise AnswerRejected("答案不能为空")

    if question.status == "answered":
        same = (question.answer or {}).get("value") == text
        session.rollback()  # 只读判定：立即释放问题/运行行锁
        if same:
            return {"status": "duplicate", "question_id": question_id}
        raise AnswerConflict("该问题已用不同答案回答")
    if question.status != "open":
        raise AnswerRejected(f"问题状态 {question.status} 不可接受答案")
    if run.status != "waiting_user":
        raise AnswerRejected(f"运行状态 {run.status} 不可接受答案")

    session.execute(
        UserQuestion.__table__.update()
        .where(UserQuestion.id == question_id)
        .values(status="answered", answer={"value": text},
                answered_at=dt.datetime.utcnow())
    )
    job = enqueue_job_in_tx(
        session,
        kind=CONVERSATION_RESUME_JOB,
        payload=json.dumps(
            {"run_id": run.id, "question_id": question_id, "answer": text},
            ensure_ascii=False),
        run_id=run.id,
        idempotency_key=f"convresume:{question_id}",
    )
    session.commit()
    return {"status": "accepted", "question_id": question_id, "job_id": job.id}
