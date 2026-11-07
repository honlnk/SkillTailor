"""P05-03 会话持久化测试（真实 MySQL）。

- 提交：user 消息 + conversation_task 运行 + 执行任务同一事务落库；串行规则
  （queued/running/waiting_user 期间拒绝下一轮，终态后放行）；
- 执行：Worker 领取 conversation_run → agent 图跑完 → assistant 消息 + succeeded
  + run_finished；重放不产生重复消息/事件（幂等）；
- ask_user：问题行幂等落库（标识按工具调用派生，F2）、waiting_user、user_question 事件；
  答案只经 accept 生效（输入框草稿=普通消息提交，等待期被串行拒绝）；
  恢复后 user_question_resolved + 下一轮可提交；
- 计量：chat_factory 默认路径经 MockTransport 验证 model_calls 落行。

chat 注入：monkeypatch agent_runner.chat_factory 为脚本化模型。
"""

from __future__ import annotations

import json
import time
import uuid
from decimal import Decimal

import httpx
import pytest
from sqlalchemy import delete, select

from app.infrastructure.db import get_session_factory
from langgraph.types import Command

from app.modules.agent.loop import AgentTurnResult
from app.modules.conversations import agent_runner
from app.modules.conversations.service import (
    AnswerConflict,
    AnswerRejected,
    ConversationBusy,
    StopRejected,
    accept_conversation_answer,
    create_conversation,
    list_messages,
    stop_conversation,
    submit_message,
)
from app.modules.identity import models as identity_models
from app.modules.identity import service as identity_service
from app.modules.jobs_models import Job
from app.modules.models import provider_models as pmodels
from app.modules.models import provider_service as svc
from app.modules.models.model_entry import ToolCallAggregated
from app.modules.runtime_models import Run, RunEvent, UserQuestion
from app.modules.worker import run_worker_once

TEMPLATE_IDS = (
    "00000000-0000-0000-0000-ds0000000001",
    "00000000-0000-0000-0000-ds00000000c1",
    "00000000-0000-0000-0000-ds00000000p1",
)


# ---------------------------------------------------------------- fixture


@pytest.fixture()
def env(monkeypatch):
    """测试用户（客户范围 1/3）+ 合成 Provider；agent chat 用脚本化假模型。"""
    session = get_session_factory()()
    prefix = f"t-p503-{uuid.uuid4().hex[:8]}"
    user, _ = identity_service.create_user(
        session, actor_role="admin", username=f"{prefix}-user",
        password="t-P503-pw-abcdef-123456", display_name="P05-03 会话用户",
        customer_ids=[1, 3])
    provider = svc.create_provider(session, name=f"{prefix}-prov", kind="deepseek")
    secret = f"sk-synthetic-{uuid.uuid4().hex}"
    revision = svc.add_config_revision(
        session, provider_id=provider.id, base_url="https://model.invalid.example",
        model="deepseek-v4.1-flash", timeout_ms=15_000, max_retries=0, api_key=secret)
    price = svc.add_price_revision(
        session, provider_id=provider.id, model="deepseek-v4.1-flash", currency="USD",
        unit_tokens=1_000_000, input_mode="cache_split",
        cache_hit_price=Decimal("0.006"), cache_miss_price=Decimal("0.30"),
        output_price=Decimal("1.20"))
    svc.set_selection(session, provider_revision_id=revision.id, price_revision_id=price.id)
    session.commit()

    conversations: list[str] = []

    def _new_conversation(title=None) -> str:
        conv = create_conversation(session, owner_user_id=user.id, title=title)
        conversations.append(conv.id)
        return conv.id

    yield {
        "session": session, "user": user, "provider": provider,
        "revision": revision, "new_conversation": _new_conversation,
    }

    session.rollback()  # 测试体可能留下失败事务；清理前先复位
    session.flush()
    # 按外键序清理（checkpoint 表自管，测试线程 id 唯一不冲突）
    from app.modules.conversations.models import (
        Conversation,
        ConversationMessage,
    )

    run_ids = [r.id for r in session.execute(
        select(Run).where(Run.owner_user_id == user.id)).scalars()]
    conversation_ids = [c.id for c in session.execute(
        select(Conversation).where(Conversation.owner_user_id == user.id)).scalars()]
    for table, column in ((RunEvent, "task_id"), (UserQuestion, "run_id")):
        if run_ids:
            session.execute(delete(table).where(getattr(table, column).in_(run_ids)))
    if run_ids:  # F3：写工具调用结果随运行清理
        from app.modules.runtime_models import ToolCallResult

        session.execute(delete(ToolCallResult).where(
            ToolCallResult.run_id.in_(run_ids)))
    if run_ids:
        session.execute(delete(Job).where(Job.run_id.in_(run_ids)))
    if conversation_ids:
        session.execute(delete(ConversationMessage).where(
            ConversationMessage.conversation_id.in_(conversation_ids)))
        session.execute(delete(Conversation).where(
            Conversation.id.in_(conversation_ids)))
    if run_ids:
        session.execute(delete(Run).where(Run.id.in_(run_ids)))
    session.execute(delete(pmodels.ModelCall).where(pmodels.ModelCall.provider_id == provider.id))
    pointer = session.get(pmodels.ProviderSelection, svc.SELECTION_ROW_ID)
    if pointer is not None and pointer.provider_id == provider.id:
        session.execute(delete(pmodels.ProviderSelection).where(pmodels.ProviderSelection.id == 1))
        session.execute(pmodels.ProviderSelection.__table__.insert().values(
            id=1, provider_id=TEMPLATE_IDS[0],
            provider_revision_id=TEMPLATE_IDS[1], price_revision_id=TEMPLATE_IDS[2]))
    session.execute(delete(pmodels.PriceRevision).where(pmodels.PriceRevision.provider_id == provider.id))
    session.execute(delete(pmodels.ProviderRevision).where(pmodels.ProviderRevision.provider_id == provider.id))
    session.execute(delete(pmodels.Provider).where(pmodels.Provider.id == provider.id))
    session.execute(delete(identity_models.AuthSession).where(identity_models.AuthSession.user_id == user.id))
    session.execute(delete(identity_models.UserCustomerScope).where(identity_models.UserCustomerScope.user_id == user.id))
    session.execute(delete(identity_models.User).where(identity_models.User.id == user.id))
    session.commit()
    session.close()


@pytest.fixture()
def saver():
    from app.infrastructure.checkpointer import build_checkpointer_from_settings

    return build_checkpointer_from_settings()


def _drain_jobs(saver, session, *, limit: int = 10) -> list[dict]:
    """把队列跑空（真实 Worker 领取路径）。

    Worker 经独立会话写库；REPEATABLE READ 下本会话必须先结束事务
    （commit）才能看到新快照，expire 只是重读同一快照。
    """
    outcomes = []
    for _ in range(limit):
        outcome = run_worker_once(saver, f"test-{uuid.uuid4().hex[:8]}",
                                  lease_seconds=60)
        if outcome["status"] == "idle":
            break
        outcomes.append(outcome)
    session.commit()
    session.expire_all()
    return outcomes


def _events(session, run_id: str) -> list[RunEvent]:
    return list(session.execute(
        select(RunEvent).where(RunEvent.task_id == run_id)
        .order_by(RunEvent.sequence)).scalars())


def _messages(session, conversation_id: str):
    return list_messages(session, conversation_id,
                         owner_user_id=messages_owner(session, conversation_id))


def messages_owner(session, conversation_id: str) -> str:
    from app.modules.conversations.models import Conversation

    return session.get(Conversation, conversation_id).owner_user_id


def _run(session, run_id: str) -> Run:
    return session.get(Run, run_id)


# ---------------------------------------------------------------- 提交与串行


def test_submit_persists_message_run_and_job(env):
    session, user = env["session"], env["user"]
    cid = env["new_conversation"]()
    result = submit_message(session, conversation_id=cid,
                            owner_user_id=user.id, content="查一下 30 号订单")

    run = _run(session, result["run_id"])
    assert run.kind == "conversation_task" and run.status == "queued"
    assert run.conversation_id == cid
    assert run.inputs["user_text"] == "查一下 30 号订单"

    messages = _messages(session, cid)
    assert [(m.role, m.content) for m in messages] == [("user", "查一下 30 号订单")]
    assert messages[0].run_id == run.id

    job = session.execute(
        select(Job).where(Job.run_id == run.id)).scalar_one()
    assert job.kind == "conversation_run" and job.status == "queued"
    assert job.idempotency_key == f"convrun:{run.id}"


def test_serial_rejects_until_terminal(env):
    session, user = env["session"], env["user"]
    cid = env["new_conversation"]()
    first = submit_message(session, conversation_id=cid,
                           owner_user_id=user.id, content="第一轮")
    run = _run(session, first["run_id"])

    for status in ("queued", "running", "waiting_user"):
        run.status = status
        session.commit()
        with pytest.raises(ConversationBusy):
            submit_message(session, conversation_id=cid,
                           owner_user_id=user.id, content="插队")

    run.status = "succeeded"
    session.commit()
    second = submit_message(session, conversation_id=cid,
                            owner_user_id=user.id, content="第二轮")
    assert second["run_id"] != first["run_id"]


