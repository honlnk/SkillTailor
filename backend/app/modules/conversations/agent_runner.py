"""P05-03 对话任务执行器：Worker 侧驱动 agent 图到完成或等待用户。

- start_conversation_run：执行 conversation_run 任务。先按 Run 状态与 checkpoint
  实际进度对账（终态回放 / 已停 interrupt 收敛 waiting_user / 已完成未落库收敛
  succeeded / 中途崩溃续跑），全新执行时初始消息 = 系统说明 + 会话历史 + 本轮
  用户输入；
- execute_conversation_resume_job：执行 conversation_resume 任务（答案已由
  accept_conversation_answer 落库）。只有"有效 interrupt"才恢复——checkpoint
  存在待恢复 interrupt 且其问题文本与目标问题行一致；失效即 fail-closed 终态失败；
- 问题持久化在 invoke 之后按 checkpoint 待恢复 interrupt 幂等落库（open 同题
  复用，否则按序号新建 run:agent-ask:N）并发布 user_question 事件——工具执行器
  零数据库副作用，任何重放路径都不产生重复问题行；
- 完成：final_answer 落 assistant 消息 + Run succeeded + run_finished 事件；
  触达限制/模型错误 → Run failed + error 事件；空 final_answer → failed
  （empty_result，不允许以成功状态携带空结果，P05-07）；
  取消（P05-07）：图构建注入 cancel_check（读 runs.cancel_requested_at，
  节点边界检查），STOP_CANCELLED → cancelled；任务执行入口（start/resume）
  与 waiting_user 转换前复查取消请求——停止与提问/恢复竞态时以先落库者为准。
- 已知取舍：多工具并行 ask_user 一次产生多个待回答问题不在本期范围（工具说明
  已约束一次只问一件事）；计量 step_ref=agent-round-N 以单次任务执行为周期计数，
  start/resume 任务的轮次各自从 1 起，task_ref=run_id 保证计量行归属不混淆。
"""

from __future__ import annotations

import datetime as dt
import json
import time

from langgraph.types import Command
from sqlalchemy import func, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.modules.agent import (
    STOP_CANCELLED,
    STOP_COMPLETED,
    AgentState,
    build_agent_graph,
)
from app.modules.agent.tools import (
    ASK_TOOL,
    QUERY_TOOL,
    build_system_prompt,
    build_tool_schemas,
    make_ask_user_executor,
    make_metered_chat,
    make_query_executor,
)
from app.modules.conversations.models import Conversation, ConversationMessage
from app.modules.models.model_entry import CallContext
from app.modules.runtime.records import (
    emit_event,
    event_exists,
    fail_run_with_error,
    set_run,
)
from app.modules.runtime_models import Run, UserQuestion
from app.modules.tools.authorization import ActorScope, get_actor_scope

ASK_NODE = "agent-ask"

TERMINAL_STATUSES = ("succeeded", "cancelled", "failed")


def _session_factory():
    from app.infrastructure.db import get_session_factory

    return get_session_factory()()


def _thread_config(run_id: str) -> dict:
    return {"configurable": {"thread_id": f"run-{run_id}"}}


# ---------------------------------------------------------------- chat 工厂


def _default_chat_factory(*, actor: ActorScope, run: Run, tools: list[dict]):
    """生产侧：统一执行入口包成的计量 chat 闭包（每轮落 model_calls）。

    make_metered_chat 按轮自行开短会话（session_factory()），这里必须传
    工厂本身——传会话实例会在首轮调用时抛 'Session' object is not callable
    （P05-05 真实链路实测发现；测试注入 chat 未覆盖该路径）。
    """
    from app.infrastructure.db import get_session_factory

    return make_metered_chat(
        get_session_factory(),
        context=CallContext(
            purpose="chat", user_id=run.owner_user_id, is_system=False,
            task_ref=run.id),
        tools=tools,
    )


# 测试可注入脚本化 chat（monkeypatch agent_runner.chat_factory）
chat_factory = _default_chat_factory


# ---------------------------------------------------------------- 问题持久化


def _pending_interrupts(app, config) -> list[dict]:
    """checkpoint 当前待恢复的 interrupt 载荷（ask_user 的问题描述）。"""
    snapshot = app.get_state(config)
    if not snapshot.next:
        return []
    payloads: list[dict] = []
    for task in snapshot.tasks:
        for interrupt in (task.interrupts or []):
            value = getattr(interrupt, "value", None)
            if isinstance(value, dict):
                payloads.append(value)
    return payloads


def ensure_question_row(run_id: str, *, owner_user_id: str, payload: dict) -> str:
    """按待恢复 interrupt 幂等落问题行；返回问题 id。

    open 同题复用（崩溃/任务重放不重复建行）；否则按序号新建
    run:agent-ask:N。问题行先落库，waiting_user 状态才可见。
    """
    session = _session_factory()
    try:
        existing = session.execute(
            select(UserQuestion).where(
                UserQuestion.run_id == run_id,
                UserQuestion.status == "open",
                UserQuestion.question_text == payload["question"],
            ).order_by(UserQuestion.sequence_no.desc()).limit(1)
        ).scalar_one_or_none()
        if existing is not None:
            return existing.id
        seq = (session.execute(
            select(func.max(UserQuestion.sequence_no)).where(
                UserQuestion.run_id == run_id,
                UserQuestion.node_id == ASK_NODE)
        ).scalar_one() or 0) + 1
        qid = f"{run_id}:{ASK_NODE}:{seq}"
        choices = payload.get("choices")
        session.add(UserQuestion(
            id=qid, run_id=run_id, task_id=run_id, node_id=ASK_NODE,
            sequence_no=seq, owner_user_id=owner_user_id,
            kind="choice" if choices else "text",
            question_text=payload["question"],
            options={"choices": choices} if choices else None,
            response_schema={"type": "string",
                             **({"enum": list(choices)} if choices else {})},
            interrupt_id=f"{ASK_NODE}:{seq}",
            status="open",
        ))
        session.commit()
        return qid
    except IntegrityError:
        session.rollback()  # 并发重放：查回已存在的问题行
        row = session.execute(
            select(UserQuestion).where(
                UserQuestion.run_id == run_id,
                UserQuestion.status == "open",
                UserQuestion.question_text == payload["question"],
            ).order_by(UserQuestion.sequence_no.desc()).limit(1)
        ).scalar_one_or_none()
        if row is None:
            raise
        return row.id
    finally:
        session.close()


def _persist_pending_questions(run_id: str, owner_user_id: str,
                               pending: list[dict]) -> None:
    """把待恢复 interrupt 幂等落为问题行 + user_question 事件（先落库再通知）。"""
    for payload in pending:
        qid = ensure_question_row(run_id, owner_user_id=owner_user_id, payload=payload)
        if not event_exists(run_id, "user_question", question_id=qid):
            emit_event(run_id, "user_question", run_id=run_id, payload={
                "question_id": qid, "node_id": ASK_NODE,
                "question": payload.get("question"),
                "options": {"choices": payload.get("choices")}
                if payload.get("choices") else None,
            })


def _emit_resolved(run_id: str, question_id: str, answer: str) -> None:
    """答案被图消费后发布 user_question_resolved（幂等）。"""
    if not event_exists(run_id, "user_question_resolved", question_id=question_id):
        emit_event(run_id, "user_question_resolved", run_id=run_id,
                   payload={"question_id": question_id,
                            "answer": {"value": answer}})


def _load_question(session: Session, question_id: str) -> UserQuestion | None:
    return session.execute(
        select(UserQuestion).where(UserQuestion.id == question_id)
    ).scalar_one_or_none()


def _pending_interrupt_for_question(app, run_id: str,
                                    question: UserQuestion):
    """待恢复 interrupt 是否与目标问题行一致（按问题文本对账）。"""
    for payload in _pending_interrupts(app, _thread_config(run_id)):
        if payload.get("question") == question.question_text:
            return payload
    return None


# ---------------------------------------------------------------- 取消检查（P05-07）


def _cancel_requested(run_id: str) -> bool:
    """节点边界取消检查：cancel_requested_at 已落库即要求停止。

    一次性闩锁语义：请求一旦落库不回清，终态后残留标志无副作用。
    """
    session = _session_factory()
    try:
        value = session.execute(
            select(Run.cancel_requested_at).where(Run.id == run_id)
        ).scalar_one_or_none()
        return value is not None
    finally:
        session.close()


def _cancel_open_questions(run_id: str) -> None:
    """取消运行的开放问题（停止与提问竞态时，旧问题失效）。"""
    session = _session_factory()
    try:
        session.execute(
            UserQuestion.__table__.update()
            .where(UserQuestion.run_id == run_id, UserQuestion.status == "open")
            .values(status="cancelled")
        )
        session.commit()
    finally:
        session.close()


# ---------------------------------------------------------------- 图构建


def _build_app(saver, *, run: Run, actor: ActorScope):
    tools = build_tool_schemas()
    chat = chat_factory(actor=actor, run=run, tools=tools)
    return build_agent_graph(
        chat=chat,
        tool_executors={
            QUERY_TOOL: make_query_executor(actor),
            ASK_TOOL: make_ask_user_executor(),  # 执行器零数据库副作用
        },
        saver=saver,
        cancel_check=lambda: _cancel_requested(run.id),  # P05-07 节点边界
    )


def _initial_state(session: Session, run: Run, actor: ActorScope) -> AgentState:
    """初始消息 = 系统说明 + 会话历史（本运行之前的消息）+ 本轮用户输入。"""
    history = session.execute(
        select(ConversationMessage)
        .where(ConversationMessage.conversation_id == run.conversation_id,
               ConversationMessage.run_id != run.id)
        .order_by(ConversationMessage.id)
    ).scalars().all()
    messages: list[dict] = [{"role": "system", "content": build_system_prompt(actor)}]
    messages.extend({"role": m.role, "content": m.content} for m in history)
    messages.append({"role": "user", "content": run.inputs["user_text"]})
    return AgentState(messages=messages, model_rounds=0, tool_calls_made=0)


# ---------------------------------------------------------------- 收敛落库


def _error_code_for(stop_reason: str, last_error: dict | None) -> str:
    if stop_reason == "model_error":
        return (last_error or {}).get("code") or "model_error"
    return {"round_limit": "round_limit_exceeded",
            "tool_limit": "tool_limit_exceeded",
            "time_limit": "time_limit_exceeded"}.get(stop_reason, stop_reason)


def _finalize_success(run_id: str, answer: str) -> None:
    """final_answer 落 assistant 消息 + Run succeeded + run_finished 事件（幂等）。"""
    session = _session_factory()
    try:
        run = session.get(Run, run_id)
        if run.status == "succeeded":
            return
        existing = session.execute(
            select(ConversationMessage).where(
                ConversationMessage.run_id == run_id,
                ConversationMessage.role == "assistant")
        ).scalar_one_or_none()
        if existing is None:
            session.add(ConversationMessage(
                conversation_id=run.conversation_id, role="assistant",
                content=answer, run_id=run_id))
        conversation = session.get(Conversation, run.conversation_id)
        if conversation is not None:
            conversation.updated_at = dt.datetime.utcnow()
        session.execute(
            update(Run).where(Run.id == run_id).values(
                status="succeeded", output={"answer": answer},
                finished_at=dt.datetime.utcnow())
        )
        session.commit()
    finally:
        session.close()
    if not event_exists(run_id, "run_finished", status="succeeded"):
        emit_event(run_id, "run_finished", run_id=run_id,
                   payload={"status": "succeeded"})


def _finalize_cancelled(run_id: str) -> None:
    """终态取消（幂等）：Run cancelled + 开放问题失效 + run_finished 事件。"""
    set_run(run_id, status="cancelled", finished=True)
    _cancel_open_questions(run_id)  # 竞态窗口内遗留的开放问题一并失效
    if not event_exists(run_id, "run_finished", status="cancelled"):
        emit_event(run_id, "run_finished", run_id=run_id,
                   payload={"status": "cancelled"})


def _consume_finished(run_id: str, values: dict) -> dict:
    """图已结束：按 stop_reason 收敛终态（幂等）。

    空 final_answer（模型无工具调用且返回空内容）→ failed(empty_result)：
    失败必须携带错误信封，不允许以成功状态携带空结果（P05-07）。
    """
    stop = values.get("stop_reason")
    if stop == STOP_COMPLETED:
        answer = (values.get("final_answer") or "").strip()
        if not answer:
            session = _session_factory()
            try:
                fail_run_with_error(session, run_id, code="empty_result",
                                    payload={"stop_reason": stop})
                session.commit()
            finally:
                session.close()
            return {"run_id": run_id, "status": "failed",
                    "error": {"code": "empty_result"}}
        _finalize_success(run_id, answer)
        return {"run_id": run_id, "status": "succeeded"}
    if stop == STOP_CANCELLED:
        _finalize_cancelled(run_id)
        return {"run_id": run_id, "status": "cancelled"}
    code = _error_code_for(stop, values.get("last_error"))
    session = _session_factory()
    try:
        fail_run_with_error(session, run_id, code=code,
                            payload={"stop_reason": stop})
        session.commit()
    finally:
        session.close()
    return {"run_id": run_id, "status": "failed", "error": {"code": code}}


def _after_invoke(app, config, run_id: str, owner_user_id: str) -> dict:
    """invoke 之后：再停 interrupt → 问题落库 + waiting_user；否则按终态收敛。

    停止竞态关闭（P05-07）：停止请求可能落在最后一次模型调用期间（节点边界
    检查已过）——转入 waiting_user 前复查取消请求，命中则不留下开放问题，
    直接终态取消。
    """
    snapshot = app.get_state(config)
    if snapshot.next:
        if _cancel_requested(run_id):
            _finalize_cancelled(run_id)
            return {"run_id": run_id, "status": "cancelled"}
        pending = _pending_interrupts(app, config)
        if not pending:
            raise RuntimeError("停在 interrupt 但缺少问题载荷")
        _persist_pending_questions(run_id, owner_user_id, pending)
        set_run(run_id, status="waiting_user")
        return {"run_id": run_id, "status": "waiting_user"}
    return _consume_finished(run_id, snapshot.values or {})


# ---------------------------------------------------------------- 任务执行


def start_conversation_run(saver, session: Session, run_id: str) -> dict:
    """执行 conversation_run 任务（幂等，含崩溃窗口对账）。"""
    run = session.execute(
        select(Run).where(Run.id == run_id).with_for_update()
    ).scalar_one()
    if run.status in TERMINAL_STATUSES:
        session.commit()
        return {"run_id": run_id, "status": run.status, "replayed": True}

    # P05-07：停止请求在恢复点重新校验——取消后不再调度新节点（A09）
    if run.cancel_requested_at is not None:
        session.commit()
        _finalize_cancelled(run_id)
        return {"run_id": run_id, "status": "cancelled"}

    # P03-05：新执行前复查执行上下文——停用/授权收回即终态失败，不执行图
    actor = get_actor_scope(run.owner_user_id)
    if actor is None:
        fail_run_with_error(session, run_id, code="actor_unavailable")
        session.commit()
        return {"run_id": run_id, "status": "failed",
                "error": {"code": "actor_unavailable"}}

    app = _build_app(saver, run=run, actor=actor)
    config = _thread_config(run_id)
    pending = _pending_interrupts(app, config)
    if pending:  # 上次执行已停在 ask：问题行先行收敛，再置 waiting_user
        owner_user_id = run.owner_user_id
        # 先结束本事务释放 run 行锁：问题行落库经独立会话，FK 需要父行共享锁，
        # 持锁插入会自锁等待至 innodb_lock_wait_timeout（50s，实测验证）
        session.commit()
        _persist_pending_questions(run_id, owner_user_id, pending)
        set_run(run_id, status="waiting_user")
        return {"run_id": run_id, "status": "waiting_user", "recovered": True}
    values = app.get_state(config).values or {}
    if values.get("stop_reason"):  # 图已完成未落库：收敛终态
        session.commit()
        return {**_consume_finished(run_id, values), "recovered": True}

    session.execute(update(Run).where(Run.id == run_id).values(status="running"))
    session.commit()
    if not event_exists(run_id, "run_started"):
        emit_event(run_id, "run_started", run_id=run_id, payload={
            "kind": run.kind, "conversation_id": run.conversation_id})

    if values:  # 中途崩溃（interrupt 尚未记录）：从 checkpoint 续跑
        app.invoke(None, config)
    else:
        app.invoke(_initial_state(session, run, actor), config)
    return _after_invoke(app, config, run_id, run.owner_user_id)


def _reset_segment_clock(app, config) -> None:
    """恢复时段重置耗时预算起点（P05-07）。

    started_monotonic 随状态跨 waiting_user 持久化——等待用户回答的时钟
    时间不计入执行预算，否则用户回答稍晚，恢复即在节点边界触发
    time_limit_exceeded。预算按执行时段计：初次执行一段、每次恢复一段。
    """
    app.update_state(config, {"started_monotonic": time.monotonic()})


def execute_conversation_resume_job(saver, session: Session, job) -> str:
    """执行 conversation_resume 任务。

    返回 executed / waiting_user / already_done / cancelled / failed_noop /
    actor_unavailable / invalid_interrupt。

    崩溃窗口对账：Run 处于 running 说明上次恢复执行被中断——checkpoint 仍有
    与问题一致的待恢复 interrupt 则幂等重放 resume；答案已消费则按图进度收敛
    或续跑（resolved 事件按"答案已消费"补发，幂等）。
    """
    payload = json.loads(job.payload)
    run_id: str = payload["run_id"]
    question_id: str = payload["question_id"]
    answer: str = payload["answer"]

    run = session.execute(select(Run).where(Run.id == run_id)).scalar_one()
    if run.status == "succeeded":
        return "already_done"
    if run.status == "cancelled":
        return "cancelled"
    if run.status == "failed":
        return "failed_noop"

    # P05-07：停止请求在恢复点重新校验——取消后不再调度新节点（A09）
    if run.cancel_requested_at is not None:
        _finalize_cancelled(run_id)
        return "cancelled"

    # P03-05：恢复执行前复查执行上下文——停用/授权收回后不能借 checkpoint 继续
    actor = get_actor_scope(run.owner_user_id)
    if actor is None:
        fail_run_with_error(session, run_id, code="actor_unavailable",
                            payload={"question_id": question_id})
        session.commit()
        return "actor_unavailable"

    question = _load_question(session, question_id)
    app = _build_app(saver, run=run, actor=actor)
    config = _thread_config(run_id)
    pending = (
        _pending_interrupt_for_question(app, run_id, question)
        if question is not None else None
    )

    if run.status == "waiting_user":
        if pending is None:
            # fail-closed：checkpoint 丢失/无待恢复项/问题不匹配 —— 不允许恢复
            fail_run_with_error(session, run_id, code="invalid_interrupt",
                                payload={"question_id": question_id})
            session.commit()
            return "invalid_interrupt"
        set_run(run_id, status="running")
        _reset_segment_clock(app, config)
        app.invoke(Command(resume=answer), config)
        _emit_resolved(run_id, question_id, answer)
        outcome = _after_invoke(app, config, run_id, run.owner_user_id)
        return "waiting_user" if outcome["status"] == "waiting_user" else "executed"

    if run.status != "running":
        raise RuntimeError(f"运行状态 {run.status} 不可恢复")

    # running：上次恢复执行被中断的窗口 —— 与 checkpoint 对账后收敛
    if pending is not None:
        _reset_segment_clock(app, config)
        app.invoke(Command(resume=answer), config)  # 答案未被消费：幂等重放
        _emit_resolved(run_id, question_id, answer)
        outcome = _after_invoke(app, config, run_id, run.owner_user_id)
        return "waiting_user" if outcome["status"] == "waiting_user" else "executed"
    _emit_resolved(run_id, question_id, answer)  # 答案已消费
    values = app.get_state(config).values or {}
    if values.get("stop_reason"):
        _consume_finished(run_id, values)
        return "executed"
    _reset_segment_clock(app, config)
    app.invoke(None, config)  # 图停在中途：从 checkpoint 续跑
    outcome = _after_invoke(app, config, run_id, run.owner_user_id)
    return "waiting_user" if outcome["status"] == "waiting_user" else "executed"
