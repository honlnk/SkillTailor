"""P06-10/11 父子运行测试（真实 MySQL + 真实 DB2Rest 网关；脚本化 agent 模型）。

- run_workflow 工具：按 (父任务, 工具调用 ID) 幂等创建/查回子运行；重复调用
  不创建第二个子运行；创建被拒返回结构化错误作为该调用的结果；
- 停泊与唤醒：子运行未终态时父任务 waiting_user + waiting_on_run_id（不占
  执行槽）+ tool_started 关联事件；子运行终态后幂等唤醒，终态信封回填原
  工具调用——成功输出/失败错误/取消都正确收尾，运行 ID 不解释为业务成功；
- 子运行自己的 ask 暂停两级：父任务与子运行同时 waiting_user，孙问题经
  accept_skill_answer 生效后逐级收敛；
- 取消传播：停止会话同时取消父任务与未终态子运行；直接取消子运行会唤醒
  父任务继续（收到 cancelled 信封）。
"""

from __future__ import annotations

import json
import uuid
from decimal import Decimal

import pytest
from langgraph.errors import GraphInterrupt
from sqlalchemy import delete, select

from app.infrastructure.db import get_session_factory
from app.modules.agent.loop import AgentTurnResult
from app.modules.answers import cancel_run
from app.modules.conversations import agent_runner
from app.modules.conversations.service import (
    accept_conversation_answer,
    conversation_snapshot,
    create_conversation,
    stop_conversation,
    submit_message,
)
from app.modules.identity import models as identity_models
from app.modules.identity import service as identity_service
from app.modules.jobs_models import Job
from app.modules.models import provider_models as pmodels
from app.modules.models import provider_service as svc
from app.modules.models.model_entry import ToolCallAggregated
from app.modules.runtime_models import Run, RunEvent, RunStep, UserQuestion
from app.modules.skills import crud, models, runner, storage
from app.modules.tools.authorization import get_actor_scope
from app.modules.worker import run_worker_once

ORDER_ANCHOR = 30
ORDER_CUSTOMER = 27

TEMPLATE_IDS = (
    "00000000-0000-0000-0000-ds0000000001",
    "00000000-0000-0000-0000-ds00000000c1",
    "00000000-0000-0000-0000-ds00000000p1",
)


# ---------------------------------------------------------------- 工作流样本


def _wf_lookup() -> dict:
    """查订单 → 存在/不存在分支 → 各自输出。"""
    return {
        "schema_version": "1.0",
        "id": "order-look",
        "inputs_schema": {
            "type": "object",
            "properties": {"order_id": {"type": "integer", "minimum": 1}},
            "required": ["order_id"],
            "additionalProperties": False,
        },
        "dependencies": [{"tool": "query_database", "contract_version": "1"}],
        "entry": "lookup",
        "nodes": [
            {"id": "lookup", "type": "tool", "tool": "query_database",
             "arguments": {"datasource": "demo-business", "resource": "orders",
                           "filters": [{"field": "id", "op": "eq",
                                        "value": {"ref": "inputs#/order_id"}}],
                           "fields": ["id", "customer_id", "order_date"],
                           "limit": 1},
             "next": "check"},
            {"id": "check", "type": "condition",
             "test": {"op": "exists",
                      "value": {"ref": "steps.lookup#/data/0"}},
             "true": "found", "false": "missing"},
            {"id": "found", "type": "output",
             "value": {"mode": "found",
                       "order": {"ref": "steps.lookup#/data/0"}}},
            {"id": "missing", "type": "output",
             "value": {"mode": "not_found",
                       "order_id": {"ref": "inputs#/order_id"}}},
        ],
    }


