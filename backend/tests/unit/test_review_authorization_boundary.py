"""复核修复批 R1 离线回归：授权版本变化关闭在途执行段；迁移不误伤父子等待。

全部测试离线：图执行用脚本化模型与桩执行器，`_cancel_requested` 打桩避免
测试进程连接任何数据库；入口收敛用桩会话。真实迁移演练（升级两次、数据
副本）在独立测试库的集成测试里做，这里只做源码结构守卫。
"""

from __future__ import annotations

import runpy
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest

from app.modules.agent.loop import (
    STOP_ACTOR_UNAVAILABLE,
    AgentTurnResult,
)
from app.modules.conversations import agent_runner
from app.modules.models.model_entry import ToolCallAggregated
from app.modules.tools.authorization import ActorScope

_MIGRATIONS = Path(__file__).parents[2] / "migrations" / "versions"


def _actor(version: int, customers: frozenset[int] = frozenset({1})) -> ActorScope:
    return ActorScope(user="user-a", customer_ids=customers,
                      registered=True, authorization_version=version)


def _run_stub(**extra) -> SimpleNamespace:
    base = dict(owner_user_id="user-a", id="run-a", conversation_id="conv-a",
                cancel_requested_at=None, status="waiting_user",
                authorization_version=1, model_pinned={"provider": "p"})
    base.update(extra)
    return SimpleNamespace(**base)


@pytest.mark.parametrize(("changed", "case"), [
    (lambda: _actor(2, frozenset({2})), "A→B"),
    (lambda: None, "A→空或账号停用"),
])
def test_inflight_scope_version_change_closes_segment(monkeypatch, changed, case):
    """模型请求在途期间改权/停用：在途轮用量如实保留，其工具与后续轮次一律关闭。"""
    seen: list[dict] = []
    executed: list[str] = []
    current = [_actor(1)]
    run = _run_stub()

    def chat(messages):
        seen.append({"event": "model"})
        if len(seen) == 1:
            current[0] = changed()  # 模型请求在途期间授权发生变化
            return AgentTurnResult(ok=True, content="", tool_calls=[
                ToolCallAggregated(id="q1", name="query_database", arguments="{}"),
                ToolCallAggregated(id="q2", name="query_database", arguments="{}"),
            ])
        raise AssertionError("不得在授权变化后发起下一轮模型")

    def guard_tool(name, arguments, call_id=""):
        def execute(tool_name, args, call=""):
            executed.append(call)
            return "{}"
        return execute

    monkeypatch.setattr(agent_runner, "get_actor_scope", lambda _: current[0])
    monkeypatch.setattr(agent_runner, "chat_factory", lambda **kwargs: chat)
    monkeypatch.setattr(agent_runner, "build_tool_schemas", lambda: [])
    monkeypatch.setattr(agent_runner, "_with_tool_events", guard_tool)
    monkeypatch.setattr(agent_runner, "_cancel_requested", lambda run_id: False)
    app = agent_runner._build_app(None, run=run, actor=current[0])
    state = app.invoke({"messages": [{"role": "user", "content": case}]})

    assert state["stop_reason"] == STOP_ACTOR_UNAVAILABLE
    assert len(seen) == 1, "在途轮完成后不得再发起模型"
    assert executed == [], "旧 A 范围与变化后的工具一律不执行"


def test_scope_change_between_tools_keeps_first_but_skips_old_second(monkeypatch):
    """两个工具之间授权变化：已提交的第一个保留，第二个不再以旧范围执行。"""
    current = [_actor(1)]
    executed: list[str] = []
    run = _run_stub()

    def first_tool(name, arguments, call_id=""):
        def execute(tool_name, args, call=""):
            executed.append(call)
            if call == "first":
                current[0] = _actor(2, frozenset({2}))  # 工具之间授权变化
            return "{}"
        return execute

    monkeypatch.setattr(agent_runner, "get_actor_scope", lambda _: current[0])
    monkeypatch.setattr(agent_runner, "chat_factory", lambda **kwargs: lambda messages:
        AgentTurnResult(ok=True, content="", tool_calls=[
            ToolCallAggregated(id="first", name="query_database", arguments="{}"),
            ToolCallAggregated(id="second", name="query_database", arguments="{}"),
        ]))
    monkeypatch.setattr(agent_runner, "build_tool_schemas", lambda: [])
    monkeypatch.setattr(agent_runner, "_with_tool_events", first_tool)
    monkeypatch.setattr(agent_runner, "_cancel_requested", lambda run_id: False)
    app = agent_runner._build_app(None, run=run, actor=current[0])
    state = app.invoke({"messages": []})

    assert executed == ["first"]
    assert state["stop_reason"] == STOP_ACTOR_UNAVAILABLE
    assert [m["tool_call_id"] for m in state["messages"] if m["role"] == "tool"] == ["first"]


