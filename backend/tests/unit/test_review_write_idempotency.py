"""复核修复批 R2.1/R2.2 离线回归：写工具幂等结果的可靠传回与上传重放。

- R2.2：首次执行/复用状态必须由同一幂等结果传回（不得独立预查）；同一
  调用双 Worker 并发时，已提交业务写、成果事件、结果记录各一次，参数
  不同关闭式拒绝。屏障 + 可控线程模拟双 Worker 事件序。
- R2.1：新建共享成功→崩溃→Worker 接管重放，必须先复用已提交结果再谈
  预检——首次成功不得被重放时的同名冲突挡住。

只使用进程内/临时文件 SQLite 与桩业务写；MySQL 真实并发与真实服务链路
由既有 integration 套件（独立测试库）负责。
"""

from __future__ import annotations

import json
import threading
from types import SimpleNamespace

import pytest
from sqlalchemy import create_engine, select
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.infrastructure.db import Base
from app.modules.agent import repository_tools, skill_tools, tool_idempotency
from app.modules.agent.skill_tools import SkillAuthoringGuard
from app.modules.agent.tool_idempotency import (
    ToolCallConflict,
    canonical_arguments_hash,
    execute_recorded_write,
)
from app.modules.conversations import models as conversation_models  # noqa: F401
from app.modules.conversations.models import ConversationMessage
from app.modules.runtime import records
from app.modules.runtime_models import RunEvent, ToolCallResult, UserQuestion
from app.modules.tools.authorization import ActorScope

_CREATE_ARGS = '{"action":"create","name":"n1"}'
_SHARE_ARGS = json.dumps({
    "skill_id": "sk-1", "revision_id": "rev-1",
    "display_version": "1.0", "name": "shared-name",
}, sort_keys=True)


def _actor() -> ActorScope:
    return ActorScope(user="u1", customer_ids=frozenset({1}), registered=True)


@pytest.fixture()
def factory(monkeypatch):
    """进程内独立库；幂等模块与事件发布的会话工厂都定向到它。"""
    engine = create_engine(
        "sqlite+pysqlite:///:memory:",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(engine, tables=[
        ToolCallResult.__table__, RunEvent.__table__,
        ConversationMessage.__table__, UserQuestion.__table__,
    ])
    factory = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)
    monkeypatch.setattr(tool_idempotency, "get_session_factory", lambda: factory)
    monkeypatch.setattr(records, "_new_session", factory)
    yield factory
    engine.dispose()


# ---------------------------------------------------------------- R2.2 API 契约


def test_execute_recorded_write_returns_replay_status(factory):
    """首次/复用状态由同一幂等结果传回；调用方不再依赖独立预查。"""
    calls: list[str] = []

    def business(session):
        calls.append("exec")
        return {"skill_id": "s1", "revision_no": 1}

    first = execute_recorded_write("run-1", "manage_workflows",
                                   _CREATE_ARGS, "call-1", business)
    assert first.replayed is False
    assert first.result == {"skill_id": "s1", "revision_no": 1}

    replay = execute_recorded_write("run-1", "manage_workflows",
                                    _CREATE_ARGS, "call-1", business)
    assert replay.replayed is True
    assert replay.result == first.result
    assert calls == ["exec"], "复用已提交结果时不得再次执行业务写"

    with pytest.raises(ToolCallConflict):
        execute_recorded_write("run-1", "manage_workflows",
                               '{"action":"create","name":"other"}', "call-1",
                               business)


def test_reuse_recorded_result_fast_path(factory):
    """重放快路径：无记录返回 None；有记录先校验参数哈希再返回结果。"""
    from app.modules.agent.tool_idempotency import reuse_recorded_result

    assert reuse_recorded_result("run-1", "upload_skill", _SHARE_ARGS,
                                 "call-1") is None

    execute_recorded_write("run-1", "upload_skill", _SHARE_ARGS, "call-1",
                           lambda session: {"shared": True, "version_id": "v-1"})
    recorded = reuse_recorded_result("run-1", "upload_skill", _SHARE_ARGS,
                                     "call-1")
    assert recorded == {"shared": True, "version_id": "v-1"}

    with pytest.raises(ToolCallConflict):
        reuse_recorded_result("run-1", "upload_skill", '{"skill_id":"x"}',
                              "call-1")


# ---------------------------------------------------------------- R2.2 双 Worker 并发