def _wf_ask() -> dict:
    """查订单 → 问明细或摘要 → 两条分支（子运行自己的 ask_user）。"""
    return {
        "schema_version": "1.0",
        "id": "order-ask",
        "inputs_schema": {
            "type": "object",
            "properties": {"order_id": {"type": "integer", "minimum": 1}},
            "required": ["order_id"],
            "additionalProperties": False,
        },
        "dependencies": [{"tool": "query_database", "contract_version": "1"}],
        "entry": "lookup",
        "nodes": [
            {"id": "lookup", "type": "tool", "tool": "query_database",
             "arguments": {"datasource": "demo-business", "resource": "orders",
                           "filters": [{"field": "id", "op": "eq",
                                        "value": {"ref": "inputs#/order_id"}}],
                           "fields": ["id", "customer_id"], "limit": 1},
             "next": "ask"},
            {"id": "ask", "type": "ask_user", "kind": "selection",
             "question": "需要订单明细还是摘要？",
             "response_schema": {"type": "string",
                                 "enum": ["details", "summary"]},
             "options": [{"value": "details", "label": "明细"},
                         {"value": "summary", "label": "摘要"}],
             "routes": {"details": "details", "summary": "summary"}},
            {"id": "details", "type": "tool", "tool": "query_database",
             "arguments": {"datasource": "demo-business",
                           "resource": "order_details",
                           "filters": [{"field": "order_id", "op": "eq",
                                        "value": {"ref": "steps.lookup#/data/0/id"}}],
                           "fields": ["product_id", "quantity"], "limit": 100},
             "next": "out-details"},
            {"id": "summary", "type": "output",
             "value": {"mode": "summary",
                       "order_id": {"ref": "steps.lookup#/data/0/id"}}},
            {"id": "out-details", "type": "output",
             "value": {"mode": "details",
                       "order_id": {"ref": "steps.lookup#/data/0/id"},
                       "rows": {"ref": "steps.details#/data"}}},
        ],
    }


def _files(workflow: dict) -> dict[str, str]:
    return {"SKILL.md": "# 测试技能\n查询订单。",
            "workflow.json": json.dumps(workflow, ensure_ascii=False)}


# ---------------------------------------------------------------- fixture


@pytest.fixture()
def env(monkeypatch):
    """用户（客户范围含订单 30 锚点）+ 合成 Provider + 技能；脚本化 chat。"""
    session = get_session_factory()()
    prefix = f"t-p610-{uuid.uuid4().hex[:8]}"
    user, _ = identity_service.create_user(
        session, actor_role="admin", username=f"{prefix}-user",
        password="t-P610-pw-abcdef-123456", display_name="P06-10 用户",
        customer_ids=[1, 3, 4, ORDER_CUSTOMER])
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

    def _new_conversation(title=None) -> str:
        conv = create_conversation(session, owner_user_id=user.id, title=title)
        return conv.id

    yield {"session": session, "user": user, "provider": provider,
           "new_conversation": _new_conversation}

    session.rollback()
    from app.modules.conversations.models import Conversation, ConversationMessage

    run_ids = [r.id for r in session.execute(
        select(Run).where(Run.owner_user_id == user.id)).scalars()]
    conversation_ids = [c.id for c in session.execute(
        select(Conversation).where(Conversation.owner_user_id == user.id)).scalars()]
    for table, column in ((RunEvent, "task_id"), (UserQuestion, "run_id"),
                          (RunStep, "run_id"), (Job, "run_id")):
        if run_ids:
            session.execute(delete(table).where(getattr(table, column).in_(run_ids)))
    if conversation_ids:  # 消息行引用 run_id，必须先于 runs 删除
        session.execute(delete(ConversationMessage).where(
            ConversationMessage.conversation_id.in_(conversation_ids)))
        session.execute(delete(Conversation).where(
            Conversation.id.in_(conversation_ids)))
    if run_ids:
        session.execute(delete(Run).where(Run.id.in_(run_ids)))
    skill_ids = [s.id for s in session.execute(
        select(models.Skill).where(models.Skill.owner_user_id == user.id)).scalars()]
    if skill_ids:
        session.execute(delete(models.SkillFile).where(
            models.SkillFile.revision_id.in_(
                select(models.SkillRevision.id).where(
                    models.SkillRevision.skill_id.in_(skill_ids)))))
        session.execute(delete(models.SkillRevision).where(
            models.SkillRevision.skill_id.in_(skill_ids)))
        session.execute(delete(models.Skill).where(models.Skill.id.in_(skill_ids)))
    session.execute(delete(pmodels.ModelCall).where(
        pmodels.ModelCall.provider_id == provider.id))
    pointer = session.get(pmodels.ProviderSelection, svc.SELECTION_ROW_ID)
    if pointer is not None and pointer.provider_id == provider.id:
        session.execute(delete(pmodels.ProviderSelection).where(
            pmodels.ProviderSelection.id == 1))
        session.execute(pmodels.ProviderSelection.__table__.insert().values(
            id=1, provider_id=TEMPLATE_IDS[0],
            provider_revision_id=TEMPLATE_IDS[1], price_revision_id=TEMPLATE_IDS[2]))
    session.execute(delete(pmodels.PriceRevision).where(
        pmodels.PriceRevision.provider_id == provider.id))
    session.execute(delete(pmodels.ProviderRevision).where(
        pmodels.ProviderRevision.provider_id == provider.id))
    session.execute(delete(pmodels.Provider).where(pmodels.Provider.id == provider.id))
    session.execute(delete(identity_models.AuthSession).where(
        identity_models.AuthSession.user_id == user.id))
    session.execute(delete(identity_models.UserCustomerScope).where(
        identity_models.UserCustomerScope.user_id == user.id))
    session.execute(delete(identity_models.User).where(
        identity_models.User.id == user.id))
    session.commit()
    session.close()