@pytest.mark.parametrize("status", ["waiting_user", "running"])
def test_resume_rechecks_original_authorization_before_graph_build(monkeypatch, status):
    """恢复执行前授权版本已变化：运行关闭式收敛，不借 checkpoint 以新身份继续。"""
    run = _run_stub(status=status)
    session = MagicMock()
    session.execute.return_value.scalar_one.return_value = run
    job = SimpleNamespace(payload='{"run_id":"run-a","question_id":"q1","answer":"继续"}')
    monkeypatch.setattr(agent_runner, "get_actor_scope", lambda _: _actor(2, frozenset({2})))
    closed: dict = {}
    monkeypatch.setattr(agent_runner, "fail_run_with_error",
                        lambda s, rid, *, code, payload=None: closed.update(code=code))
    # 收尾修正（R5）：授权变化收敛路径会经全局会话工厂失效开放问题，
    # 离线测试必须桩掉该数据库入口（R2 事故教训：不拦截即触碰真实连接）
    cancelled_questions: list[str] = []
    monkeypatch.setattr(agent_runner, "_cancel_open_questions",
                        lambda run_id: cancelled_questions.append(run_id))

    def boom(*args, **kwargs):
        raise AssertionError("授权已变化的运行不得重建图继续执行")

    monkeypatch.setattr(agent_runner, "_build_app", boom)
    monkeypatch.setattr(agent_runner, "_ensure_run_pinned", lambda *a, **k: None)
    result = agent_runner.execute_conversation_resume_job(None, session, job)

    assert result == "authorization_changed"
    assert closed["code"] == "authorization_changed"
    assert cancelled_questions == ["run-a"], "关闭式终止必须一并失效开放问题"


def test_takeover_rejects_stale_authorization_before_rebuild(monkeypatch):
    """崩溃接管是新执行时段：启动版本已变化的运行关闭式失败，不换范围续跑。"""
    run = _run_stub(status="running")
    session = MagicMock()
    session.execute.return_value.scalar_one.return_value = run
    monkeypatch.setattr(agent_runner, "get_actor_scope", lambda _: _actor(2, frozenset({2})))
    closed: dict = {}
    monkeypatch.setattr(agent_runner, "fail_run_with_error",
                        lambda s, rid, *, code, payload=None: closed.update(code=code))

    def boom(*args, **kwargs):
        raise AssertionError("授权已变化的运行不得重建图接管续跑")

    monkeypatch.setattr(agent_runner, "_build_app", boom)
    monkeypatch.setattr(agent_runner, "_ensure_run_pinned", lambda *a, **k: None)
    result = agent_runner.start_conversation_run(None, session, "run-a")

    assert result["status"] == "failed"
    assert result["error"]["code"] == "authorization_changed"
    assert closed["code"] == "authorization_changed"


def test_waiting_parent_is_not_stale_migration_candidate():
    """父的开放问题在子运行上：等待指针本身就是可排水证据，不得判为 stale。"""
    namespace = runpy.run_path(
        str(_MIGRATIONS / "f4c6e8a2b1d9_f4_upgrade_abort_stale_waiting_runs.py"))
    sql = namespace["_STALE_SQL"]
    assert "waiting_on_run_id IS NULL" in sql, "旧迁移会误取消等待子运行的父任务"
    cascade = namespace["_CASCADE_SQL"]
    assert "parent_task_id" in cascade, "中止候选必须经父子链收敛等待中的父任务"


def test_compensation_migration_converges_orphaned_children_only():
    """已误取消部署的补偿：只收敛仍非终态的孤儿子运行，历史完成不动。"""
    namespace = runpy.run_path(
        str(_MIGRATIONS / "e6c9b3d7f2a4_r1_upgrade_abort_parent_cascade.py"))
    sql = namespace["_ORPHAN_SQL"]
    assert "parent_task_id" in sql, "补偿必须沿父子链定位孤儿子运行"
    assert "upgrade_aborted" in sql, "只对齐确因升级中止被取消的父任务"
    assert "NOT IN" in sql, "已终态的子运行一律不动，不伪造/不重放"


def test_migrations_reuse_committed_cancelled_event_instead_of_reinsert():
    """收尾 R5：已有取消终态事件时读取并复用，不重插同 dedup_key 终态事件。

    真实 MySQL 行为回归在 tests/integration/test_upgrade_terminal_event_reuse.py
    （1062 冲突红→绿）；此处锁源码结构，防止两条迁移回退成直接 INSERT。
    """
    for filename, anchor in (
        ("f4c6e8a2b1d9_f4_upgrade_abort_stale_waiting_runs.py", "_abort_one"),
        ("e6c9b3d7f2a4_r1_upgrade_abort_parent_cascade.py", "upgrade"),
    ):
        source = (_MIGRATIONS / filename).read_text(encoding="utf-8")
        assert "def _cancelled_event_exists" in source, (
            f"{filename} 缺少同键已提交事件复用守卫（升级会撞 1062）")
        anchor_pos = source.index(f"def {anchor}")
        call = source.find("not _cancelled_event_exists(conn", anchor_pos)
        assert call != -1, (
            f"{filename} 的收敛路径（{anchor}）必须先查同键已提交事件再决定是否插入")


def test_compensation_running_cancel_request_not_refreshed():
    """running 孤儿子运行的取消请求不覆盖更早的请求（重跑幂等）。"""
    source = (_MIGRATIONS /
              "e6c9b3d7f2a4_r1_upgrade_abort_parent_cascade.py").read_text(
                  encoding="utf-8")
    assert "cancel_requested_at IS NULL" in source, (
        "running 分支必须带 IS NULL 守卫，迁移重跑不得刷新既有取消请求")