def test_empty_message_rejected(env):
    session, user = env["session"], env["user"]
    cid = env["new_conversation"]()
    from app.infrastructure.errors import ValidationAppError

    with pytest.raises(ValidationAppError):
        submit_message(session, conversation_id=cid,
                       owner_user_id=user.id, content="   ")


# ---------------------------------------------------------------- 执行闭环


def _scripted_chat(script: list[AgentTurnResult]):
    """按轮次脚本返回结果；记录每轮收到的消息供断言。"""
    seen: list[list[dict]] = []

    def factory(*, actor, run, tools):
        def chat(messages):
            seen.append(list(messages))
            idx = min(len(seen) - 1, len(script) - 1)
            return script[idx]
        return chat

    factory.seen = seen
    return factory


def test_run_completes_with_assistant_message_and_events(env, saver, monkeypatch):
    session, user = env["session"], env["user"]
    factory = _scripted_chat([AgentTurnResult(ok=True, content="30 号订单共 2 行明细。")])
    monkeypatch.setattr(agent_runner, "chat_factory", factory)

    cid = env["new_conversation"]()
    result = submit_message(session, conversation_id=cid,
                            owner_user_id=user.id, content="查一下 30 号订单")
    outcomes = _drain_jobs(saver, session)
    assert any(o.get("kind") == "conversation_run" and
               o.get("outcome", {}).get("status") == "succeeded" for o in outcomes)

    run = _run(session, result["run_id"])
    assert run.status == "succeeded" and run.output == {"answer": "30 号订单共 2 行明细。"}

    messages = _messages(session, cid)
    assert [(m.role, m.content) for m in messages] == [
        ("user", "查一下 30 号订单"), ("assistant", "30 号订单共 2 行明细。")]
    assert messages[1].run_id == run.id

    kinds = [e.event_type for e in _events(session, run.id)]
    assert kinds[0] == "run_started"
    assert "run_finished" in kinds and "error" not in kinds
    # 初始消息含系统说明与本轮输入
    first_round = factory.seen[0]
    assert first_round[0]["role"] == "system" and "业务数据助手" in first_round[0]["content"]
    assert first_round[-1] == {"role": "user", "content": "查一下 30 号订单"}


def test_history_feeds_next_round(env, saver, monkeypatch):
    session, user = env["session"], env["user"]
    factory = _scripted_chat([AgentTurnResult(ok=True, content="第一轮回答。"),
                              AgentTurnResult(ok=True, content="第二轮回答。")])
    monkeypatch.setattr(agent_runner, "chat_factory", factory)

    cid = env["new_conversation"]()
    submit_message(session, conversation_id=cid, owner_user_id=user.id,
                   content="第一轮问题")
    _drain_jobs(saver, session)
    submit_message(session, conversation_id=cid, owner_user_id=user.id,
                   content="第二轮问题")
    _drain_jobs(saver, session)

    roles = [(m.role, m.content) for m in _messages(session, cid)]
    assert roles == [("user", "第一轮问题"), ("assistant", "第一轮回答。"),
                     ("user", "第二轮问题"), ("assistant", "第二轮回答。")]
    second_round = factory.seen[1]
    assert {"role": "user", "content": "第一轮问题"} in second_round
    assert {"role": "assistant", "content": "第一轮回答。"} in second_round
    assert second_round[-1] == {"role": "user", "content": "第二轮问题"}


def test_replayed_start_job_is_idempotent(env, saver, monkeypatch):
    session, user = env["session"], env["user"]
    monkeypatch.setattr(agent_runner, "chat_factory", _scripted_chat(
        [AgentTurnResult(ok=True, content="完成。")]))
    cid = env["new_conversation"]()
    result = submit_message(session, conversation_id=cid,
                            owner_user_id=user.id, content="查订单")
    _drain_jobs(saver, session)

    # 任务已 succeeded：窗口重试直接回放，不再执行图
    replay = agent_runner.start_conversation_run(saver, session, result["run_id"])
    assert replay["replayed"] is True and replay["status"] == "succeeded"
    assert len(_messages(session, cid)) == 2  # 不重复 assistant 消息
    assert len([e for e in _events(session, result["run_id"])
                if e.event_type == "run_finished"]) == 1


def test_model_error_fails_run(env, saver, monkeypatch):
    session, user = env["session"], env["user"]
    monkeypatch.setattr(agent_runner, "chat_factory", _scripted_chat(
        [AgentTurnResult(ok=False, error_code="upstream_error",
                         error_message="530")]))
    cid = env["new_conversation"]()
    result = submit_message(session, conversation_id=cid,
                            owner_user_id=user.id, content="查订单")
    _drain_jobs(saver, session)

    run = _run(session, result["run_id"])
    assert run.status == "failed"
    assert run.error["code"] == "upstream_error"
    events = _events(session, run.id)
    assert any(e.event_type == "error" and e.payload["code"] == "upstream_error"
               for e in events)
    # 失败不留 assistant 消息
    assert all(m.role == "user" for m in _messages(session, cid))
    # 终态后同会话可提交下一轮
    again = submit_message(session, conversation_id=cid,
                           owner_user_id=user.id, content="再试一次")
    assert again["run_id"] != run.id


# ---------------------------------------------------------------- ask_user 闭环


def test_ask_persist_resume_and_serial_release(env, saver, monkeypatch):
    session, user = env["session"], env["user"]
    factory = _scripted_chat([
        AgentTurnResult(ok=True, content="", tool_calls=[
            ToolCallAggregated(id="ask1", name="ask_user", arguments=json.dumps({
                "question": "要订单明细还是摘要？", "choices": ["明细", "摘要"]}))]),
        AgentTurnResult(ok=True, content="已按明细处理。"),
    ])
    monkeypatch.setattr(agent_runner, "chat_factory", factory)

    cid = env["new_conversation"]()
    result = submit_message(session, conversation_id=cid,
                            owner_user_id=user.id, content="看一下 30 号订单")
    _drain_jobs(saver, session)

    run = _run(session, result["run_id"])
    assert run.status == "waiting_user"
    question = session.execute(
        select(UserQuestion).where(UserQuestion.run_id == run.id)).scalar_one()
    assert question.id == agent_runner.question_id_for_call(run.id, "ask1")
    assert question.status == "open" and question.options == {"choices": ["明细", "摘要"]}
    assert any(e.event_type == "user_question" and
               e.payload["question_id"] == question.id
               for e in _events(session, run.id))

    # 等待期：草稿内容按普通消息提交 → 串行拒绝（草稿不构成答案）
    with pytest.raises(ConversationBusy):
        submit_message(session, conversation_id=cid,
                       owner_user_id=user.id, content="明细")

    accepted = accept_conversation_answer(
        session, conversation_id=cid, question_id=question.id,
        owner_user_id=user.id, answer="明细")
    assert accepted["status"] == "accepted"
    session.expire_all()  # 重复提交走新请求语义：强制重读已落库状态
    # 重复同答案：幂等
    assert accept_conversation_answer(
        session, conversation_id=cid, question_id=question.id,
        owner_user_id=user.id, answer="明细")["status"] == "duplicate"

    _drain_jobs(saver, session)
    run = _run(session, result["run_id"])
    assert run.status == "succeeded" and run.output == {"answer": "已按明细处理。"}
    question = session.get(UserQuestion, question.id)
    assert question.status == "answered" and question.answer == {"value": "明细"}
    events = _events(session, run.id)
    assert any(e.event_type == "user_question_resolved" and
               e.payload["answer"] == {"value": "明细"} for e in events)
    assert [e.event_type for e in events][-1] == "run_finished"

    # 恢复用的答案确实回填给了模型（第二轮看到 ask 的 ToolMessage）
    tool_msg = [m for m in factory.seen[1] if m.get("role") == "tool"]
    assert tool_msg and json.loads(tool_msg[0]["content"]) == {"answer": "明细"}

    # 等待解除后同会话可提交下一轮
    assert submit_message(session, conversation_id=cid,
                          owner_user_id=user.id, content="下一轮")["run_id"] != run.id


def test_answer_validation_and_ownership(env, saver, monkeypatch):
    session, user = env["session"], env["user"]
    monkeypatch.setattr(agent_runner, "chat_factory", _scripted_chat([
        AgentTurnResult(ok=True, content="", tool_calls=[
            ToolCallAggregated(id="ask1", name="ask_user", arguments=json.dumps({
                "question": "要明细还是摘要？", "choices": ["明细", "摘要"]}))]),
        AgentTurnResult(ok=True, content="完成。"),
    ]))
    cid = env["new_conversation"]()
    result = submit_message(session, conversation_id=cid,
                            owner_user_id=user.id, content="看订单")
    _drain_jobs(saver, session)
    question = session.execute(
        select(UserQuestion).where(UserQuestion.run_id == result["run_id"])
    ).scalar_one()

    # choices 外的答案拒绝
    with pytest.raises(AnswerRejected):
        accept_conversation_answer(session, conversation_id=cid,
                                   question_id=question.id,
                                   owner_user_id=user.id, answer="别的")
    # 其他会话引用该问题 → 拒绝
    other_cid = env["new_conversation"]()
    with pytest.raises(AnswerRejected):
        accept_conversation_answer(session, conversation_id=other_cid,
                                   question_id=question.id,
                                   owner_user_id=user.id, answer="明细")

    accepted = accept_conversation_answer(
        session, conversation_id=cid, question_id=question.id,
        owner_user_id=user.id, answer="摘要")
    assert accepted["status"] == "accepted"
    session.expire_all()
    # 同题不同答案 → 冲突
    with pytest.raises(AnswerConflict):
        accept_conversation_answer(session, conversation_id=cid,
                                   question_id=question.id,
                                   owner_user_id=user.id, answer="明细")