@pytest.fixture()
def saver():
    from app.infrastructure.checkpointer import build_checkpointer_from_settings

    return build_checkpointer_from_settings()


def _drain(saver, session, *, limit: int = 12) -> list[dict]:
    """把队列跑空（真实 Worker 领取路径）。"""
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


def _scripted_chat(script: list[AgentTurnResult]):
    """按轮次脚本返回结果；记录每轮收到的消息供断言。"""
    seen: list[list[dict]] = []

    def factory(*, actor, run, tools):
        def chat(messages):
            seen.append([dict(m) for m in messages])
            idx = min(len(seen) - 1, len(script) - 1)
            return script[idx]
        return chat

    factory.seen = seen
    return factory


def _skill(env, workflow: dict):
    session = env["session"]
    skill, revision = storage.create_skill(
        session, owner_user_id=env["user"].id,
        name=f"技能-{uuid.uuid4().hex[:6]}", files=_files(workflow))
    session.commit()
    return skill, revision


def _reload(env, run_id) -> Run:
    session = env["session"]
    session.expire_all()
    return session.get(Run, run_id)


def _child_of(env, parent_id) -> list[Run]:
    return list(env["session"].execute(
        select(Run).where(Run.parent_task_id == parent_id)
        .order_by(Run.created_at)).scalars())


def _events(env, run_id: str) -> list[RunEvent]:
    return list(env["session"].execute(
        select(RunEvent).where(RunEvent.task_id == run_id)
        .order_by(RunEvent.sequence)).scalars())


def _tool_messages(round_messages: list[dict]) -> list[dict]:
    return [m for m in round_messages if m.get("role") == "tool"]


def _run_workflow_call(skill_id: str, inputs: dict, call_id: str,
                       mode: str | None = None) -> ToolCallAggregated:
    args: dict = {"skill_id": skill_id, "inputs": inputs}
    if mode:
        args["mode"] = mode
    return ToolCallAggregated(id=call_id, name="run_workflow",
                              arguments=json.dumps(args, ensure_ascii=False))


# ---------------------------------------------------------------- 全流程


