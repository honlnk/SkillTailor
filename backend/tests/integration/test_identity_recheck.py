"""P27/F1 回归：对话执行期身份复查与模型请求中停用（失败先行）。

问题：ActorScope 在图构建时冻结进执行器闭包，任务入口查过一次后，
执行中途停用账号/收回客户范围不影响在途对话——工具照常执行、模型继续
请求。修复口径：每轮模型请求前、模型返回进入工具前、每个工具调用前、
恢复执行前重新解析身份授权；不可解析即关闭式失败（actor_unavailable），
在途模型请求允许发生且其用量由计量 chat 如实记录，已提交动作保留记录
不伪造回滚。
"""

from __future__ import annotations

import uuid
from decimal import Decimal

import pytest
from sqlalchemy import delete, select

from app.infrastructure.db import get_session_factory
from app.modules.agent.loop import AgentTurnResult
from app.modules.conversations import agent_runner
from app.modules.conversations.service import submit_message
from app.modules.identity import models as identity_models
from app.modules.identity import service as identity_service
from app.modules.models import provider_models as pmodels
from app.modules.models import provider_service as svc
from app.modules.models.model_entry import ToolCallAggregated
from app.modules.runtime_models import Run, RunEvent
from app.modules.worker import run_worker_once

PASSWORD = "t-P27f1-pw-abcdef-123456"


@pytest.fixture()
def env():
    session = get_session_factory()()
    prefix = f"t-p27f1-{uuid.uuid4().hex[:8]}"
    user, _ = identity_service.create_user(
        session, actor_role="admin", username=f"{prefix}-user",
        password=PASSWORD, display_name="P27/F1 用户", customer_ids=[1])
    # 合成 Provider：_ensure_run_pinned 需要有效的选择指针快照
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
    yield {"session": session, "user": user, "provider": provider}

    session.rollback()
    from tests.fixtures import cleanup_runs
    cleanup_runs(session, [user.id])
    from app.modules.conversations.models import Conversation, ConversationMessage
    session.execute(delete(ConversationMessage).where(ConversationMessage.conversation_id.in_(
        select(Conversation.id).where(Conversation.owner_user_id == user.id))))
    session.execute(delete(Conversation).where(Conversation.owner_user_id == user.id))
    session.execute(delete(pmodels.ModelCall).where(
        pmodels.ModelCall.provider_id == provider.id))
    pointer = session.get(pmodels.ProviderSelection, svc.SELECTION_ROW_ID)
    if pointer is not None and pointer.provider_id == provider.id:
        session.execute(delete(pmodels.ProviderSelection).where(
            pmodels.ProviderSelection.id == 1))
        session.execute(pmodels.ProviderSelection.__table__.insert().values(
            id=1, provider_id="00000000-0000-0000-0000-ds0000000001",
            provider_revision_id="00000000-0000-0000-0000-ds00000000c1",
            price_revision_id="00000000-0000-0000-0000-ds00000000p1"))
    session.execute(delete(pmodels.PriceRevision).where(
        pmodels.PriceRevision.provider_id == provider.id))
    session.execute(delete(pmodels.ProviderRevision).where(
        pmodels.ProviderRevision.provider_id == provider.id))
    session.execute(delete(pmodels.Provider).where(pmodels.Provider.id == provider.id))
    session.execute(delete(identity_models.AuthSession).where(
        identity_models.AuthSession.user_id == user.id))
    session.execute(delete(identity_models.UserCustomerScope).where(
        identity_models.UserCustomerScope.user_id == user.id))
    session.execute(delete(identity_models.User).where(identity_models.User.id == user.id))
    session.commit()
    session.close()


@pytest.fixture()
def saver():
    from app.infrastructure.checkpointer import build_checkpointer_from_settings

    return build_checkpointer_from_settings()


def _drain(saver, session, *, limit: int = 10) -> list[dict]:
    outcomes = []
    for _ in range(limit):
        outcome = run_worker_once(saver, f"test-{uuid.uuid4().hex[:8]}", lease_seconds=60)
        if outcome["status"] == "idle":
            break
        outcomes.append(outcome)
    session.commit()
    session.expire_all()
    return outcomes


def _scripted_factory(rounds: list[AgentTurnResult], on_first_call=None):
    """脚本化 chat；首轮调用期间执行 on_first_call（模拟在途模型请求时停用）。"""
    seen: list[list[dict]] = []
    script = list(rounds)

    def factory(*, actor, run, tools):
        def chat(messages):
            seen.append(list(messages))
            if len(seen) == 1 and on_first_call is not None:
                on_first_call()  # 在途模型请求期间身份被收回
            idx = min(len(seen) - 1, len(script) - 1)
            return script[idx]
        return chat

    factory.seen = seen
    return factory