def test_invalid_interrupt_fails_closed(env, saver, monkeypatch):
    """恢复目标与 checkpoint 待恢复 interrupt 不一致 → fail-closed 终态失败。"""
    session, user = env["session"], env["user"]
    monkeypatch.setattr(agent_runner, "chat_factory", _scripted_chat([
        AgentTurnResult(ok=True, content="", tool_calls=[
            ToolCallAggregated(id="ask1", name="ask_user", arguments=json.dumps({
                "question": "要明细还是摘要？", "choices": ["明细", "摘要"]}))]),
        AgentTurnResult(ok=True, content="完成。"),
    ]))
    cid = env["new_conversation"]()
    result = submit_message(session, conversation_id=cid,
                            owner_user_id=user.id, content="看订单")
    _drain_jobs(saver, session)
    run = _run(session, result["run_id"])
    assert run.status == "waiting_user"

    # 伪造一个不属于任何待恢复 interrupt 的问题（文本不一致）
    fake_qid = f"{run.id}:agent-ask:9"
    session.add(UserQuestion(
        id=fake_qid, run_id=run.id, task_id=run.id, node_id="agent-ask",
        sequence_no=9, owner_user_id=user.id, kind="text",
        question_text="不存在于 checkpoint 的问题？", status="open"))
    session.commit()
    from app.modules.scheduler import enqueue_job

    job = enqueue_job(session, kind="conversation_resume",
                      payload=json.dumps({"run_id": run.id,
                                          "question_id": fake_qid,
                                          "answer": "x"}),
                      run_id=run.id, idempotency_key=f"bogus:{uuid.uuid4().hex}")
    outcome = agent_runner.execute_conversation_resume_job(saver, session, job)
    assert outcome == "invalid_interrupt"
    # 直接调用走本会话：先结束事务再失效缓存，读到已落库终态而非旧快照
    session.commit()
    session.expire_all()
    refreshed = _run(session, run.id)
    assert refreshed.status == "failed"
    assert refreshed.error["code"] == "invalid_interrupt"
    assert refreshed.finished_at is not None


def test_open_question_reused_on_crash_replay(env, saver, monkeypatch):
    """问题行幂等：同一运行重放 ask 不产生第二行（run:agent-ask:1 唯一）。"""
    session, user = env["session"], env["user"]
    factory = _scripted_chat([
        AgentTurnResult(ok=True, content="", tool_calls=[
            ToolCallAggregated(id="ask1", name="ask_user", arguments=json.dumps({
                "question": "要明细还是摘要？", "choices": ["明细", "摘要"]}))]),
        AgentTurnResult(ok=True, content="完成。"),
    ])
    monkeypatch.setattr(agent_runner, "chat_factory", factory)
    cid = env["new_conversation"]()
    result = submit_message(session, conversation_id=cid,
                            owner_user_id=user.id, content="看订单")
    _drain_jobs(saver, session)

    run = _run(session, result["run_id"])
    assert run.status == "waiting_user"
    # 模拟 Worker 在等待前崩溃：run 拉回 running，任务重新入队执行（对账收敛）
    session.execute(Run.__table__.update().where(Run.id == run.id)
                    .values(status="running"))
    session.commit()
    from app.modules.scheduler import enqueue_job as enqueue

    job = enqueue(session, kind="conversation_run",
                  payload=json.dumps({"run_id": run.id, "conversation_id": cid}),
                  run_id=run.id, idempotency_key=f"replay:{uuid.uuid4().hex}")
    outcome = run_worker_once(saver, f"test-{uuid.uuid4().hex[:8]}", lease_seconds=60)
    assert outcome["status"] == "done"
    assert outcome["outcome"]["status"] == "waiting_user"
    questions = session.execute(
        select(UserQuestion).where(UserQuestion.run_id == run.id)).scalars().all()
    assert len(questions) == 1  # 无重复问题行
    user_question_events = [e for e in _events(session, run.id)
                            if e.event_type == "user_question"]
    assert len(user_question_events) == 1  # 无重复事件


# ---------------------------------------------------------------- 计量接入


def _sse_body(content: str) -> bytes:
    chunks = [
        {"id": "chatcmpl-conv", "model": "deepseek-v4.1-flash",
         "choices": [{"delta": {"role": "assistant"}, "index": 0}],
         "usage": {"prompt_tokens": 10, "completion_tokens": 3, "total_tokens": 13,
                   "prompt_cache_hit_tokens": 0, "prompt_cache_miss_tokens": 10}},
        {"id": "chatcmpl-conv", "choices": [{"delta": {"content": content}, "index": 0}]},
        {"id": "chatcmpl-conv", "choices": [{"delta": {}, "finish_reason": "stop", "index": 0}]},
    ]
    parts = [f"data: {json.dumps(c, ensure_ascii=False)}\n\n".encode() for c in chunks]
    parts.append(b"data: [DONE]\n\n")
    return b"".join(parts)


def test_metered_chat_default_factory_records_calls(env, saver, monkeypatch):
    """默认 chat_factory 走计量路径（MockTransport）：model_calls 落行。"""
    from app.modules.agent.tools import make_metered_chat
    from app.modules.models.model_entry import CallContext

    session, provider, revision, user = (
        env["session"], env["provider"], env["revision"], env["user"])

    def handler(request: httpx.Request) -> httpx.Response:
        async def gen():
            yield _sse_body("计量回答。")
        return httpx.Response(200, content=gen())

    def factory(*, actor, run, tools):
        # 与默认工厂同一入参，仅注入 MockTransport
        return make_metered_chat(
            get_session_factory(),
            context=CallContext(purpose="chat", user_id=run.owner_user_id,
                                is_system=False, task_ref=run.id),
            tools=tools, transport=httpx.MockTransport(handler))

    monkeypatch.setattr(agent_runner, "chat_factory", factory)
    cid = env["new_conversation"]()
    result = submit_message(session, conversation_id=cid,
                            owner_user_id=user.id, content="查订单")
    _drain_jobs(saver, session)

    run = _run(session, result["run_id"])
    assert run.status == "succeeded" and run.output == {"answer": "计量回答。"}
    rows = session.execute(
        select(pmodels.ModelCall).where(pmodels.ModelCall.provider_id == provider.id)
    ).scalars().all()
    assert len(rows) == 1
    assert rows[0].step_ref == "agent-round-1" and rows[0].task_ref == run.id
    assert rows[0].provider_revision_id == revision.id


def _sse_tool_call_ask() -> bytes:
    """ask_user 工具调用轮的流式响应（首片 id+name、后续片 arguments 分片）。"""
    args = json.dumps(
        {"question": "要明细还是摘要？", "choices": ["明细", "摘要"]},
        ensure_ascii=False)
    chunks = [
        {"id": "chatcmpl-conv", "model": "deepseek-v4.1-flash",
         "choices": [{"delta": {"role": "assistant"}, "index": 0}],
         "usage": {"prompt_tokens": 12, "completion_tokens": 4, "total_tokens": 16,
                   "prompt_cache_hit_tokens": 0, "prompt_cache_miss_tokens": 12}},
        {"id": "chatcmpl-conv", "choices": [{"delta": {"tool_calls": [
            {"index": 0, "id": "call-ask-1", "type": "function",
             "function": {"name": "ask_user", "arguments": ""}}]}, "index": 0}]},
        {"id": "chatcmpl-conv", "choices": [{"delta": {"tool_calls": [
            {"index": 0, "function": {"name": "", "arguments": args}}]}, "index": 0}]},
        {"id": "chatcmpl-conv",
         "choices": [{"delta": {}, "finish_reason": "tool_calls", "index": 0}]},
    ]
    parts = [f"data: {json.dumps(c, ensure_ascii=False)}\n\n".encode() for c in chunks]
    parts.append(b"data: [DONE]\n\n")
    return b"".join(parts)