def test_run_workflow_full_flow_success(env, saver, monkeypatch):
    """发起 → 父停泊（不占执行槽）→ 子运行成功 → 幂等唤醒回填 → 对话完成。"""
    session, user = env["session"], env["user"]
    skill, _ = _skill(env, _wf_lookup())
    factory = _scripted_chat([
        AgentTurnResult(ok=True, content="", tool_calls=[
            _run_workflow_call(skill.id, {"order_id": ORDER_ANCHOR}, "call-1")]),
        AgentTurnResult(ok=True, content="30 号订单存在，客户 27。"),
    ])
    monkeypatch.setattr(agent_runner, "chat_factory", factory)
    cid = env["new_conversation"]()
    result = submit_message(session, conversation_id=cid,
                            owner_user_id=user.id, content="查 30 号订单")
    parent_id = result["run_id"]

    # 第一个任务：父任务停泊等待子运行（waiting_user，非 running——不占执行槽）
    run_worker_once(saver, f"test-{uuid.uuid4().hex[:8]}", lease_seconds=60)
    session.commit()
    session.expire_all()
    parent = session.get(Run, parent_id)
    children = _child_of(env, parent_id)
    assert parent.status == "waiting_user"
    assert len(children) == 1
    child = children[0]
    assert parent.waiting_on_run_id == child.id
    # 子运行关联：父任务、调用幂等键、会话
    assert child.kind == "skill_run" and child.parent_task_id == parent_id
    assert child.parent_call_key == "call-1"
    assert child.conversation_id == cid
    # 停泊即发布 tool_started 关联事件（幂等）
    started = [e for e in _events(env, parent_id)
               if e.event_type == "tool_started"]
    assert len(started) == 1
    assert started[0].payload["child_run_id"] == child.id
    assert started[0].payload["tool"] == "run_workflow"

    # 系统提示含可用技能列表（P06-10）
    system = factory.seen[0][0]
    assert system["role"] == "system" and "可用技能" in system["content"]
    assert skill.id in system["content"]

    # 其余任务：子运行执行成功 → 唤醒 → 父任务回填终态信封 → 对话完成
    _drain(saver, session)
    parent, child = _reload(env, parent_id), _reload(env, child.id)
    assert child.status == "succeeded"
    assert child.output["mode"] == "found"
    assert child.output["order"]["customer_id"] == ORDER_CUSTOMER
    assert parent.status == "succeeded"
    assert parent.output == {"answer": "30 号订单存在，客户 27。"}
    # 第二轮模型收到回填的终态信封（成功输出，不只是运行 ID）
    tool_messages = _tool_messages(factory.seen[1])
    assert len(tool_messages) == 1 and tool_messages[0]["tool_call_id"] == "call-1"
    envelope = json.loads(tool_messages[0]["content"])
    assert envelope == {"child_run_id": child.id, "status": "succeeded",
                        "output": child.output}
    # 只有一个子运行（无重复创建）；等待指针已清
    assert len(_child_of(env, parent_id)) == 1
    assert _reload(env, parent_id).waiting_on_run_id is None


def test_replayed_tool_call_reuses_child_run(env, saver):
    """同一工具调用重放（节点重放/崩溃重试）查回原子运行，不创建第二个。

    执行器内即调用 find_or_create_child_run；图内重放路径由全流程测试覆盖
    （唤醒恢复会重放同一工具调用，全程只存在一个子运行）。
    """
    session, user = env["session"], env["user"]
    skill, _ = _skill(env, _wf_lookup())
    cid = env["new_conversation"]()
    parent = submit_message(session, conversation_id=cid, owner_user_id=user.id,
                            content="查订单")["run_id"]

    def _find(call_key: str):
        return runner.find_or_create_child_run(
            actor_user_id=user.id, parent_run_id=parent, conversation_id=cid,
            parent_call_key=call_key, skill_id=skill.id,
            inputs={"order_id": ORDER_ANCHOR}, mode="formal")

    first, error = _find("call-replay")
    assert error is None and first.parent_call_key == "call-replay"
    replayed, error = _find("call-replay")  # 同调用键重放：查回原子运行
    assert error is None and replayed.id == first.id
    other, error = _find("call-other")  # 另一调用是另一原子运行
    assert error is None and other.id != first.id
    assert {r.parent_call_key for r in _child_of(env, parent)} == {
        "call-replay", "call-other"}
    _drain(saver, session)  # 清空队列（两个子运行执行至终态）