def _run_row(session, run_id: str) -> Run:
    session.expire_all()
    return session.get(Run, run_id)


def _tool_events(session, run_id: str) -> list[RunEvent]:
    return [e for e in session.execute(
        select(RunEvent).where(RunEvent.task_id == run_id)
        .order_by(RunEvent.sequence)).scalars()
        if e.event_type in ("tool_started", "tool_completed")]


def test_disable_during_inflight_model_request_closes_run(env, saver, monkeypatch):
    """模型请求在途时停用账号：在途轮如实发生，返回后不执行工具、不再请求。"""
    session, user = env["session"], env["user"]

    def disable_user() -> None:
        admin_session = get_session_factory()()  # 独立会话：管理员在别处停用
        try:
            identity_service.set_user_status(
                admin_session, actor_role="admin", actor_user_id="admin-console",
                target_user_id=user.id, status="disabled")
        finally:
            admin_session.close()

    factory = _scripted_factory([
        AgentTurnResult(ok=True, content="", tool_calls=[
            ToolCallAggregated(id="c1", name="query_database",
                               arguments='{"resource": "orders", "filters": []}')]),
        AgentTurnResult(ok=True, content="不应到达"),
    ], on_first_call=disable_user)
    monkeypatch.setattr(agent_runner, "chat_factory", factory)

    from app.modules.conversations.service import create_conversation
    cid = create_conversation(session, owner_user_id=user.id, title=None).id
    result = submit_message(session, conversation_id=cid,
                            owner_user_id=user.id, content="查订单")
    _drain(saver, session)

    run = _run_row(session, result["run_id"])
    assert run.status == "failed", run.output
    assert run.error is not None and run.error["code"] == "actor_unavailable"
    assert len(factory.seen) == 1        # 在途轮发生且如实保留；无第二轮模型请求
    assert _tool_events(session, run.id) == []  # 模型返回后未进入任何工具


def test_scope_cleared_mid_run_fails_closed(env, saver, monkeypatch):
    """执行中收回全部客户范围：与停用同语义，工具前重解析即关闭。"""
    session, user = env["session"], env["user"]

    def clear_scope() -> None:
        admin_session = get_session_factory()()
        try:
            identity_service.replace_customer_scope(
                admin_session, user_id=user.id, customer_ids=[])
            admin_session.commit()  # replace_customer_scope 不自带提交
        finally:
            admin_session.close()

    factory = _scripted_factory([
        AgentTurnResult(ok=True, content="", tool_calls=[
            ToolCallAggregated(id="c1", name="query_database",
                               arguments='{"resource": "orders", "filters": []}')]),
    ], on_first_call=clear_scope)
    monkeypatch.setattr(agent_runner, "chat_factory", factory)

    from app.modules.conversations.service import create_conversation
    cid = create_conversation(session, owner_user_id=user.id, title=None).id
    result = submit_message(session, conversation_id=cid,
                            owner_user_id=user.id, content="查订单")
    _drain(saver, session)

    run = _run_row(session, result["run_id"])
    assert run.status == "failed"
    assert run.error is not None and run.error["code"] == "actor_unavailable"
    assert len(factory.seen) == 1
    assert _tool_events(session, run.id) == []


def test_guard_pass_keeps_normal_tool_flow(env, saver, monkeypatch):
    """身份全程有效：复查不改变既有执行（工具执行 + 第二轮收尾）。"""
    session, user = env["session"], env["user"]
    factory = _scripted_factory([
        AgentTurnResult(ok=True, content="", tool_calls=[
            ToolCallAggregated(id="c1", name="query_database",
                               arguments='{"resource": "orders", "filters": []}')]),
        AgentTurnResult(ok=True, content="查询完成。"),
    ])
    monkeypatch.setattr(agent_runner, "chat_factory", factory)

    from app.modules.conversations.service import create_conversation
    cid = create_conversation(session, owner_user_id=user.id, title=None).id
    result = submit_message(session, conversation_id=cid,
                            owner_user_id=user.id, content="查订单")
    outcomes = _drain(saver, session)

    run = _run_row(session, result["run_id"])
    assert run.status == "succeeded", (run.status, run.output, outcomes)
    assert len(factory.seen) == 2          # 第二轮模型正常发生
    tools = _tool_events(session, run.id)
    assert [t.event_type for t in tools] == ["tool_started", "tool_completed"]