def test_resume_keeps_pinned_model_across_pointer_switch(env, saver, monkeypatch):
    """A12/P10-04：指针切换只影响新任务——旧任务用启动瞬间的快照。

    运行首个执行时段固定修订/价格并随运行持久化；等待用户期间管理员切换
    指针（新配置修订 + 新价格修订），恢复续跑不得回落当前指针（重建工厂
    只靠闭包记忆 pinned 时会重新解析指针，中途换模型/换价）；之后的新任务
    才取新指针值。
    """
    session, provider, revision, user = (
        env["session"], env["provider"], env["revision"], env["user"])
    real_make = agent_runner.make_metered_chat
    served: list[bytes] = []

    def handler(request: httpx.Request) -> httpx.Response:
        async def gen():
            # 第 1 次请求：ask_user 工具调用；此后每次：直接回答
            body = _sse_tool_call_ask() if not served else _sse_body("按明细完成。")
            served.append(body)
            yield body
        return httpx.Response(200, content=gen())

    def make_with_transport(*args, **kwargs):
        kwargs["transport"] = httpx.MockTransport(handler)
        return real_make(*args, **kwargs)

    monkeypatch.setattr(agent_runner, "make_metered_chat", make_with_transport)

    cid = env["new_conversation"]()
    result = submit_message(session, conversation_id=cid,
                            owner_user_id=user.id, content="查订单")
    _drain_jobs(saver, session)
    run = _run(session, result["run_id"])
    assert run.status == "waiting_user"
    question = session.execute(
        select(UserQuestion).where(UserQuestion.run_id == run.id)).scalar_one()

    def _call_rows(run_id: str) -> list:
        return list(session.execute(
            select(pmodels.ModelCall).where(pmodels.ModelCall.task_ref == run_id)
            .order_by(pmodels.ModelCall.started_at, pmodels.ModelCall.attempt_no)
        ).scalars().all())

    first_round = _call_rows(run.id)
    assert len(first_round) == 1
    assert first_round[0].provider_revision_id == revision.id

    # 等待期间切换指针：新配置修订（不同 base_url）+ 新价格修订
    revision2 = svc.add_config_revision(
        session, provider_id=provider.id, base_url="https://model2.invalid.example",
        model="deepseek-v4.1-flash", timeout_ms=15_000, max_retries=0,
        api_key=f"sk-synthetic-{uuid.uuid4().hex}")
    price2 = svc.add_price_revision(
        session, provider_id=provider.id, model="deepseek-v4.1-flash",
        currency="USD", unit_tokens=1_000_000, input_mode="uniform",
        input_price=Decimal("0.4"), output_price=Decimal("1.6"))
    svc.set_selection(session, provider_revision_id=revision2.id,
                      price_revision_id=price2.id)
    session.commit()

    accept_conversation_answer(session, conversation_id=cid,
                               question_id=question.id,
                               owner_user_id=user.id, answer="明细")
    _drain_jobs(saver, session)
    run = _run(session, result["run_id"])
    assert run.status == "succeeded"
    assert run.output == {"answer": "按明细完成。"}

    # 旧任务两轮全部留在启动时固定的修订与价格上（不回落切换后的指针）
    prices = session.execute(
        select(pmodels.PriceRevision)
        .where(pmodels.PriceRevision.provider_id == provider.id)
        .order_by(pmodels.PriceRevision.revision_no)).scalars().all()
    assert len(prices) == 2  # fixture 原 cache_split 价格 + 新 uniform 价格
    old_rows = _call_rows(run.id)
    assert len(old_rows) == 2
    assert {r.provider_revision_id for r in old_rows} == {revision.id}
    assert {r.price_revision_id for r in old_rows} == {prices[0].id}

    # 切换后的新任务取新指针值
    result2 = submit_message(session, conversation_id=cid,
                             owner_user_id=user.id, content="再查一遍")
    _drain_jobs(saver, session)
    run2 = _run(session, result2["run_id"])
    assert run2.status == "succeeded"
    new_rows = _call_rows(run2.id)
    assert len(new_rows) == 1
    assert new_rows[0].provider_revision_id == revision2.id
    assert new_rows[0].price_revision_id == prices[1].id


# ---------------------------------------------------------------- 队列语义


def test_resume_job_outcome_flow(env, saver, monkeypatch):
    """恢复任务返回值区分 waiting_user（连环问）与 executed。"""
    session, user = env["session"], env["user"]
    monkeypatch.setattr(agent_runner, "chat_factory", _scripted_chat([
        AgentTurnResult(ok=True, content="", tool_calls=[
            ToolCallAggregated(id="ask1", name="ask_user", arguments=json.dumps({
                "question": "第一问？", "choices": ["a", "b"]}))]),
        AgentTurnResult(ok=True, content="", tool_calls=[
            ToolCallAggregated(id="ask2", name="ask_user", arguments=json.dumps({
                "question": "第二问？", "choices": ["c", "d"]}))]),
        AgentTurnResult(ok=True, content="两次追问后完成。"),
    ]))
    cid = env["new_conversation"]()
    result = submit_message(session, conversation_id=cid,
                            owner_user_id=user.id, content="看订单")
    _drain_jobs(saver, session)
    run = _run(session, result["run_id"])
    assert run.status == "waiting_user"
    questions = session.execute(
        select(UserQuestion).where(UserQuestion.run_id == run.id)
        .order_by(UserQuestion.sequence_no)).scalars().all()
    assert len(questions) == 1

    accept_conversation_answer(session, conversation_id=cid,
                               question_id=questions[0].id,
                               owner_user_id=user.id, answer="a")
    _drain_jobs(saver, session)
    run = _run(session, result["run_id"])
    assert run.status == "waiting_user"  # 连环第二问
    questions = session.execute(
        select(UserQuestion).where(UserQuestion.run_id == run.id)
        .order_by(UserQuestion.sequence_no)).scalars().all()
    assert [q.sequence_no for q in questions] == [1, 2]
    assert questions[1].status == "open"

    accept_conversation_answer(session, conversation_id=cid,
                               question_id=questions[1].id,
                               owner_user_id=user.id, answer="d")
    _drain_jobs(saver, session)
    run = _run(session, result["run_id"])
    assert run.status == "succeeded"
    assert run.output == {"answer": "两次追问后完成。"}
    assert all(q.status == "answered" for q in questions)
    resolved = [e for e in _events(session, run.id)
                if e.event_type == "user_question_resolved"]
    assert len(resolved) == 2


# ---------------------------------------------------------------- 收敛与工厂契约


def test_default_chat_factory_passes_session_factory(env):
    """P05-05 真实链路回归：默认工厂必须传会话工厂而非会话实例。

    make_metered_chat 每轮 session_factory() 开短会话；传实例首轮即抛
    'Session' object is not callable，且 chat 注入测试覆盖不到该路径。
    """
    session, user = env["session"], env["user"]
    cid = env["new_conversation"]()
    result = submit_message(session, conversation_id=cid,
                            owner_user_id=user.id, content="查订单")
    run = _run(session, result["run_id"])
    from app.modules.tools.authorization import unrestricted_actor

    chat = agent_runner._default_chat_factory(
        actor=unrestricted_actor(), run=run, tools=[])
    # 工厂产物首轮调用即应能打开会话：抛 TypeError 说明传的是会话实例
    try:
        chat([{"role": "user", "content": "ping"}])
    except TypeError:
        pytest.fail("默认工厂把会话实例传给了 make_metered_chat（应传工厂）")
    except Exception:
        pass  # 假 Provider 不可达即可，仅验证 session_factory 契约


def test_worker_job_exhaustion_converges_orphaned_run(env, saver, monkeypatch):
    """P05-05 真实链路回归：任务耗尽重试后须收敛未终态的 Run。

    执行器异常逃逸时 Run 可能停在 running——不收敛会永久占用会话串行窗口。
    """
    session, user = env["session"], env["user"]

    def boom(*, actor, run, tools):
        raise RuntimeError("执行器缺陷")

    monkeypatch.setattr(agent_runner, "chat_factory", boom)
    cid = env["new_conversation"]()
    result = submit_message(session, conversation_id=cid,
                            owner_user_id=user.id, content="查订单")
    run_id = result["run_id"]

    # 失败入队 → 重跑重试 → 耗尽 → 收敛 failed（真实 Worker 循环路径）
    dispositions = []
    worker = f"conv-{uuid.uuid4().hex[:8]}"
    for _ in range(12):  # max_attempts=3 → requeued×2 + failed；上限防御
        outcome = run_worker_once(saver, worker, lease_seconds=60)
        if outcome["status"] == "idle":
            break
        dispositions.append(outcome.get("disposition") or outcome["status"])
        session.commit()
        session.expire_all()
        if _run(session, run_id).status == "failed":
            break
    run = _run(session, run_id)
    assert run.status == "failed", f"dispositions={dispositions}"
    assert run.error["code"] == "worker_job_failed"
    assert "执行器缺陷" in run.error["detail"]
    errors = [e for e in _events(session, run_id) if e.event_type == "error"]
    assert len(errors) == 1 and errors[0].payload["code"] == "worker_job_failed"

    # 收敛后会话串行窗口放行
    second = submit_message(session, conversation_id=cid,
                            owner_user_id=user.id, content="再来一轮")
    assert second["run_id"] != run_id


# ---------------------------------------------------------------- 过程事件（P10-05）