def test_child_rejection_returns_structured_error(env, saver, monkeypatch):
    """创建被拒（技能停用）：错误作为该调用的结果回填，循环继续不中断。"""
    session, user = env["session"], env["user"]
    skill, _ = _skill(env, _wf_lookup())
    crud.set_skill_status(session, actor_user_id=user.id, skill_id=skill.id,
                          status="disabled")
    session.commit()

    factory = _scripted_chat([
        AgentTurnResult(ok=True, content="", tool_calls=[
            _run_workflow_call(skill.id, {"order_id": ORDER_ANCHOR}, "call-x")]),
        AgentTurnResult(ok=True, content="技能已停用，无法运行。"),
    ])
    monkeypatch.setattr(agent_runner, "chat_factory", factory)
    cid = env["new_conversation"]()
    result = submit_message(session, conversation_id=cid,
                            owner_user_id=user.id, content="查订单")
    _drain(saver, session)

    parent = _reload(env, result["run_id"])
    assert parent.status == "succeeded"  # 工具错误不终止对话
    assert _child_of(env, parent.id) == []  # 被拒不产生子运行
    assert parent.waiting_on_run_id is None
    envelope = json.loads(_tool_messages(factory.seen[1])[0]["content"])
    assert envelope["error"] and "停用" in envelope["message"]


# ---------------------------------------------------------------- 结果回填三分支


def test_child_failure_backfills_error_envelope(env, saver, monkeypatch):
    """子运行诚实失败：错误信封回填原工具调用；父对话如实报告后正常完成。"""
    from app.modules.tools.query_database import QueryGatewayUnavailable

    async def _boom(inp, actor):
        raise QueryGatewayUnavailable("查询网关不可用", detail="ConnectError")

    monkeypatch.setattr(runner, "run_query_database", _boom)
    session, user = env["session"], env["user"]
    skill, _ = _skill(env, _wf_lookup())
    factory = _scripted_chat([
        AgentTurnResult(ok=True, content="", tool_calls=[
            _run_workflow_call(skill.id, {"order_id": ORDER_ANCHOR}, "call-f")]),
        AgentTurnResult(ok=True, content="子技能运行失败：网关不可用。"),
    ])
    monkeypatch.setattr(agent_runner, "chat_factory", factory)
    cid = env["new_conversation"]()
    result = submit_message(session, conversation_id=cid,
                            owner_user_id=user.id, content="查订单")
    _drain(saver, session)

    parent = _reload(env, result["run_id"])
    child = _child_of(env, parent.id)[0]
    assert child.status == "failed"
    assert child.error["code"] == "query_gateway_unavailable"
    assert child.output is None  # 失败不伪造输出
    assert parent.status == "succeeded"  # 子失败是工具结果，不是对话失败
    envelope = json.loads(_tool_messages(factory.seen[1])[0]["content"])
    assert envelope["child_run_id"] == child.id
    assert envelope["status"] == "failed"
    assert envelope["error"]["code"] == "query_gateway_unavailable"
    assert "output" not in envelope  # 运行 ID/调度成功 ≠ 业务成功