@pytest.fixture()
def concurrent_env(factory, tmp_path, monkeypatch):
    """临时文件库 + 两个独立连接：SQLite 写锁下仍能复现唯一约束收敛。"""
    engine = create_engine(
        f"sqlite+pysqlite:///{tmp_path}/concurrent.db",
        connect_args={"check_same_thread": False, "timeout": 30},
    )
    Base.metadata.create_all(engine, tables=[
        ToolCallResult.__table__, RunEvent.__table__,
        ConversationMessage.__table__, UserQuestion.__table__,
    ])
    file_factory = sessionmaker(bind=engine, autoflush=False,
                                expire_on_commit=False)
    monkeypatch.setattr(tool_idempotency, "get_session_factory",
                        lambda: file_factory)
    monkeypatch.setattr(records, "_new_session", file_factory)
    yield file_factory
    engine.dispose()


def test_concurrent_same_call_commits_write_and_record_once(concurrent_env):
    """双 Worker 同时执行同调用：已提交业务写与结果记录各一次，输家复用。"""
    start_gate = threading.Barrier(2, timeout=10)
    commit_gate = threading.Barrier(2, timeout=10)
    outcomes: dict[str, object] = {}

    def business(session):
        # 两边都通过预查（记录尚不存在）进入业务执行，屏障对齐提交窗口
        commit_gate.wait()
        session.add(ConversationMessage(
            conversation_id="c1", role="assistant", content="w", run_id="run-1"))
        return {"skill_id": "s1", "revision_no": 1}

    def worker(tag: str) -> None:
        start_gate.wait()
        outcomes[tag] = execute_recorded_write(
            "run-1", "manage_workflows", _CREATE_ARGS, "call-1", business)

    threads = [threading.Thread(target=worker, args=("a",)),
               threading.Thread(target=worker, args=("b",))]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(15)

    assert set(outcomes) == {"a", "b"}
    statuses = sorted(o.replayed for o in outcomes.values())
    assert statuses == [False, True], "先提交者首次执行，后到者复用其结果"
    assert all(o.result == {"skill_id": "s1", "revision_no": 1}
               for o in outcomes.values())

    session = concurrent_env()
    try:
        assert len(session.execute(select(ConversationMessage)).scalars().all()) == 1
        assert len(session.execute(select(ToolCallResult)).scalars().all()) == 1
    finally:
        session.close()


def test_manage_executor_concurrent_emits_skill_updated_once(concurrent_env):
    """双 Worker 走完整执行器：skill_updated 成果事件只由胜者发一次。"""
    start_gate = threading.Barrier(2, timeout=10)
    commit_gate = threading.Barrier(2, timeout=10)
    outputs: dict[str, str] = {}
    guards = {"a": SkillAuthoringGuard(), "b": SkillAuthoringGuard()}

    def dispatch(session, user, args):  # 替身业务写：与真实服务同形
        commit_gate.wait()
        session.add(ConversationMessage(
            conversation_id="c1", role="assistant", content="w", run_id="run-1"))
        return {"skill_id": "s1", "name": "n", "action": args["action"]}

    monkey_dispatch = dispatch
    original = skill_tools._dispatch
    skill_tools._dispatch = monkey_dispatch  # 线程内共享替身；结束恢复
    try:
        def worker(tag: str) -> None:
            executor = skill_tools.make_manage_workflows_executor(
                _actor(), guards[tag], emit_run_id="run-1",
                record_run_id="run-1")
            start_gate.wait()
            outputs[tag] = executor("manage_workflows", _CREATE_ARGS, "call-1")

        threads = [threading.Thread(target=worker, args=("a",)),
                   threading.Thread(target=worker, args=("b",))]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join(15)
    finally:
        skill_tools._dispatch = original

    payloads = {tag: json.loads(out) for tag, out in outputs.items()}
    assert all(p.get("skill_id") == "s1" for p in payloads.values()), payloads

    session = concurrent_env()
    try:
        events = session.execute(
            select(RunEvent).where(RunEvent.event_type == "skill_updated")
        ).scalars().all()
        assert len(events) == 1, f"成果事件必须只发一次，实际 {len(events)}"
        assert len(session.execute(
            select(ConversationMessage)).scalars().all()) == 1
    finally:
        session.close()
    # 两个"进程"各自的守卫各消耗一次真实执行尝试（进程内状态，非已提交副作用）
    assert all(g.submissions == 1 for g in guards.values())