def test_tool_calls_emit_process_events(env, saver, monkeypatch):
    """对话内工具调用发布 tool_started/tool_completed，过程行有业务摘要。

    效果图过程行为“查询订单 · 返回 1 条”——此前对话运行只发 run_started/
    run_finished，过程组展开后是空的。事件与技能子运行同名同义；重放按
    (run, call_id) 幂等，不产生重复过程行。
    """
    session, user = env["session"], env["user"]
    # 测试用户授权客户 1/3（30 号订单属客户 27，越权压空）；取授权内客户 1 得 1 行
    monkeypatch.setattr(agent_runner, "chat_factory", _scripted_chat([
        AgentTurnResult(ok=True, content="", tool_calls=[
            ToolCallAggregated(id="q1", name="query_database", arguments=json.dumps({
                "resource": "customers", "filters": [
                    {"field": "id", "op": "eq", "value": 1}], "limit": 1}))]),
        AgentTurnResult(ok=True, content="客户 1 已查到。"),
    ]))
    cid = env["new_conversation"]()
    result = submit_message(session, conversation_id=cid,
                            owner_user_id=user.id, content="查客户 1")
    _drain_jobs(saver, session)

    run = _run(session, result["run_id"])
    assert run.status == "succeeded"
    events = _events(session, run.id)
    started = [e for e in events if e.event_type == "tool_started"]
    completed = [e for e in events if e.event_type == "tool_completed"]
    assert len(started) == 1 and len(completed) == 1
    # 业务名带资源中文名；摘要为“返回 N 条”（真实查询经 DB2Rest）
    assert started[0].payload["label"] == "查询客户"
    assert started[0].payload["call_id"] == "q1"
    assert started[0].payload["tool"] == "query_database"
    assert completed[0].payload["status"] == "ok"
    assert completed[0].payload["result_summary"] == "返回 1 条"
    # 事件顺序：开始 → 工具开始 → 工具完成 → 收尾
    types = [e.event_type for e in events]
    assert types.index("tool_started") < types.index("tool_completed")
    assert types[-1] == "run_finished"


def test_tool_events_idempotent_on_replay(env, saver, monkeypatch):
    """同一调用重放（接管/节点重跑）不重复发布过程事件。"""
    session, user = env["session"], env["user"]
    monkeypatch.setattr(agent_runner, "chat_factory", _scripted_chat([
        AgentTurnResult(ok=True, content="", tool_calls=[
            ToolCallAggregated(id="q1", name="query_database", arguments=json.dumps({
                "resource": "orders", "limit": 1}))]),
        AgentTurnResult(ok=True, content="完成。"),
    ]))
    cid = env["new_conversation"]()
    result = submit_message(session, conversation_id=cid,
                            owner_user_id=user.id, content="查订单")
    _drain_jobs(saver, session)
    run_id = result["run_id"]

    # 模拟重放：同一 run、同一 call_id 再走一遍包装器
    from app.modules.conversations.agent_runner import _with_tool_events

    executor = _with_tool_events(run_id, lambda name, arguments, call_id="": "{}")
    executor("query_database", json.dumps({"resource": "orders"}), "q1")
    session.commit()
    session.expire_all()
    events = _events(session, run_id)
    assert sum(1 for e in events if e.event_type == "tool_started") == 1
    assert sum(1 for e in events if e.event_type == "tool_completed") == 1


def test_tool_failure_recorded_as_failed_step(env, saver, monkeypatch):
    """工具失败（结构化错误）如实标记失败步骤，摘要不伪装成功。"""
    session, user = env["session"], env["user"]
    monkeypatch.setattr(agent_runner, "chat_factory", _scripted_chat([
        AgentTurnResult(ok=True, content="", tool_calls=[
            ToolCallAggregated(id="b1", name="query_database", arguments=json.dumps({
                "resource": "no_such_resource"}))]),
        AgentTurnResult(ok=True, content="查询资源不存在，已如实告知。"),
    ]))
    cid = env["new_conversation"]()
    result = submit_message(session, conversation_id=cid,
                            owner_user_id=user.id, content="查不存在的资源")
    _drain_jobs(saver, session)

    events = _events(session, result["run_id"])
    completed = [e for e in events if e.event_type == "tool_completed"]
    assert len(completed) == 1
    assert completed[0].payload["status"] == "failed"
    assert completed[0].payload["result_summary"] == "查询失败"


# ---------------------------------------------------------------- 停止（P05-07）


def _request_cancel(session, run_id: str) -> None:
    """测试辅助：直接落取消请求（等价停止端点对 running 运行的处理）。"""
    import datetime as _dt

    session.execute(Run.__table__.update().where(Run.id == run_id).values(
        cancel_requested_at=_dt.datetime.utcnow()))
    session.commit()


def test_stop_waiting_user_cancels_question_and_releases_serial(env, saver, monkeypatch):
    """等待回答时停止：问题失效、运行终态取消、终态后拒绝再停、串行放行。"""
    session, user = env["session"], env["user"]
    monkeypatch.setattr(agent_runner, "chat_factory", _scripted_chat([
        AgentTurnResult(ok=True, content="", tool_calls=[
            ToolCallAggregated(id="ask1", name="ask_user", arguments=json.dumps({
                "question": "要明细还是摘要？", "choices": ["明细", "摘要"]}))]),
    ]))
    cid = env["new_conversation"]()
    result = submit_message(session, conversation_id=cid,
                            owner_user_id=user.id, content="看订单")
    _drain_jobs(saver, session)
    run_id = result["run_id"]
    assert _run(session, run_id).status == "waiting_user"
    question = session.execute(
        select(UserQuestion).where(UserQuestion.run_id == run_id)).scalar_one()

    stopped = stop_conversation(session, conversation_id=cid, owner_user_id=user.id)
    assert stopped == {"conversation_id": cid, "run_id": run_id,
                       "status": "cancelled", "child_runs": {}}
    session.expire_all()
    assert _run(session, run_id).status == "cancelled"
    assert session.get(UserQuestion, question.id).status == "cancelled"  # 旧问题失效
    assert any(e.event_type == "run_finished" and e.payload["status"] == "cancelled"
               for e in _events(session, run_id))
    # 运行已终态取消：不再是进行中的任务，停止被明确拒绝
    # （_cancel_locked_run 的幂等分支服务于并发持锁窗口）
    with pytest.raises(StopRejected):
        stop_conversation(session, conversation_id=cid, owner_user_id=user.id)
    # 取消后旧问题不能再被回答（A09：先取消者获胜）
    with pytest.raises(AnswerRejected):
        accept_conversation_answer(session, conversation_id=cid,
                                   question_id=question.id,
                                   owner_user_id=user.id, answer="明细")
    # 会话串行窗口放行
    assert submit_message(session, conversation_id=cid,
                          owner_user_id=user.id, content="下一轮")["run_id"] != run_id


def test_stop_queued_run_cancels_job_before_worker(env, saver, monkeypatch):
    """排队中停止：任务作废不被领取，运行终态取消。"""
    session, user = env["session"], env["user"]
    monkeypatch.setattr(agent_runner, "chat_factory", _scripted_chat([
        AgentTurnResult(ok=True, content="不应执行")]))
    cid = env["new_conversation"]()
    result = submit_message(session, conversation_id=cid,
                            owner_user_id=user.id, content="跑一下")

    assert stop_conversation(session, conversation_id=cid,
                             owner_user_id=user.id)["status"] == "cancelled"
    session.expire_all()
    job = session.execute(
        select(Job).where(Job.run_id == result["run_id"])).scalar_one()
    assert job.status == "cancelled"  # 未领取任务作废
    assert _run(session, result["run_id"]).status == "cancelled"
    _drain_jobs(saver, session)  # Worker 不领取已取消任务
    assert _run(session, result["run_id"]).status == "cancelled"
    assert not any(e.event_type == "run_started"
                   for e in _events(session, result["run_id"]))  # 从未执行


def test_stop_running_converges_at_node_boundary(env, saver, monkeypatch):
    """执行中停止：取消请求落在模型调用期间 → 下一节点边界收敛，不再调用模型。"""
    session, user = env["session"], env["user"]
    holder: dict = {}
    calls: list[list[dict]] = []

    def factory(*, actor, run, tools):
        def chat(messages):
            calls.append(list(messages))
            if len(calls) == 1:
                _request_cancel(session, holder["run_id"])  # 停止落在模型调用中
                return AgentTurnResult(ok=True, content="", tool_calls=[
                    ToolCallAggregated(id="q1", name="query_database", arguments=json.dumps(
                        {"resource": "orders", "query": {}}))])
            raise AssertionError("取消后不应再次调用模型")
        return chat

    monkeypatch.setattr(agent_runner, "chat_factory", factory)
    cid = env["new_conversation"]()
    result = submit_message(session, conversation_id=cid,
                            owner_user_id=user.id, content="查询订单")
    holder["run_id"] = result["run_id"]
    _drain_jobs(saver, session)

    run = _run(session, result["run_id"])
    assert run.status == "cancelled"
    assert len(calls) == 1  # 第二轮模型调用未发生（节点边界先取消）
    assert any(e.event_type == "run_finished" and e.payload["status"] == "cancelled"
               for e in _events(session, run.id))