def test_child_ask_pauses_both_levels_then_completes(env, saver, monkeypatch):
    """子运行自己的 ask_user：两级同时 waiting_user；答孙问题后逐级收敛。"""
    session, user = env["session"], env["user"]
    skill, _ = _skill(env, _wf_ask())
    factory = _scripted_chat([
        AgentTurnResult(ok=True, content="", tool_calls=[
            _run_workflow_call(skill.id, {"order_id": ORDER_ANCHOR}, "call-a")]),
        AgentTurnResult(ok=True, content="子技能已按摘要完成。"),
    ])
    monkeypatch.setattr(agent_runner, "chat_factory", factory)
    cid = env["new_conversation"]()
    result = submit_message(session, conversation_id=cid,
                            owner_user_id=user.id, content="查 30 号订单")
    parent_id = result["run_id"]
    _drain(saver, session)

    parent = _reload(env, parent_id)
    child = _child_of(env, parent_id)[0]
    # 两级同时等待：父等子运行，子等用户回答
    assert parent.status == "waiting_user"
    assert parent.waiting_on_run_id == child.id
    assert _reload(env, child.id).status == "waiting_user"
    questions = list(session.execute(
        select(UserQuestion).where(UserQuestion.run_id == child.id)).scalars())
    assert len(questions) == 1 and questions[0].status == "open"

    # 回答孙问题 → 子运行收敛 → 唤醒父任务 → 对话完成
    runner.accept_skill_answer(session, run_id=child.id,
                               question_id=questions[0].id,
                               owner_user_id=user.id, answer="summary")
    _drain(saver, session)

    child, parent = _reload(env, child.id), _reload(env, parent_id)
    assert child.status == "succeeded"
    assert child.output == {"mode": "summary", "order_id": ORDER_ANCHOR}
    assert parent.status == "succeeded"
    envelope = json.loads(_tool_messages(factory.seen[1])[0]["content"])
    assert envelope["status"] == "succeeded"
    assert envelope["output"] == {"mode": "summary", "order_id": ORDER_ANCHOR}


def test_child_question_answerable_via_conversation_channel(
        env, saver, monkeypatch):
    """P07 验收发现：子技能运行的问题要能经会话答案端点作答（对话表单与
    运行记录页都提交到该端点）。快照须浮出子运行问题；接受后恢复走技能
    通道（skill_resume），子运行收敛并唤醒父任务——不是对话恢复在空线程
    上以 invalid_interrupt 失败。"""
    session, user = env["session"], env["user"]
    skill, _ = _skill(env, _wf_ask())
    factory = _scripted_chat([
        AgentTurnResult(ok=True, content="", tool_calls=[
            _run_workflow_call(skill.id, {"order_id": ORDER_ANCHOR}, "call-a")]),
        AgentTurnResult(ok=True, content="子技能已按明细完成。"),
    ])
    monkeypatch.setattr(agent_runner, "chat_factory", factory)
    cid = env["new_conversation"]()
    result = submit_message(session, conversation_id=cid,
                            owner_user_id=user.id, content="查 30 号订单")
    parent_id = result["run_id"]
    _drain(saver, session)
    child = _child_of(env, parent_id)[0]
    assert _reload(env, child.id).status == "waiting_user"

    # 快照浮出子运行的开放问题（对话表单唯一提交入口的依据）
    snap = conversation_snapshot(
        session, conversation_id=cid, owner_user_id=user.id)
    assert snap["active_run"]["status"] == "waiting_user"
    assert [q["run_id"] for q in snap["open_questions"]] == [child.id]
    question_id = snap["open_questions"][0]["question_id"]

    # 经会话答案端点作答 → 技能通道恢复 → 子运行收敛 → 父任务唤醒完成
    outcome = accept_conversation_answer(
        session, conversation_id=cid, question_id=question_id,
        owner_user_id=user.id, answer="summary")
    assert outcome["status"] == "accepted"
    job_kind = session.execute(
        select(Job.kind).where(Job.id == outcome["job_id"])).scalar_one()
    assert job_kind == "skill_resume"  # 不是 conversation_resume
    _drain(saver, session)

    child, parent = _reload(env, child.id), _reload(env, parent_id)
    assert child.status == "succeeded"
    assert child.output == {"mode": "summary", "order_id": ORDER_ANCHOR}
    assert parent.status == "succeeded"

    # 答过的子问题在快照中关闭，不再浮出
    snap = conversation_snapshot(
        session, conversation_id=cid, owner_user_id=user.id)
    assert snap["active_run"] is None
    assert snap["open_questions"] == []


# ---------------------------------------------------------------- 取消


def test_stop_propagates_to_child_and_cancels_both(env, saver, monkeypatch):
    """停止会话：父任务与未终态子运行一并取消（子运行等待窗口直接终态）。"""
    session, user = env["session"], env["user"]
    skill, _ = _skill(env, _wf_ask())
    factory = _scripted_chat([
        AgentTurnResult(ok=True, content="", tool_calls=[
            _run_workflow_call(skill.id, {"order_id": ORDER_ANCHOR}, "call-c")]),
        AgentTurnResult(ok=True, content="done"),
    ])
    monkeypatch.setattr(agent_runner, "chat_factory", factory)
    cid = env["new_conversation"]()
    parent_id = submit_message(session, conversation_id=cid,
                               owner_user_id=user.id,
                               content="查 30 号订单")["run_id"]
    _drain(saver, session)  # 父停泊 + 子运行问孙问题 → 两级等待

    outcome = stop_conversation(session, conversation_id=cid, owner_user_id=user.id)
    session.commit()
    assert outcome["status"] == "cancelled"
    assert list(outcome["child_runs"].values()) == ["cancelled"]

    parent = _reload(env, parent_id)
    child = _child_of(env, parent_id)[0]
    assert parent.status == "cancelled" and parent.waiting_on_run_id is None
    assert child.status == "cancelled"
    for run_id in (parent.id, child.id):
        assert any(e.event_type == "run_finished" and e.payload["status"] == "cancelled"
                   for e in _events(env, run_id))
    # 孙问题一并失效；残留唤醒任务空转不复活任何一方
    question = session.execute(
        select(UserQuestion).where(UserQuestion.run_id == child.id)).scalar_one()
    assert question.status == "cancelled"
    _drain(saver, session)
    assert _reload(env, parent_id).status == "cancelled"
    assert _reload(env, child.id).status == "cancelled"


def test_direct_child_cancel_wakes_parent(env, saver, monkeypatch):
    """直接取消子运行（answers.cancel_run 路径）：父任务被唤醒并收到取消信封。"""
    session, user = env["session"], env["user"]
    skill, _ = _skill(env, _wf_ask())
    factory = _scripted_chat([
        AgentTurnResult(ok=True, content="", tool_calls=[
            _run_workflow_call(skill.id, {"order_id": ORDER_ANCHOR}, "call-d")]),
        AgentTurnResult(ok=True, content="子技能运行已取消。"),
    ])
    monkeypatch.setattr(agent_runner, "chat_factory", factory)
    cid = env["new_conversation"]()
    parent_id = submit_message(session, conversation_id=cid,
                               owner_user_id=user.id,
                               content="查 30 号订单")["run_id"]
    _drain(saver, session)  # 两级等待

    child = _child_of(env, parent_id)[0]
    outcome = cancel_run(session, run_id=child.id, owner_user_id=user.id)
    assert outcome["status"] == "cancelled"
    _drain(saver, session)  # 唤醒任务：父任务恢复并收到 cancelled 信封

    child, parent = _reload(env, child.id), _reload(env, parent_id)
    assert child.status == "cancelled"
    assert parent.status == "succeeded"  # 取消是工具结果，对话如实收尾
    assert parent.waiting_on_run_id is None
    envelope = json.loads(_tool_messages(factory.seen[1])[0]["content"])
    assert envelope["child_run_id"] == child.id
    assert envelope["status"] == "cancelled"
