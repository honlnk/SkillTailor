"""R3.5 离线回归：工具步骤摘要安全化——不含参数原文/凭据/他人信息。

只使用进程内 SQLite；真实工具执行（HTTP→DB2Rest）由 _execute_query 桩替代。
运行详情页（runs API）与技能运行详情共用 inspection._detail_payload 的
steps 行——这里锁定落库摘要本身：入参只记工具名与参数键名，出参记
状态与行数，业务值不落任何步骤行。
"""

from __future__ import annotations

import pytest
from sqlalchemy import create_engine, select
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.infrastructure.db import Base
from app.modules import minimal_flow
from app.modules.runtime_models import Run, RunStep
from app.modules.skills import runner

# 绑定后才会出现的「敏感原文」：电话与客户 ID 都不得进入任何摘要
SECRET_PHONE = "13800138000"
OTHER_CUSTOMER = "customer-987654"


@pytest.fixture()
def session(monkeypatch):
    """进程内独立库；全局会话工厂定向测试库（record_step 经全局工厂取会话）。"""
    engine = create_engine(
        "sqlite+pysqlite:///:memory:",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(engine, tables=[Run.__table__, RunStep.__table__])
    factory = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)
    from app.infrastructure import db as app_db

    monkeypatch.setattr(app_db, "_session_factory", factory)
    monkeypatch.setattr(minimal_flow, "_new_session", factory)
    monkeypatch.setattr(runner, "_cancel_requested", lambda _run_id: False)
    db_session = factory()
    try:
        yield db_session
    finally:
        db_session.close()
        engine.dispose()


def _ctx() -> runner.RunContext:
    snapshot = runner.RunSnapshot(
        skill_id="s", skill_name="摘要安全", source="current_revision",
        revision_id="r", revision_no=1, display_version="1.0.0",
        files={}, workflow={}, protocol_version="1.0", workflow_id="safe",
        executor_version=runner.EXECUTOR_VERSION, tool_contracts={},
        content_hash="h",
    )
    return runner.RunContext(
        run_id="run-summary-safe", actor_user="owner", definition={},
        contracts={}, snapshot=snapshot)


def _tool_node(monkeypatch, session, arguments: dict):
    node = {"id": "lookup", "tool": "query_database", "arguments": arguments}
    envelope = {"status": "ok", "data": [{"id": 1}, {"id": 2}], "page": {}}
    monkeypatch.setattr(runner, "_execute_query",
                        lambda ctx, state, *, node_id, tool, arguments: envelope)
    return runner._tool_node_fn(_ctx(), node)


def test_tool_input_summary_hides_bound_argument_values(session, monkeypatch):
    session.add(Run(id="run-summary-safe", kind="skill_run",
                    owner_user_id="owner"))
    session.commit()
    fn = _tool_node(monkeypatch, session, {
        "filters": {"phone": SECRET_PHONE, "customer_id": OTHER_CUSTOMER},
        "resource": "orders",
    })
    state = {"inputs": {}, "steps": {}, "path": []}
    state = fn(state)

    steps = session.execute(
        select(RunStep).where(RunStep.run_id == "run-summary-safe")
        .order_by(RunStep.order_index)).scalars().all()
    # record_step 原地更新：running 行转 succeeded，入参摘要保留插入时的值
    assert [(s.status, s.node_type) for s in steps] == [("succeeded", "tool")]
    step = steps[0]
    # 入参摘要：只含工具名与参数键名，不含绑定后的任何值
    assert "tool=query_database" in step.input_summary
    assert "filters" in step.input_summary and "resource" in step.input_summary
    assert SECRET_PHONE not in step.input_summary
    assert OTHER_CUSTOMER not in step.input_summary
    # 出参摘要维持既有口径：状态 + 行数
    assert step.output_summary == "status=ok rows=2"
    # 工具结果本身仍进入运行状态（执行不受影响）
    assert state["steps"]["lookup"]["data"] == [{"id": 1}, {"id": 2}]


def test_tool_input_summary_survives_empty_arguments(session, monkeypatch):
    session.add(Run(id="run-summary-safe", kind="skill_run",
                    owner_user_id="owner"))
    session.commit()
    fn = _tool_node(monkeypatch, session, {})
    state = {"inputs": {}, "steps": {}, "path": []}
    fn(state)
    running = session.execute(
        select(RunStep).where(RunStep.run_id == "run-summary-safe")
        .order_by(RunStep.order_index)).scalars().first()
    assert running.input_summary == "tool=query_database args="