def test_stop_landing_during_interrupt_closes_at_waiting_transition(env, saver, monkeypatch):
    """停止落在中断抛出期间：转等待前复查取消，不留开放问题（竞态关闭）。"""
    from langgraph.errors import GraphInterrupt

    session, user = env["session"], env["user"]
    holder: dict = {}
    real_executor = agent_runner.make_ask_user_executor()

    def executor_with_cancel(name, arguments, call_id=""):
        _request_cancel(session, holder["run_id"])  # 停止落在 interrupt 抛出前
        try:
            return real_executor(name, arguments, call_id)  # 正常路径：抛 GraphInterrupt
        except GraphInterrupt:
            raise

    monkeypatch.setattr(agent_runner, "make_ask_user_executor",
                        lambda **kwargs: executor_with_cancel)
    monkeypatch.setattr(agent_runner, "chat_factory", _scripted_chat([
        AgentTurnResult(ok=True, content="", tool_calls=[
            ToolCallAggregated(id="ask1", name="ask_user", arguments=json.dumps({
                "question": "要明细还是摘要？", "choices": ["明细", "摘要"]}))]),
    ]))
    cid = env["new_conversation"]()
    result = submit_message(session, conversation_id=cid,
                            owner_user_id=user.id, content="看订单")
    holder["run_id"] = result["run_id"]
    _drain_jobs(saver, session)

    run = _run(session, result["run_id"])
    assert run.status == "cancelled"
    # 不留下开放问题（等待转换被取消请求关闭）
    questions = session.execute(
        select(UserQuestion).where(UserQuestion.run_id == run.id)).scalars().all()
    assert questions == []
    assert any(e.event_type == "run_finished" and e.payload["status"] == "cancelled"
               for e in _events(session, run.id))


def test_stop_propagates_to_child_runs(env, saver, monkeypatch):
    """停止传播：未终态子运行（waiting_user/queued）一并取消，子问题失效。"""
    session, user = env["session"], env["user"]
    monkeypatch.setattr(agent_runner, "chat_factory", _scripted_chat([
        AgentTurnResult(ok=True, content="", tool_calls=[
            ToolCallAggregated(id="ask1", name="ask_user", arguments=json.dumps({
                "question": "要明细还是摘要？", "choices": ["明细", "摘要"]}))]),
    ]))
    cid = env["new_conversation"]()
    result = submit_message(session, conversation_id=cid,
                            owner_user_id=user.id, content="看订单")
    _drain_jobs(saver, session)
    parent_id = result["run_id"]

    # 合成两个未终态子运行（P06/P07 技能运行形态）：waiting_user（带开放问题）与 queued
    child_waiting = Run(id=f"{parent_id[:20]}cw", kind="workflow_run",
                        status="waiting_user", mode="formal",
                        owner_user_id=user.id, parent_task_id=parent_id)
    child_queued = Run(id=f"{parent_id[:20]}cq", kind="workflow_run",
                       status="queued", mode="formal",
                       owner_user_id=user.id, parent_task_id=parent_id)
    session.add_all([child_waiting, child_queued])
    session.flush()
    session.add(UserQuestion(
        id=f"{child_waiting.id}:ask:1", run_id=child_waiting.id,
        task_id=child_waiting.id, node_id="ask", sequence_no=1,
        owner_user_id=user.id, kind="text", question_text="子运行问题？",
        status="open", interrupt_id="ask:1"))
    session.commit()

    stopped = stop_conversation(session, conversation_id=cid, owner_user_id=user.id)
    assert stopped["status"] == "cancelled"
    assert stopped["child_runs"] == {child_waiting.id: "cancelled",
                                     child_queued.id: "cancelled"}
    session.expire_all()
    assert _run(session, child_waiting.id).status == "cancelled"
    assert _run(session, child_queued.id).status == "cancelled"
    child_question = session.execute(select(UserQuestion).where(
        UserQuestion.run_id == child_waiting.id)).scalar_one()
    assert child_question.status == "cancelled"  # 子问题一并失效
    assert any(e.event_type == "run_finished" and e.payload["status"] == "cancelled"
               for e in _events(session, child_waiting.id))


def test_stop_rejected_after_answer_submitted(env, saver, monkeypatch):
    """答案已提交（恢复任务排队中）：取消不再生效，先回答者获胜。"""
    session, user = env["session"], env["user"]
    monkeypatch.setattr(agent_runner, "chat_factory", _scripted_chat([
        AgentTurnResult(ok=True, content="", tool_calls=[
            ToolCallAggregated(id="ask1", name="ask_user", arguments=json.dumps({
                "question": "要明细还是摘要？", "choices": ["明细", "摘要"]}))]),
        AgentTurnResult(ok=True, content="已按明细处理。"),
    ]))
    cid = env["new_conversation"]()
    result = submit_message(session, conversation_id=cid,
                            owner_user_id=user.id, content="看订单")
    _drain_jobs(saver, session)
    run_id = result["run_id"]
    question = session.execute(
        select(UserQuestion).where(UserQuestion.run_id == run_id)).scalar_one()
    assert accept_conversation_answer(session, conversation_id=cid,
                                      question_id=question.id,
                                      owner_user_id=user.id,
                                      answer="明细")["status"] == "accepted"

    with pytest.raises(StopRejected):
        stop_conversation(session, conversation_id=cid, owner_user_id=user.id)
    assert _run(session, run_id).status == "waiting_user"  # 未被停止破坏

    _drain_jobs(saver, session)
    assert _run(session, run_id).status == "succeeded"  # 答案路径照常完成


def test_stop_without_active_run_rejected(env):
    """没有进行中的任务：停止被明确拒绝。"""
    session, user = env["session"], env["user"]
    cid = env["new_conversation"]()
    with pytest.raises(StopRejected):
        stop_conversation(session, conversation_id=cid, owner_user_id=user.id)


def test_stop_terminal_run_rejected(env, saver, monkeypatch):
    """已成功的运行不能再停止（终态不可取消）。"""
    session, user = env["session"], env["user"]
    monkeypatch.setattr(agent_runner, "chat_factory", _scripted_chat([
        AgentTurnResult(ok=True, content="完成。")]))
    cid = env["new_conversation"]()
    result = submit_message(session, conversation_id=cid,
                            owner_user_id=user.id, content="跑完")
    _drain_jobs(saver, session)
    assert _run(session, result["run_id"]).status == "succeeded"
    with pytest.raises(StopRejected):
        stop_conversation(session, conversation_id=cid, owner_user_id=user.id)


def test_empty_final_answer_fails_with_empty_result(env, saver, monkeypatch):
    """空结果区分（P05-07）：无工具调用且空内容 → failed(empty_result)，不落空 assistant 消息。"""
    session, user = env["session"], env["user"]
    monkeypatch.setattr(agent_runner, "chat_factory", _scripted_chat([
        AgentTurnResult(ok=True, content="   ")]))
    cid = env["new_conversation"]()
    result = submit_message(session, conversation_id=cid,
                            owner_user_id=user.id, content="空跑")
    _drain_jobs(saver, session)

    run = _run(session, result["run_id"])
    assert run.status == "failed" and run.error["code"] == "empty_result"
    assistant = [m for m in list_messages(session, cid, owner_user_id=user.id)
                 if m.role == "assistant"]
    assert assistant == []  # 不以成功/空消息伪造结果
    assert any(e.event_type == "error" and e.payload["code"] == "empty_result"
               for e in _events(session, run.id))


def test_resume_job_rechecks_cancel_request(env, saver, monkeypatch):
    """恢复点取消复查：答案已接受但停止先到 → 恢复任务不调度新节点，直接收敛取消。"""
    session, user = env["session"], env["user"]
    monkeypatch.setattr(agent_runner, "chat_factory", _scripted_chat([
        AgentTurnResult(ok=True, content="", tool_calls=[
            ToolCallAggregated(id="ask1", name="ask_user", arguments=json.dumps({
                "question": "要明细还是摘要？", "choices": ["明细", "摘要"]}))]),
        AgentTurnResult(ok=True, content="不应执行"),
    ]))
    cid = env["new_conversation"]()
    result = submit_message(session, conversation_id=cid,
                            owner_user_id=user.id, content="看订单")
    _drain_jobs(saver, session)
    run_id = result["run_id"]
    question = session.execute(
        select(UserQuestion).where(UserQuestion.run_id == run_id)).scalar_one()
    assert accept_conversation_answer(session, conversation_id=cid,
                                      question_id=question.id,
                                      owner_user_id=user.id,
                                      answer="明细")["status"] == "accepted"

    # 恢复任务仍在队列、运行已回 waiting_user：先落取消请求再让 Worker 领取
    _request_cancel(session, run_id)
    _drain_jobs(saver, session)
    run = _run(session, run_id)
    assert run.status == "cancelled"  # 恢复点复查取消 → 不再执行图
    assert any(e.event_type == "run_finished" and e.payload["status"] == "cancelled"
               for e in _events(session, run.id))


