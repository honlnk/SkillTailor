"""用户端会话路由（P05-03 写入 / P05-04 读取、事件流与快照 / P05-07 停止）。

写路径的完整语义在 app.modules.conversations.service：
- 同一会话任务串行：进行中（queued/running/waiting_user）提交下一轮 → 409
  conversation_busy；
- 答案只能经 questions/{id}/answers 提交——普通消息提交（输入框草稿）不构成
  答案；
- 停止：POST /conversations/{id}/stop——waiting_user/queued 直接终态取消，
  running 返回 stopping（停止中，节点边界收敛），取消传播未终态子运行；

读取侧（P05-04）：会话列表/快照、运行详情、事件游标补发与 SSE 流
（Last-Event-ID 即 sequence；重要状态先持久化再通知——流只发布已落库事件）。
"""

from __future__ import annotations

from fastapi import APIRouter, Depends, Request
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field

from app.infrastructure.db import session_scope
from app.infrastructure.security import require_user_session
from app.modules.conversations import events, service
from app.modules.identity import models
from app.modules.skills import inspection, runner

router = APIRouter()


class CreateConversationBody(BaseModel):
    title: str | None = Field(default=None, max_length=255)


class SubmitMessageBody(BaseModel):
    content: str = Field(min_length=1, max_length=8000)


class SubmitAnswerBody(BaseModel):
    """答案值（F4/问题 22）：受限 JSON——字符串/数值/布尔/对象/数组。

    服务端按问题声明重新校验（confirmation 须布尔、对话文本/选项须字符串、
    技能 information 按 response_schema），字符串不被隐式转换成其他类型；
    文本 ≤2000 字符、结构化值序列化后 ≤8K（answers.guard_answer_size）。
    """

    answer: str | int | float | bool | list | dict


@router.post("/conversations")
async def create_conversation(
    body: CreateConversationBody | None = None,
    user: models.User = Depends(require_user_session),
) -> dict:
    with session_scope() as session:
        conversation = service.create_conversation(
            session, owner_user_id=user.id,
            title=body.title if body is not None else None)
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


@router.post("/conversations/{conversation_id}/stop")
async def stop_conversation(
    conversation_id: str,
    user: models.User = Depends(require_user_session),
) -> dict:
    """停止当前任务：queued/waiting_user 即时取消，running 返回 stopping。"""
    with session_scope() as session:
        return service.stop_conversation(
            session, conversation_id=conversation_id, owner_user_id=user.id)


@router.get("/conversations")
async def list_conversations(
    user: models.User = Depends(require_user_session),
) -> list[dict]:
    with session_scope() as session:
        return service.list_conversations(session, owner_user_id=user.id)


@router.get("/conversations/{conversation_id}")
async def conversation_snapshot(
    conversation_id: str,
    user: models.User = Depends(require_user_session),
) -> dict:
    with session_scope() as session:
        return service.conversation_snapshot(
            session, conversation_id=conversation_id, owner_user_id=user.id)


@router.get("/runs/{run_id}")
async def get_run(
    run_id: str,
    user: models.User = Depends(require_user_session),
) -> dict:
    """运行详情：会话运行保持快照摘要（P05-04 语义不变）；技能运行（P07-08
    运行记录页）换技能运行详情——输入/输出/步骤明细与等待中的原问题，
    依赖运行自带内容快照，不要求技能行仍存活。"""
    with session_scope() as session:
        run = service.load_run_owned(session, run_id, owner_user_id=user.id)
        if run.kind == runner.RUN_KIND:
            return inspection.owned_skill_run_detail(
                session, actor_user_id=user.id, run_id=run_id)
        return service.run_summary(run)


@router.get("/runs/{run_id}/events")
async def get_run_events(
    run_id: str,
    after: int = 0,
    limit: int = 500,
    user: models.User = Depends(require_user_session),
) -> dict:
    """事件游标补发（重连同语义）：sequence > after，单调不重复。"""
    with session_scope() as session:
        page = service.run_events_page(
            session, run_id=run_id, owner_user_id=user.id,
            after=max(after, 0), limit=min(max(limit, 1), 500))
        page["events"] = [events.event_envelope(e) for e in page["events"]]
        return page


@router.get("/runs/{run_id}/events/stream")
async def stream_run_events(
    run_id: str,
    request: Request,
    after: int = 0,
    user: models.User = Depends(require_user_session),
) -> StreamingResponse:
    """SSE 事件流：Last-Event-ID（或 after）为游标先补发再跟随。

    运行进入 waiting_user/终态且事件排空后服务端收线；客户端在提交答案
    （恢复同一运行）或下一轮消息（新运行）后重新订阅。
    """
    last_event_id = request.headers.get("last-event-id")
    cursor = int(last_event_id) if last_event_id else max(after, 0)
    with session_scope() as session:  # 响应开始前完成归属校验（404 在头部返回）
        service.load_run_owned(session, run_id, owner_user_id=user.id)
    return StreamingResponse(
        events.stream_run_events(run_id, owner_user_id=user.id, after=cursor),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )
