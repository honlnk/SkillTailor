"""P05-03 对话任务执行器：Worker 侧驱动 agent 图到完成或等待用户。

- start_conversation_run：执行 conversation_run 任务。先按 Run 状态与 checkpoint
  实际进度对账（终态回放 / 已停 interrupt 收敛 waiting_user / 已完成未落库收敛
  succeeded / 中途崩溃续跑），全新执行时初始消息 = 系统说明 + 会话历史 + 本轮
  用户输入；
- execute_conversation_resume_job：执行 conversation_resume 任务（答案已由
  accept_conversation_answer 落库）。只有"有效 interrupt"才恢复——checkpoint
  存在待恢复 interrupt 且与目标问题行按标识对账（F2/问题 11：新载荷带
  question_id 精确匹配；历史载荷退回文本对账）；失效即 fail-closed 终态失败；
- 问题持久化在 invoke 之后按 checkpoint 待恢复 interrupt 幂等落库（标识按
  工具调用派生、按标识查回；历史无标识载荷退回 open 同题复用）并发布
  user_question 事件——工具执行器零数据库副作用，任何重放路径都不产生
  重复问题行；
- 完成：final_answer 落 assistant 消息 + Run succeeded + run_finished 事件；
  触达限制/模型错误 → Run failed + error 事件；空 final_answer → failed
  （empty_result，不允许以成功状态携带空结果，P05-07）；
  取消（P05-07）：图构建注入 cancel_check（读 runs.cancel_requested_at，
  节点边界检查），STOP_CANCELLED → cancelled；任务执行入口（start/resume）
  与 waiting_user 转换前复查取消请求——停止与提问/恢复竞态时以先落库者为准。
- 子运行（P06-10/11）：run_workflow 工具按 (父任务, 工具调用 ID) 幂等创建/查回
  子技能运行并以 interrupt 暂停父任务；父任务停泊 waiting_user + waiting_on_run_id
  （不占执行槽），子运行终态后经 conversation_resume（child 载荷）幂等唤醒——
  停泊判定在父行锁下复查子运行终态：已终态则父任务内联恢复（竞态：唤醒任务
  让位 parent_active），未终态才停泊；子运行成功/失败/取消都以终态信封回填
  原工具调用，运行 ID 与调度成功不解释为业务执行成功。
- pinned 持久化（P10-04/A12）：首个执行时段把固定模型配置快照存
  runs.model_pinned，回答恢复/崩溃接管/子运行唤醒重建工厂复用同一快照
  ——指针中途切换（新修订/新价格）只影响新任务，在途任务不中途换配置。
- 工具过程事件（P10-05）：对话内每个工具调用发布 tool_started/tool_completed
  （业务名 + 输入/结果摘要），过程行据事件展示逐次动作——与技能子运行的
  同名事件语义一致（后者经 tool_started 关联 child_run_id）。重放幂等：
  按 (run, call_id) 查重，崩溃重跑不产生重复过程行。
- 已知取舍：多工具并行 ask_user 一次产生多个待回答问题不在本期范围（工具说明
  已约束一次只问一件事）；计量 step_ref=agent-round-N 以单次任务执行为周期计数，
  start/resume 任务的轮次各自从 1 起，task_ref=run_id 保证计量行归属不混淆。
"""

from __future__ import annotations

import datetime as dt
import hashlib
import json
import time
from dataclasses import asdict

from langgraph.errors import GraphInterrupt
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
from app.modules.agent.repository_tools import (
    BROWSE_TOOL,
    INSTALL_TOOL,
    UPLOAD_TOOL,
    make_browse_repository_executor,
    make_install_skill_executor,
    make_upload_skill_executor,
)
from app.modules.agent.skill_tools import (
    MANAGE_TOOL,
    VALIDATE_TOOL,
    SkillAuthoringGuard,
    make_manage_workflows_executor,
    make_validate_workflow_executor,
)
from app.modules.agent.tools import (
    ASK_TOOL,
    DEFAULT_DATASOURCE,
    QUERY_TOOL,
    RUN_WORKFLOW_TOOL,
    build_system_prompt,
    build_tool_schemas,
    make_ask_user_executor,
    make_metered_chat,
    make_query_executor,
    make_run_workflow_executor,
)
from app.modules.tools.data_catalog import get_resource
from app.modules.conversations.models import Conversation, ConversationMessage
from app.modules.models.model_entry import (
    CallContext,
    PinnedModelConfig,
    pin_current_config,
)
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


def question_id_for_call(run_id: str, call_id: str) -> str:
    """对话问题标识 =（运行，工具调用）的稳定派生（F2/问题 11）。

    调用 ID 随消息历史进检查点：首次执行、重放、Worker 接管取同一标识。
    摘要 12 位十六进制——run_id(32) + 节点段 + 摘要控制在 id 列宽内。
    """
    digest = hashlib.sha256(f"{ASK_NODE}#{call_id}".encode()).hexdigest()[:12]
    return f"{run_id}:{ASK_NODE}:{digest}"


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

    P10-04（A12）：run.model_pinned 已固定的快照直接注入——恢复/接管重建
    的工厂与本段新工厂取同一配置；未固定（旧存量运行/直连调用）保持
    首轮调用时从指针固定（pinned=None），由 _ensure_run_pinned 提前落库。
    """
    from app.infrastructure.db import get_session_factory

    pinned = PinnedModelConfig(**run.model_pinned) if run.model_pinned else None
    return make_metered_chat(
        get_session_factory(),
        context=CallContext(
            purpose="chat", user_id=run.owner_user_id, is_system=False,
            task_ref=run.id),
        tools=tools,
        pinned=pinned,
    )


def _ensure_run_pinned(session: Session, run: Run) -> None:
    """首个执行时段固定模型配置快照并随运行持久化（P10-04/A12）。

    此前 pinned 只存于 make_metered_chat 闭包内存——回答恢复/崩溃接管重建
    工厂后回落当前指针，等待期间管理员切换指针会中途更换在途任务的模型
    与价格。固定随 status="running" 同事务提交；提交前崩溃则一并回滚，
    未发生任何模型调用，重跑再固定即可（无半固定状态）。
    """
    if run.model_pinned is None:
        run.model_pinned = asdict(pin_current_config(session))
        session.flush()


# 测试可注入脚本化 chat（monkeypatch agent_runner.chat_factory）
chat_factory = _default_chat_factory


# ---------------------------------------------------------------- 问题持久化


def _pending_interrupts(app, config) -> list[dict]:
    """checkpoint 当前待恢复的 interrupt 载荷（ask_user 问题 / run_workflow 子运行）。"""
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


def _question_payloads(pending: list[dict]) -> list[dict]:
    """ask_user 的 interrupt 载荷（带 question 键）。"""
    return [p for p in pending if "question" in p]


def _child_payloads(pending: list[dict]) -> list[dict]:
    """run_workflow 的 interrupt 载荷（带 child_run_id 键，无 question 键）。"""
    return [p for p in pending if "child_run_id" in p]


def ensure_question_row(run_id: str, *, owner_user_id: str, payload: dict) -> str:
    """按待恢复 interrupt 幂等落问题行；返回问题 id。

    F2/问题 11：载荷带 question_id 时按标识查回同一行（状态不限——已答行
    也命中，接管重放不产生幻影行）；历史检查点（无标识载荷）退回 open 同题
    复用。新行标识取载荷标识（调用派生），序号仅作展示排序。
    """
    payload_qid = payload.get("question_id")
    session = _session_factory()
    try:
        if payload_qid:
            existing = session.get(UserQuestion, payload_qid)
            if existing is not None:
                return existing.id
        else:  # 历史检查点兼容：无标识载荷按 open 同题复用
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
        qid = payload_qid or f"{run_id}:{ASK_NODE}:{seq}"
        choices = payload.get("choices")
        session.add(UserQuestion(
            id=qid, run_id=run_id, task_id=run_id, node_id=ASK_NODE,
            sequence_no=seq, owner_user_id=owner_user_id,
            # F4：payload 可携带完整问题声明（共享确认 confirmation 携带
            # 动作快照与布尔 schema）；ask_user 普通提问保持 choice/text
            kind=payload.get("kind") or ("choice" if choices else "text"),
            question_text=payload["question"],
            options={"choices": choices} if choices else None,
            response_schema=payload.get("response_schema") or {
                "type": "string",
                **({"enum": list(choices)} if choices else {})},
            action=payload.get("action"),
            interrupt_id=f"{ASK_NODE}:{seq}",
            status="open",
        ))
        session.commit()
        return qid
    except IntegrityError:
        session.rollback()  # 并发重放：按标识查回已存在的问题行
        if payload_qid:
            row = session.get(UserQuestion, payload_qid)
        else:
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
            from app.modules.runtime.records import question_action_summary

            emit_event(run_id, "user_question", run_id=run_id, payload={
                "question_id": qid, "node_id": ASK_NODE,
                "kind": payload.get("kind") or (
                    "choice" if payload.get("choices") else "text"),
                "question": payload.get("question"),
                "options": {"choices": payload.get("choices")}
                if payload.get("choices") else None,
                # R2.4：事件与问题行/运行详情同构——答案结构随问题透出
                # （缺省推导与 ensure_question_row 的落库口径一致）
                "response_schema": payload.get("response_schema") or {
                    "type": "string",
                    **({"enum": list(payload["choices"])}
                       if payload.get("choices") else {})},
                # F4/R-01：确认动作摘要随问题透出
                "action": question_action_summary(payload.get("action")),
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
    """待恢复 interrupt 与目标问题行按标识对账（F2/问题 11）。

    新载荷带 question_id：按标识精确匹配。历史检查点（无标识）退回问题
    文本对账，保持存量运行可恢复。都不一致 → None → 恢复入口 fail-closed。
    """
    for payload in _pending_interrupts(app, _thread_config(run_id)):
        payload_qid = payload.get("question_id")
        if payload_qid is not None:
            if payload_qid == question.id:
                return payload
        elif payload.get("question") == question.question_text:
            return payload  # 历史检查点兼容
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
    # P07-02 制作循环上限：同一段执行内 validate 与 create/save_draft 共用守卫
    guard = SkillAuthoringGuard()

    def identity_guard() -> bool:
        """P27/F1 + R1 执行期授权复查：闭包里的 actor 不是事实源，按用户重解析。

        每轮模型请求前、模型返回进入工具前、每个工具调用前调用；停用/收回
        授权的失效延迟最长为一个节点边界。不可解析，或授权版本已变化（在途
        期间管理员改客户范围/停用账号）→ False → 图关闭式失败
        （stop_reason=actor_unavailable，在途轮用量已由计量 chat 如实记录，
        未执行的工具不伪造结果）。启动版本以构建时的 actor 为准——
        start/resume/唤醒入口已先与 runs.authorization_version 对账。
        """
        current = get_actor_scope(run.owner_user_id)
        if current is None:
            return False
        return current.authorization_version == actor.authorization_version

    return build_agent_graph(
        chat=chat,
        tool_executors={
            QUERY_TOOL: _with_tool_events(run.id, make_query_executor(actor)),
            # 执行器零数据库副作用；问题标识随调用派生（F2/问题 11）
            ASK_TOOL: make_ask_user_executor(
                question_id_for=lambda call_id: question_id_for_call(
                    run.id, call_id)),
            # P06-10 幂等子运行；停泊事件由 _emit_child_started 发布，不重复包装
            RUN_WORKFLOW_TOOL: make_run_workflow_executor(
                actor, parent_run_id=run.id, conversation_id=run.conversation_id),
            VALIDATE_TOOL: _with_tool_events(  # P07-01/02/03
                run.id,
                make_validate_workflow_executor(actor, guard, emit_run_id=run.id)),
            MANAGE_TOOL: _with_tool_events(  # P07-01/02/03
                run.id,
                make_manage_workflows_executor(
                    actor, guard, emit_run_id=run.id, record_run_id=run.id)),
            BROWSE_TOOL: _with_tool_events(  # P08-10
                run.id, make_browse_repository_executor(actor)),
            INSTALL_TOOL: _with_tool_events(  # P08-10
                run.id, make_install_skill_executor(actor, record_run_id=run.id)),
            UPLOAD_TOOL: _with_tool_events(  # P08-10/F4：interrupt 用户确认
                run.id, make_upload_skill_executor(
                    actor, record_run_id=run.id,
                    question_id_for=lambda call_id: question_id_for_call(
                        run.id, call_id))),
        },
        saver=saver,
        cancel_check=lambda: _cancel_requested(run.id),  # P05-07 节点边界
        identity_guard=identity_guard,  # P27/F1 节点边界身份复查
    )


def _initial_state(session: Session, run: Run, actor: ActorScope) -> AgentState:
    """初始消息 = 系统说明（含可用技能列表与制作/仓库规范）+ 会话历史 + 本轮用户输入。"""
    from app.modules.skills.prompt import (
        authoring_prompt,
        repository_prompt,
        skills_prompt,
    )

    history = session.execute(
        select(ConversationMessage)
        .where(ConversationMessage.conversation_id == run.conversation_id,
               ConversationMessage.run_id != run.id)
        .order_by(ConversationMessage.id)
    ).scalars().all()
    skill_section = "\n\n".join(
        p for p in (
            skills_prompt(session, owner_user_id=run.owner_user_id),
            authoring_prompt(),
            repository_prompt()) if p)
    system = build_system_prompt(actor, skills_prompt=skill_section)
    messages: list[dict] = [{"role": "system", "content": system}]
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
        # F3/问题 6：终态完成事件按（运行, 终态）去重，唯一约束兜底并发补写
        emit_event(run_id, "run_finished", run_id=run_id,
                   payload={"status": "succeeded"}, dedup_key="succeeded")


def _finalize_cancelled(run_id: str) -> None:
    """终态取消（幂等）：Run cancelled + 开放问题失效 + run_finished 事件。"""
    set_run(run_id, status="cancelled", finished=True)
    _cancel_open_questions(run_id)  # 竞态窗口内遗留的开放问题一并失效
    if not event_exists(run_id, "run_finished", status="cancelled"):
        emit_event(run_id, "run_finished", run_id=run_id,
                   payload={"status": "cancelled"}, dedup_key="cancelled")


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


# ---------------------------------------------------------------- 工具过程事件

#: 工具技术名 → 过程行业务名（与前端 ProcessGroup.TOOL_LABELS 同口径）。
_TOOL_LABELS = {
    QUERY_TOOL: "查询数据",
    ASK_TOOL: "向你提问",
    RUN_WORKFLOW_TOOL: "运行技能",
    VALIDATE_TOOL: "校验流程",
    MANAGE_TOOL: "制作技能",
    BROWSE_TOOL: "浏览技能仓库",
    INSTALL_TOOL: "安装技能",
    UPLOAD_TOOL: "共享技能",
}


def _tool_label(name: str, arguments: str) -> str:
    """过程行业务名：查询类带上资源中文名（如“查询销售订单”）。"""
    if name == QUERY_TOOL:
        try:
            args = json.loads(arguments or "{}")
        except json.JSONDecodeError:
            args = {}
        resource = str(args.get("resource") or "") if isinstance(args, dict) else ""
        spec = get_resource(DEFAULT_DATASOURCE, resource) if resource else None
        return f"查询{spec.title}" if spec else "查询数据"
    return _TOOL_LABELS.get(name, name)


def _tool_input_summary(name: str, arguments: str) -> str | None:
    """入参摘要（只取业务可读项，不含表名/连接串/凭据）。"""
    try:
        args = json.loads(arguments or "{}")
    except json.JSONDecodeError:
        return None
    if not isinstance(args, dict):
        return None
    if name == ASK_TOOL:
        question = str(args.get("question") or "").strip()
        return question[:40] + "…" if len(question) > 40 else (question or None)
    if name == RUN_WORKFLOW_TOOL:
        return str(args.get("skill_id") or "")[:8] or None
    if name == MANAGE_TOOL:
        action = str(args.get("action") or "")
        return {"create": "新建", "save_draft": "保存草稿",
                "save_revision": "保存修订"}.get(action, action or None)
    if name == VALIDATE_TOOL:
        return "流程文件集"
    return str(args.get("action") or "") or None


def _tool_result_summary(name: str, content: str, *, failed: bool) -> str:
    """结果摘要（过程行短句，如效果图“查询订单 · 返回 1 条”）。"""
    if name == QUERY_TOOL:
        if failed:
            return "查询失败"
        try:
            body = json.loads(content or "{}")
        except json.JSONDecodeError:
            return "查询完成"
        if body.get("error"):
            return "查询失败"
        rows = body.get("data")
        count = len(rows) if isinstance(rows, list) else 0
        return f"返回 {count} 条" if count else "无结果"
    if name == VALIDATE_TOOL and not failed:
        try:
            body = json.loads(content or "{}")
        except json.JSONDecodeError:
            return "校验完成"
        if body.get("valid") is True:
            return "校验通过"
        issues = body.get("issues")
        return f"{len(issues)} 个问题" if isinstance(issues, list) and issues else "校验未通过"
    if name == MANAGE_TOOL and not failed:
        try:
            body = json.loads(content or "{}")
        except json.JSONDecodeError:
            return "已提交"
        if body.get("error"):
            return "未提交"
        revision_no = body.get("revision_no")
        return f"修订 {revision_no}" if revision_no is not None else "已保存"
    return "失败" if failed else "完成"


def _with_tool_events(run_id: str, executor):
    """给工具执行器包一层过程事件（P10-05）：调用前后各发一条。

    幂等：按 (run, call_id) 查重，崩溃重放/节点重跑不产生重复过程行。
    ask_user 与 run_workflow 不包装——前者由 user_question 事件表达等待，
    后者由 _emit_child_started 发布关联子运行的 tool_started。
    """

    def wrapper(name: str, arguments: str, call_id: str = "") -> str:
        label = _tool_label(name, arguments)
        input_summary = _tool_input_summary(name, arguments)
        if not event_exists(run_id, "tool_started", call_id=call_id):
            emit_event(run_id, "tool_started", run_id=run_id, payload={
                "tool": name, "label": label, "call_id": call_id,
                **({"input_summary": input_summary} if input_summary else {}),
            })
        try:
            content = executor(name, arguments, call_id)
        except GraphInterrupt:
            # F4：interrupt 等待用户（共享确认）不是失败——不记失败事件，
            # 恢复后节点重放经此处再次执行到真正的完成/失败
            raise
        except Exception:  # 异常逃逸：补失败事件后按原语义抛出（循环侧照常收敛）
            if not event_exists(run_id, "tool_completed", call_id=call_id):
                emit_event(run_id, "tool_completed", run_id=run_id, payload={
                    "tool": name, "label": label, "call_id": call_id,
                    "status": "failed", "result_summary": "失败",
                })
            raise
        failed = False
        try:
            body = json.loads(content or "{}")
            failed = isinstance(body, dict) and bool(body.get("error"))
        except json.JSONDecodeError:
            failed = True
        if not event_exists(run_id, "tool_completed", call_id=call_id):
            emit_event(run_id, "tool_completed", run_id=run_id, payload={
                "tool": name, "label": label, "call_id": call_id,
                "status": "failed" if failed else "ok",
                "result_summary": _tool_result_summary(
                    name, content, failed=failed),
            })
        return content

    return wrapper


def _emit_child_started(run_id: str, payload: dict) -> None:
    """父任务停泊等待子运行时发布 tool_started（子运行关联事件，幂等）。"""
    child_run_id = payload.get("child_run_id")
    if not event_exists(run_id, "tool_started", child_run_id=child_run_id):
        emit_event(run_id, "tool_started", run_id=run_id, payload={
            "tool": RUN_WORKFLOW_TOOL, "child_run_id": child_run_id,
            "skill_id": payload.get("skill_id"), "call_id": payload.get("call_id"),
        })


def _park_or_inline_child(app, config, run_id: str, payload: dict) -> tuple[str, str | None]:
    """run_workflow interrupt 的停泊判定（父行锁下；P06-10/11）。

    竞态关闭：与子唤醒任务都先抢父行锁——
    - 子运行未终态：停泊 waiting_user + waiting_on_run_id（不占执行槽），
      唤醒责任交给子运行终态入队的 wake 任务；
    - 子运行已终态：抢占恢复权，父任务置 running（清等待指针）并内联
      Command(resume=终态信封)，不再依赖 wake 任务（wake 到场时发现
      interrupt 已消费让位 parent_active）；
    - 父任务已终态（任务重放窗口）：不推进，返回终态。
    返回 ("parked"|"resumed"|"terminal", 终态时的状态)。
    """
    from app.modules.skills.runner import child_result_envelope

    child_run_id = payload["child_run_id"]
    session = _session_factory()
    try:
        parent = session.execute(
            select(Run).where(Run.id == run_id).with_for_update()
        ).scalar_one()
        if parent.status in TERMINAL_STATUSES:
            status = parent.status
            session.commit()
            return "terminal", status
        child = session.get(Run, child_run_id)
        if child is None or child.status not in TERMINAL_STATUSES:
            session.execute(
                update(Run).where(Run.id == run_id).values(
                    status="waiting_user", waiting_on_run_id=child_run_id))
            session.commit()
            _emit_child_started(run_id, payload)
            return "parked", None
        session.execute(
            update(Run).where(Run.id == run_id).values(
                status="running", waiting_on_run_id=None))
        session.commit()
    finally:
        session.close()
    app.invoke(Command(resume=child_result_envelope(child_run_id)), config)
    return "resumed", None


def _after_invoke(app, config, run_id: str, owner_user_id: str) -> dict:
    """invoke 之后循环收敛：ask → 问题落库 + waiting_user；run_workflow →
    停泊或内联恢复（内联后继续推进图）；图结束 → 按 stop_reason 终态收敛。

    停止竞态关闭（P05-07）：停止请求可能落在最后一次模型调用期间（节点边界
    检查已过）——转入 waiting_user 前复查取消请求，命中则不留下开放问题，
    直接终态取消。
    """
    while True:
        snapshot = app.get_state(config)
        if not snapshot.next:
            return _consume_finished(run_id, snapshot.values or {})
        if _cancel_requested(run_id):
            _finalize_cancelled(run_id)
            return {"run_id": run_id, "status": "cancelled"}
        pending = _pending_interrupts(app, config)
        questions = _question_payloads(pending)
        children = _child_payloads(pending)
        if questions:
            _persist_pending_questions(run_id, owner_user_id, questions)
            set_run(run_id, status="waiting_user")
            return {"run_id": run_id, "status": "waiting_user"}
        if children:
            outcome, terminal_status = _park_or_inline_child(
                app, config, run_id, children[0])
            if outcome == "parked":
                return {"run_id": run_id, "status": "waiting_user",
                        "waiting_on_run_id": children[0]["child_run_id"]}
            if outcome == "terminal":
                return {"run_id": run_id, "status": terminal_status,
                        "replayed": True}
            continue  # 内联恢复成功：图已推进，继续收敛
        raise RuntimeError("停在 interrupt 但缺少问题/子运行载荷")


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

    # R1：运行启动即锚定授权版本（新任务用最新权限）；接管存量运行时按当前
    # 版本补锚定；已锚定而版本变化（停摆/停用窗口改权）→ 关闭式失败，
    # 已发生的用量与已提交动作如实保留，不借旧 checkpoint 换范围续跑
    if run.authorization_version is None:
        run.authorization_version = actor.authorization_version
        session.flush()
    elif run.authorization_version != actor.authorization_version:
        fail_run_with_error(session, run_id, code="authorization_changed")
        session.commit()
        return {"run_id": run_id, "status": "failed",
                "error": {"code": "authorization_changed"}}

    _ensure_run_pinned(session, run)  # P10-04：首段固定；已固定则幂等复用
    app = _build_app(saver, run=run, actor=actor)
    config = _thread_config(run_id)
    pending = _pending_interrupts(app, config)
    if pending:
        owner_user_id = run.owner_user_id
        # 先结束本事务释放 run 行锁：问题行落库经独立会话，FK 需要父行共享锁，
        # 持锁插入会自锁等待至 innodb_lock_wait_timeout（50s，实测验证）
        session.commit()
        questions = _question_payloads(pending)
        if questions:  # 上次执行已停在 ask：问题行先行收敛，再置 waiting_user
            _persist_pending_questions(run_id, owner_user_id, questions)
            set_run(run_id, status="waiting_user")
            return {"run_id": run_id, "status": "waiting_user", "recovered": True}
        # 上次执行停在 run_workflow（崩溃窗口：停泊判定未完成或 wake 任务丢失）：
        # 复用同一停泊判定——子运行已终态则内联恢复继续收敛
        children = _child_payloads(pending)
        if not children:
            raise RuntimeError("停在 interrupt 但缺少问题/子运行载荷")
        outcome, terminal_status = _park_or_inline_child(
            app, config, run_id, children[0])
        if outcome == "parked":
            return {"run_id": run_id, "status": "waiting_user", "recovered": True}
        if outcome == "terminal":
            return {"run_id": run_id, "status": terminal_status, "replayed": True}
        return _after_invoke(app, config, run_id, owner_user_id)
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
        # P10-02（A16）：接管续跑是新执行时段——原进程死亡到租约失效的
        # 等待不计入执行预算（与 P05-07 恢复时段同语义）。租约取
        # max(worker_lease_seconds, 预算+60)，不重置则接管必然超预算，
        # 强杀恢复必然 time_limit_exceeded（实测踩中：接管任务成功、
        # 运行失败 time_limit）。
        _reset_segment_clock(app, config)
        app.invoke(None, config)
    else:
        app.invoke(_initial_state(session, run, actor), config)
    return _after_invoke(app, config, run_id, run.owner_user_id)


def _reset_segment_clock(app, config) -> None:
    """恢复时段重置耗时预算起点（P05-07；P10-02 扩展到崩溃接管续跑）。

    started_monotonic 随状态跨 waiting_user 持久化——等待用户回答的时钟
    时间不计入执行预算，否则用户回答稍晚，恢复即在节点边界触发
    time_limit_exceeded。预算按执行时段计：初次执行一段、每次恢复一段
    （强杀接管续跑同属新时段，死亡等待不占预算）。
    """
    app.update_state(config, {"started_monotonic": time.monotonic()})


def execute_conversation_resume_job(saver, session: Session, job) -> str:
    """执行 conversation_resume 任务。

    返回 executed / waiting_user / already_done / cancelled / failed_noop /
    actor_unavailable / authorization_changed / invalid_interrupt。

    崩溃窗口对账：Run 处于 running 说明上次恢复执行被中断——checkpoint 仍有
    与问题一致的待恢复 interrupt 则幂等重放 resume；答案已消费则按图进度收敛
    或续跑（resolved 事件按"答案已消费"补发，幂等）。

    子运行唤醒（P06-10/11）：载荷带 child 键（子运行终态信封）时走
    _execute_child_wake_job——父任务停泊等待子运行的恢复路径。
    """
    payload = json.loads(job.payload)
    if "child" in payload:
        return _execute_child_wake_job(saver, session, payload)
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

    # R1：恢复执行前对账启动授权版本——等待期间改权/换范围的旧运行关闭式
    # 失败（开放问题一并失效）；存量运行未锚定则在恢复段开始处补锚定
    if run.authorization_version is None:
        run.authorization_version = actor.authorization_version
        session.flush()
    elif run.authorization_version != actor.authorization_version:
        fail_run_with_error(session, run_id, code="authorization_changed",
                            payload={"question_id": question_id})
        session.commit()
        _cancel_open_questions(run_id)
        return "authorization_changed"

    question = _load_question(session, question_id)
    _ensure_run_pinned(session, run)  # P10-04：存量运行未固定则本段补固定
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


def _execute_child_wake_job(saver, session: Session, payload: dict) -> str:
    """子运行终态唤醒父任务（P06-10/11）。

    父行锁下判定（与父任务的停泊判定互斥串行化）：
    - waiting_user 且待恢复 interrupt 与目标子运行一致 → 消费信封恢复推进；
    - running 且 interrupt 仍指向该子运行 → 上次唤醒执行被中断的崩溃窗口，
      幂等重放恢复；interrupt 已被父任务内联消费 → 让位（parent_active）；
    - 终态 → 空转（already_done）。
    """
    from app.modules.skills.runner import child_result_envelope

    run_id: str = payload["run_id"]
    child_run_id: str = payload["child"]["child_run_id"]

    run = session.execute(
        select(Run).where(Run.id == run_id).with_for_update()).scalar_one()
    if run.status in TERMINAL_STATUSES:
        session.commit()
        return "already_done"
    if run.cancel_requested_at is not None:
        session.commit()
        _finalize_cancelled(run_id)
        return "cancelled"
    if run.status not in ("waiting_user", "running"):
        session.commit()
        return "parent_active"  # 父任务尚未推进到等待点：唤醒早到，防御性让位

    actor = get_actor_scope(run.owner_user_id)
    if actor is None:
        fail_run_with_error(session, run_id, code="actor_unavailable",
                            payload={"child_run_id": child_run_id})
        session.commit()
        return "actor_unavailable"

    # R1：父任务恢复段同样对账启动授权版本——停泊期间改权的父任务关闭式
    # 失败，已终态的子运行不动，父子状态保持一致
    if run.authorization_version is None:
        run.authorization_version = actor.authorization_version
        session.flush()
    elif run.authorization_version != actor.authorization_version:
        fail_run_with_error(session, run_id, code="authorization_changed",
                            payload={"child_run_id": child_run_id})
        session.commit()
        _cancel_open_questions(run_id)
        return "authorization_changed"

    _ensure_run_pinned(session, run)  # P10-04：父任务停泊/唤醒同用首段快照
    app = _build_app(saver, run=run, actor=actor)
    config = _thread_config(run_id)
    matched = any(p.get("child_run_id") == child_run_id
                  for p in _child_payloads(_pending_interrupts(app, config)))
    if run.status == "waiting_user" and not matched:
        # fail-closed：停泊等待的子运行与唤醒目标不一致——不允许恢复
        fail_run_with_error(session, run_id, code="invalid_interrupt",
                            payload={"child_run_id": child_run_id})
        session.commit()
        return "invalid_interrupt"
    if run.status == "running" and not matched:
        session.commit()
        return "parent_active"  # 父任务自身持有推进权（停泊竞态父方抢先恢复）

    session.execute(update(Run).where(Run.id == run_id).values(
        status="running", waiting_on_run_id=None))
    session.commit()
    _reset_segment_clock(app, config)
    app.invoke(Command(resume=child_result_envelope(child_run_id)), config)
    outcome = _after_invoke(app, config, run_id, run.owner_user_id)
    return "waiting_user" if outcome["status"] == "waiting_user" else "executed"