def test_resume_budget_excludes_user_wait_time(env, saver, monkeypatch):
    """等待用户回答的时钟时间不计入执行预算（P05-07）。

    started_monotonic 随状态跨 waiting_user 持久化——若恢复时不按执行时段
    重置，用户回答稍晚（超过 total_budget_seconds），恢复即在节点边界触发
    time_limit_exceeded。预算收缩到 2s，等待 3s 后恢复必须照常完成。
    """
    from app.modules.agent import loop as agent_loop
    from app.modules.agent.loop import AgentLimits

    monkeypatch.setattr(agent_loop, "AgentLimits",
                        lambda: AgentLimits(total_budget_seconds=2.0))
    session, user = env["session"], env["user"]
    monkeypatch.setattr(agent_runner, "chat_factory", _scripted_chat([
        AgentTurnResult(ok=True, content="", tool_calls=[
            ToolCallAggregated(id="ask1", name="ask_user", arguments=json.dumps({
                "question": "要明细还是摘要？", "choices": ["明细", "摘要"]}))]),
        AgentTurnResult(ok=True, content="明细已就绪。"),
    ]))
    cid = env["new_conversation"]()
    result = submit_message(session, conversation_id=cid,
                            owner_user_id=user.id, content="看订单")
    _drain_jobs(saver, session)
    run_id = result["run_id"]
    question = session.execute(
        select(UserQuestion).where(UserQuestion.run_id == run_id)).scalar_one()
    assert _run(session, run_id).status == "waiting_user"

    time.sleep(3.0)  # 模拟用户思考：超过 2s 预算（不含此等待的语义才正确）
    assert accept_conversation_answer(session, conversation_id=cid,
                                      question_id=question.id,
                                      owner_user_id=user.id,
                                      answer="明细")["status"] == "accepted"
    _drain_jobs(saver, session)

    run = _run(session, run_id)
    assert run.status == "succeeded"  # 恢复时段重置预算起点，不因等待超时
    assert run.output == {"answer": "明细已就绪。"}
    assert any(e.event_type == "user_question_resolved"
               for e in _events(session, run.id))


def test_takeover_resume_budget_excludes_dead_window(env, saver, monkeypatch):
    """运行中 Worker 死亡：接管续跑是新执行时段，死亡等待不计预算（P10-02/A16）。

    租约 = max(worker_lease_seconds, 预算+60) ≥ 预算。若接管续跑不重置
    started_monotonic，原进程死亡到租约失效的等待必然耗尽预算，恢复即在
    节点边界触发 time_limit_exceeded——强杀接管沦为必败（实测踩中：
    接管任务成功、运行失败 time_limit）。预算收缩到 2s：第一段在工具
    节点后崩溃（异常逃逸 → 任务回队列），死亡窗口 3s 后由新"Worker"
    领取，必须照常续跑完成且不重复执行。
    """
    from app.modules.agent import loop as agent_loop
    from app.modules.agent.loop import AgentLimits

    monkeypatch.setattr(agent_loop, "AgentLimits",
                        lambda: AgentLimits(total_budget_seconds=2.0))
    session, user = env["session"], env["user"]
    calls: list[int] = []

    def crashing_factory(*, actor, run, tools):
        def chat(messages):
            calls.append(1)
            if len(calls) == 1:
                return AgentTurnResult(ok=True, content="", tool_calls=[
                    ToolCallAggregated(id="q1", name="query_database",
                                       arguments=json.dumps(
                                           {"resource": "orders", "query": {}}))])
            raise RuntimeError("模拟进程强杀：第二轮模型调用中途死亡")
        return chat

    monkeypatch.setattr(agent_runner, "chat_factory", crashing_factory)
    cid = env["new_conversation"]()
    result = submit_message(session, conversation_id=cid,
                            owner_user_id=user.id, content="查询订单")
    run_id = result["run_id"]
    outcome = run_worker_once(saver, "worker-killed")  # 第一段：中途异常逃逸
    assert outcome["status"] == "error"
    assert outcome["disposition"] == "requeued"  # 任务可被接管
    session.commit()
    session.expire_all()
    assert _run(session, run_id).status == "running"  # 未收敛，等待接管

    time.sleep(3.0)  # 模拟死亡到租约失效的窗口：超过 2s 预算

    resumed: list[list[dict]] = []

    def takeover_factory(*, actor, run, tools):
        def chat(messages):
            resumed.append(list(messages))
            return AgentTurnResult(ok=True, content="订单已就绪。")
        return chat

    monkeypatch.setattr(agent_runner, "chat_factory", takeover_factory)
    _drain_jobs(saver, session)  # 接管 Worker 领取（attempt 2）续跑

    run = _run(session, run_id)
    assert run.status == "succeeded"  # 接管时段重置预算起点，不因死亡窗口超时
    assert run.output == {"answer": "订单已就绪。"}
    assert len(calls) == 2  # 崩溃段两轮：工具决策 + 死亡轮，接管不重跑
    assert len(resumed) == 1  # 接管段只补一轮模型调用
    assert any(m.get("role") == "tool" for m in resumed[0])  # 从工具结果后续跑
    events = _events(session, run_id)
    seqs = [e.sequence for e in events]
    assert len(seqs) == len(set(seqs))  # 事件不重复
    assert sum(1 for e in events if e.event_type == "run_started") == 1



def test_reconcile_backfills_missing_run_finished(env, saver, monkeypatch):
    """强杀窗口补账（P05 验收）：终态运行缺 run_finished 时 Worker 对账回填。

    终态落库与 run_finished 发布不同事务，进程强杀落在中间会永久丢失事件
    （P05 验收实测踩中：succeeded + assistant 消息在库、run_finished 缺失，
    刷新后过程组停在"已提交"）。对账幂等、status 以运行行为准。
    """
    from app.modules.worker import reconcile_run_finished_events

    session = env["session"]
    user = env["user"]
    monkeypatch.setattr(agent_runner, "chat_factory", _scripted_chat([
        AgentTurnResult(ok=True, content="查询已就绪。")]))
    cid = env["new_conversation"]()

    # succeeded 路径：正常完成后抹掉 run_finished 模拟丢失
    result = submit_message(session, conversation_id=cid,
                            owner_user_id=user.id, content="查询 30 号订单")
    _drain_jobs(saver, session)
    run = _run(session, result["run_id"])
    assert run.status == "succeeded"
    session.execute(delete(RunEvent).where(
        RunEvent.task_id == run.id, RunEvent.event_type == "run_finished"))
    session.commit()

    # cancelled 路径：排队即停（run_finished 与终态同事务），同样抹掉模拟丢失
    second = submit_message(session, conversation_id=cid,
                            owner_user_id=user.id, content="再看一单")
    stop_conversation(session, conversation_id=cid, owner_user_id=user.id)
    assert _run(session, second["run_id"]).status == "cancelled"
    session.execute(delete(RunEvent).where(
        RunEvent.task_id == second["run_id"],
        RunEvent.event_type == "run_finished"))
    session.commit()

    backfilled = reconcile_run_finished_events()
    assert run.id in backfilled
    assert second["run_id"] in backfilled
    assert reconcile_run_finished_events() == []  # 幂等：二次对账无动作

    session.expire_all()
    for run_id, expected in ((run.id, "succeeded"),
                             (second["run_id"], "cancelled")):
        payload = session.execute(
            select(RunEvent.payload).where(
                RunEvent.task_id == run_id,
                RunEvent.event_type == "run_finished")).scalar_one()
        assert payload["status"] == expected


# ---------------------------------------------------------------- F2：停止判定与问题标识（问题 2/11）


def test_stop_allowed_while_second_question_open(env, saver, monkeypatch):
    """连续提问：历史问题已答、当前新问题开放 → 停止必须生效（问题 2）。

    旧判定 any(answered) 把历史已答问题当作取消阻断——第二问开放时也拒绝
    停止。修复口径：只把当前仍开放的问题视为可取消对象；历史已答不阻止。
    """
    session, user = env["session"], env["user"]
    monkeypatch.setattr(agent_runner, "chat_factory", _scripted_chat([
        AgentTurnResult(ok=True, content="", tool_calls=[
            ToolCallAggregated(id="ask1", name="ask_user", arguments=json.dumps({
                "question": "第一问：要明细还是摘要？",
                "choices": ["明细", "摘要"]}))]),
        AgentTurnResult(ok=True, content="", tool_calls=[
            ToolCallAggregated(id="ask2", name="ask_user", arguments=json.dumps({
                "question": "第二问：按哪种格式输出？",
                "choices": ["表格", "文本"]}))]),
        AgentTurnResult(ok=True, content="已按表格输出。"),
    ]))
    cid = env["new_conversation"]()
    result = submit_message(session, conversation_id=cid,
                            owner_user_id=user.id, content="看订单")
    _drain_jobs(saver, session)
    run_id = result["run_id"]
    assert _run(session, run_id).status == "waiting_user"
    q1 = session.execute(
        select(UserQuestion).where(UserQuestion.run_id == run_id)).scalar_one()

    # 回答第一问 → 恢复后提出第二问（第一问成为历史已答）
    accept_conversation_answer(session, conversation_id=cid,
                               question_id=q1.id, owner_user_id=user.id,
                               answer="明细")
    _drain_jobs(saver, session)
    assert _run(session, run_id).status == "waiting_user"
    questions = session.execute(
        select(UserQuestion).where(UserQuestion.run_id == run_id)
        .order_by(UserQuestion.sequence_no)).scalars().all()
    assert len(questions) == 2
    q1, q2 = questions
    assert q1.status == "answered" and q2.status == "open"

    # 第二问开放时停止：必须成功（旧实现 StopRejected“答案已提交”）
    outcome = stop_conversation(session, conversation_id=cid,
                                owner_user_id=user.id)
    assert outcome["status"] == "cancelled"
    session.expire_all()
    assert _run(session, run_id).status == "cancelled"
    assert session.get(UserQuestion, q1.id).status == "answered"  # 历史答案保留
    assert session.get(UserQuestion, q2.id).status == "cancelled"  # 开放问题失效
    assert any(e.event_type == "run_finished"
               and e.payload["status"] == "cancelled"
               for e in _events(session, run_id))