def test_manage_executor_replay_skips_quota_dispatch_and_event(factory):
    """重放复用已提交结果：业务写不再执行、额度不消耗、成果事件不重发。"""
    execute_recorded_write(
        "run-1", "manage_workflows", _CREATE_ARGS, "call-1",
        lambda session: {"skill_id": "s1", "name": "n", "revision_no": 1})

    dispatched: list[dict] = []
    monkey_me = pytest.MonkeyPatch()
    try:
        monkey_me.setattr(skill_tools, "_dispatch",
                          lambda s, u, a: dispatched.append(a)
                          or {"skill_id": "s2"})
        guard = SkillAuthoringGuard()
        executor = skill_tools.make_manage_workflows_executor(
            _actor(), guard, emit_run_id="run-1", record_run_id="run-1")
        out = json.loads(executor("manage_workflows", _CREATE_ARGS, "call-1"))
    finally:
        monkey_me.undo()

    assert out == {"skill_id": "s1", "name": "n", "revision_no": 1}
    assert dispatched == []
    assert guard.submissions == 0, "重放不得消耗制作额度"
    session = factory()
    try:
        assert session.execute(
            select(RunEvent).where(RunEvent.event_type == "skill_updated")
        ).scalars().all() == []
    finally:
        session.close()


def test_manage_executor_first_execution_emits_event_once(factory):
    """首次执行：业务写一次、额度消耗一次、成果事件一次。"""
    dispatched: list[dict] = []
    monkey_me = pytest.MonkeyPatch()
    try:
        monkey_me.setattr(skill_tools, "_dispatch",
                          lambda s, u, a: dispatched.append(a)
                          or {"skill_id": "s1", "name": "n"})
        guard = SkillAuthoringGuard()
        executor = skill_tools.make_manage_workflows_executor(
            _actor(), guard, emit_run_id="run-1", record_run_id="run-1")
        out = json.loads(executor("manage_workflows", _CREATE_ARGS, "call-1"))
    finally:
        monkey_me.undo()

    assert out == {"skill_id": "s1", "name": "n"}
    assert len(dispatched) == 1
    assert guard.submissions == 1
    session = factory()
    try:
        events = session.execute(
            select(RunEvent).where(RunEvent.event_type == "skill_updated")
        ).scalars().all()
        assert len(events) == 1
        assert events[0].payload["skill_id"] == "s1"
    finally:
        session.close()


# ---------------------------------------------------------------- R2.1 上传重放


def test_upload_replay_returns_committed_result_before_precheck(
        factory, monkeypatch):
    """新建共享成功→崩溃→接管重放：先返回已提交结果，预检不再运行。

    首次「新建共享」提交后，同名共享已存在；重放若先跑快照预检会被
    同名唯一冲突挡住，首次成功结果永远回不去。
    """
    precheck_calls: list[dict] = []

    def failing_precheck(user_id, **kwargs):
        precheck_calls.append(kwargs)
        return None, ("duplicate_name", "共享名称已存在")

    monkeypatch.setattr(repository_tools, "_build_share_snapshot",
                        failing_precheck)

    committed = {"shared": True, "repository_skill_id": "rs-1",
                 "version_id": "v-1", "version_no": 1, "status": "pending"}
    execute_recorded_write("run-1", "upload_skill", _SHARE_ARGS, "call-1",
                           lambda session: dict(committed))

    executor = repository_tools.make_upload_skill_executor(
        _actor(), record_run_id="run-1",
        question_id_for=lambda call_id: "q-1")
    out = json.loads(executor("upload_skill", _SHARE_ARGS, "call-1"))

    assert out == committed, "重放必须复用首次已提交的共享结果"
    assert precheck_calls == [], "已提交结果存在时不得再运行共享预检"
    assert canonical_arguments_hash(_SHARE_ARGS) == canonical_arguments_hash(
        json.dumps({"skill_id": "sk-1", "revision_id": "rev-1",
                    "display_version": "1.0", "name": "shared-name"}))


def test_upload_first_execution_still_runs_precheck(factory, monkeypatch):
    """无记录（首次/确认等待中崩溃）：预检照常运行，无结果可复用。

    interrupt 在真实图内抛 GraphInterrupt；单元测试无图上下文时 langgraph
    抛 RuntimeError——两者都表示流程停在确认等待点，而不是返回了结果。
    """
    from langgraph.errors import GraphInterrupt

    precheck_calls: list[dict] = []

    def snapshot(user_id, **kwargs):
        precheck_calls.append(kwargs)
        return ({"question": "确认共享？", "params": {"skill_id": "sk-1"}}, None)

    monkeypatch.setattr(repository_tools, "_build_share_snapshot", snapshot)
    executor = repository_tools.make_upload_skill_executor(
        _actor(), record_run_id="run-1",
        question_id_for=lambda call_id: "q-1")
    with pytest.raises((GraphInterrupt, RuntimeError)):
        executor("upload_skill", _SHARE_ARGS, "call-1")
    assert len(precheck_calls) == 1