def test_answer_vs_stop_race_on_open_question_exactly_one_wins(
        env, saver, monkeypatch):
    """门禁 2：第二问开放时，回答与停止并发 → 恰一方生效，状态一致。"""
    import threading

    from app.infrastructure.db import get_session_factory

    session, user = env["session"], env["user"]
    monkeypatch.setattr(agent_runner, "chat_factory", _scripted_chat([
        AgentTurnResult(ok=True, content="", tool_calls=[
            ToolCallAggregated(id="ask1", name="ask_user", arguments=json.dumps({
                "question": "第一问：要明细还是摘要？",
                "choices": ["明细", "摘要"]}))]),
        AgentTurnResult(ok=True, content="", tool_calls=[
            ToolCallAggregated(id="ask2", name="ask_user", arguments=json.dumps({
                "question": "第二问：按哪种格式输出？",
                "choices": ["表格", "文本"]}))]),
        AgentTurnResult(ok=True, content="已按选择处理。"),
    ]))
    cid = env["new_conversation"]()
    result = submit_message(session, conversation_id=cid,
                            owner_user_id=user.id, content="看订单")
    run_id = result["run_id"]
    _drain_jobs(saver, session)
    q1 = session.execute(
        select(UserQuestion).where(UserQuestion.run_id == run_id)).scalar_one()
    accept_conversation_answer(session, conversation_id=cid,
                               question_id=q1.id, owner_user_id=user.id,
                               answer="明细")
    _drain_jobs(saver, session)
    questions = session.execute(
        select(UserQuestion).where(UserQuestion.run_id == run_id)
        .order_by(UserQuestion.sequence_no)).scalars().all()
    q2 = questions[1]
    assert q2.status == "open"

    # 线程内只允许用标量实参：user/q2 是绑定主会话的 ORM 实例（可能已过期），
    # 在线程里取属性会经主会话的连接发起懒加载——两个线程同时打同一条
    # pymysql 连接会撞坏包序（Packet sequence number wrong），主会话连接被
    # _force_close 后任何操作都报 InterfaceError(0,'')。
    uid, q2_id = user.id, q2.id

    barrier = threading.Barrier(3)
    outcomes: dict[str, object] = {}

    def answer_tx():
        s = get_session_factory()()
        try:
            barrier.wait()
            outcomes["answer"] = accept_conversation_answer(
                s, conversation_id=cid, question_id=q2_id,
                owner_user_id=uid, answer="表格")
        except BaseException as exc:
            outcomes["answer"] = repr(exc)
        finally:
            s.rollback()
            s.close()

    def stop_tx():
        s = get_session_factory()()
        try:
            barrier.wait()
            outcomes["stop"] = stop_conversation(
                s, conversation_id=cid, owner_user_id=uid)
        except BaseException as exc:
            outcomes["stop"] = repr(exc)
        finally:
            s.rollback()
            s.close()

    threads = [threading.Thread(target=answer_tx),
               threading.Thread(target=stop_tx)]
    for thread in threads:
        thread.start()
    barrier.wait()
    for thread in threads:
        thread.join(timeout=30)
    assert not any(t.is_alive() for t in threads), "竞态未收敛"

    session.rollback()
    session.expire_all()
    run = _run(session, run_id)
    q2_fresh = session.get(UserQuestion, q2.id)
    answer_ok = isinstance(outcomes["answer"], dict)
    stop_ok = isinstance(outcomes["stop"], dict)
    # 恰一方生效（锁序串行化：先提交者获胜）
    assert answer_ok != stop_ok, outcomes
    if answer_ok:
        _drain_jobs(saver, session)
        assert _run(session, run_id).status == "succeeded"
        assert session.get(UserQuestion, q2.id).status == "answered"
    else:
        assert _run(session, run_id).status == "cancelled"
        assert q2_fresh.status == "cancelled"


def test_question_id_stable_across_takeover(env, saver, monkeypatch):
    """门禁 3（对话侧）：答案已受理、恢复未执行时的接管重放不产生幻影行。

    崩溃窗口：问题已 answered、resume 任务排队中，执行入口被重放——
    旧实现按「open 同文本复用」找不到已答行，按数据库最大序号新建第二行
    （幻影 open 行，标识漂移）。修复口径：标识随 interrupt 载荷持久化，
    按标识查回同一行。
    """
    session, user = env["session"], env["user"]
    monkeypatch.setattr(agent_runner, "chat_factory", _scripted_chat([
        AgentTurnResult(ok=True, content="", tool_calls=[
            ToolCallAggregated(id="ask1", name="ask_user", arguments=json.dumps({
                "question": "要明细还是摘要？", "choices": ["明细", "摘要"]}))]),
        AgentTurnResult(ok=True, content="完成。"),
    ]))
    cid = env["new_conversation"]()
    result = submit_message(session, conversation_id=cid,
                            owner_user_id=user.id, content="看订单")
    run_id = result["run_id"]
    _drain_jobs(saver, session)
    original = session.execute(
        select(UserQuestion).where(UserQuestion.run_id == run_id)).scalar_one()
    original_id = original.id

    # 答案已受理（行 answered、resume 任务排队），恢复尚未执行
    accept_conversation_answer(session, conversation_id=cid,
                               question_id=original_id, owner_user_id=user.id,
                               answer="明细")
    # 接管重放执行入口（先于 resume 任务到达）
    from app.infrastructure.db import get_session_factory

    takeover_session = get_session_factory()()
    try:
        outcome = agent_runner.start_conversation_run(saver, takeover_session,
                                                      run_id)
        assert outcome["status"] == "waiting_user"
    finally:
        takeover_session.rollback()
        takeover_session.close()

    session.rollback()
    session.expire_all()
    questions = session.execute(
        select(UserQuestion).where(UserQuestion.run_id == run_id)).scalars().all()
    assert len(questions) == 1, "接管重放产生了幻影问题行"
    assert questions[0].id == original_id and questions[0].status == "answered"

    _drain_jobs(saver, session)  # resume 任务照常消费答案
    assert _run(session, run_id).status == "succeeded"
    questions = session.execute(
        select(UserQuestion).where(UserQuestion.run_id == run_id)).scalars().all()
    assert len(questions) == 1  # 全程唯一问题行
    asked = [e for e in _events(session, run_id)
             if e.event_type == "user_question"]
    resolved = [e for e in _events(session, run_id)
                if e.event_type == "user_question_resolved"]
    assert len(asked) == 1 and len(resolved) == 1
    assert asked[0].payload["question_id"] == original_id
    assert resolved[0].payload["question_id"] == original_id


def test_same_text_questions_keep_distinct_identities(env, saver, monkeypatch):
    """同文本连续两问：两行标识不同、各自可答、解决事件一一对应（问题 11）。

    标识按工具调用派生后，相同问题文本不再共用身份；旧文本匹配在特定
    重放窗口下会混淆两问。
    """
    session, user = env["session"], env["user"]
    same = "同一个问题要哪种？"
    monkeypatch.setattr(agent_runner, "chat_factory", _scripted_chat([
        AgentTurnResult(ok=True, content="", tool_calls=[
            ToolCallAggregated(id="ask1", name="ask_user", arguments=json.dumps({
                "question": same, "choices": ["甲", "乙"]}))]),
        AgentTurnResult(ok=True, content="", tool_calls=[
            ToolCallAggregated(id="ask2", name="ask_user", arguments=json.dumps({
                "question": same, "choices": ["甲", "乙"]}))]),
        AgentTurnResult(ok=True, content="两问都已处理。"),
    ]))
    cid = env["new_conversation"]()
    result = submit_message(session, conversation_id=cid,
                            owner_user_id=user.id, content="看订单")
    run_id = result["run_id"]
    _drain_jobs(saver, session)
    q_first = session.execute(
        select(UserQuestion).where(UserQuestion.run_id == run_id)).scalar_one()

    accept_conversation_answer(session, conversation_id=cid,
                               question_id=q_first.id, owner_user_id=user.id,
                               answer="甲")
    _drain_jobs(saver, session)
    questions = session.execute(
        select(UserQuestion).where(UserQuestion.run_id == run_id)
        .order_by(UserQuestion.sequence_no)).scalars().all()
    assert len(questions) == 2, "同文本第二问未形成独立问题行"
    q_first, q_second = questions
    assert q_first.id != q_second.id  # 标识按调用派生，天然区分
    assert q_first.status == "answered" and q_second.status == "open"

    accept_conversation_answer(session, conversation_id=cid,
                               question_id=q_second.id, owner_user_id=user.id,
                               answer="乙")
    _drain_jobs(saver, session)
    assert _run(session, run_id).status == "succeeded"
    resolved = [e.payload["question_id"] for e in _events(session, run_id)
                if e.event_type == "user_question_resolved"]
    assert sorted(resolved) == sorted([q_first.id, q_second.id])
