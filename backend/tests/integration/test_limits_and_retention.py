"""P10-08 上限记录与清理策略测试（真实 MySQL）。

两类断言：

1. **配置真的生效**，不只是有个常量。上限集中声明在
   `infrastructure/limits`，执行侧必须读同一来源——因此逐个比对
   「模块里实际用来拒绝的量」与「limits_snapshot 公布的值」，并验证环境
   变量覆盖能被读到（QUERY_MAX_LIMIT / QUERY_TIMEOUT_SECONDS 此前定义了
   却无人读取，本文件锁死这条回归）。
2. **清理不删仍被运行引用的修订**。构造「旧修订被运行引用、更新修订未被
   引用」的技能，把保留数压到 1，清理后：被引用的旧修订仍在、未引用的
   新修订被删；进行中运行的事件不因超窗被删。
"""

from __future__ import annotations

import datetime as dt
import json
import os
import uuid

import pytest
from sqlalchemy import delete, select

from app.infrastructure.db import get_session_factory
from app.infrastructure.limits import limits_snapshot, load_limits
from app.modules import retention
from app.modules.identity import models as identity_models
from app.modules.identity import service as identity_service
from app.modules.runtime_models import Run, RunEvent
from app.modules.skills import models as skill_models
from app.modules.skills import storage as skill_storage

PASSWORD = "t-P1008-pw-abcdef-123456"


def _wf(wid: str) -> dict:
    return {
        "schema_version": "1.0",
        "id": wid,
        "inputs_schema": {
            "type": "object",
            "properties": {"order_id": {"type": "integer", "minimum": 1}},
            "required": ["order_id"],
        },
        "dependencies": [{"tool": "query_database", "contract_version": "1"}],
        "entry": "lookup",
        "nodes": [
            {"id": "lookup", "type": "tool", "tool": "query_database",
             "arguments": {"datasource": "demo-business", "resource": "orders",
                           "filters": [{"field": "id", "op": "eq",
                                        "value": {"ref": "inputs#/order_id"}}],
                           "limit": 1},
             "next": "done"},
            {"id": "done", "type": "output",
             "value": {"order": {"ref": "steps.lookup#/data/0"}}},
        ],
    }


def _files(wid: str, marker: str) -> dict[str, str]:
    return {
        "SKILL.md": f"# 上限测试技能\n按订单号查询订单（{marker}）。",
        "workflow.json": json.dumps(_wf(wid), ensure_ascii=False),
    }


# ---------------------------------------------------------------- 配置生效


def test_limits_snapshot_covers_six_categories():
    """六类上限都在快照里，且每项都带来源与单位。"""
    data = limits_snapshot().as_dict()
    assert set(data["categories"]) == {
        "package", "query", "agent", "timeout", "event", "retention"}
    keys = {entry["key"] for entry in data["entries"]}
    for prefix in ("package.", "query.", "agent.", "timeout.", "event.", "retention."):
        assert any(k.startswith(prefix) for k in keys), prefix
    for entry in data["entries"]:
        assert entry["unit"]
        assert entry["source"] in {"default", "env", "default(invalid)"}
        assert entry["description"]


def test_executing_modules_read_the_same_source():
    """执行侧的常量必须与快照同源——否则「记录的上限」只是文档。"""
    from app.modules.agent import loop, skill_tools
    from app.modules.conversations import events
    from app.modules.skills import storage

    limits = load_limits()[0]
    assert storage.MAX_TOTAL_BYTES == limits.package.max_total_bytes
    assert storage.MAX_TOTAL_FILES == limits.package.max_total_files
    assert storage.MAX_REFERENCE_FILES == limits.package.max_reference_files
    assert storage.FILE_MAX_BYTES["workflow.json"] == limits.package.workflow_json_max_bytes
    assert storage.REFERENCE_MAX_BYTES == limits.package.reference_max_bytes

    assert loop.AgentLimits().max_model_rounds == limits.agent.max_model_rounds
    assert loop.AgentLimits().max_tool_calls == limits.agent.max_tool_calls
    assert loop.AgentLimits().total_budget_seconds == limits.agent.total_budget_seconds
    assert skill_tools.MAX_VALIDATIONS_PER_RUN == limits.agent.max_validations_per_run
    assert skill_tools.MAX_SUBMISSIONS_PER_RUN == limits.agent.max_submissions_per_run

    assert events.BATCH_LIMIT == limits.event.batch_limit
    assert events.HEARTBEAT_SECONDS == limits.event.heartbeat_seconds
    assert events.POLL_INTERVAL_SECONDS == limits.event.poll_interval_seconds


def test_query_limits_are_actually_enforced(monkeypatch):
    """QUERY_MAX_LIMIT 此前定义了却无人读取：现在必须真的收窄生效 limit。"""
    from app.modules.tools import query_database as qd

    monkeypatch.setenv("QUERY_MAX_LIMIT", "5")
    inp = qd.QueryDatabaseInput(datasource="demo-business", resource="orders",
                                limit=5000)
    _, _, params, limit, _ = qd.translate_query(inp)
    assert limit == 5
    assert params["limit"] == 6  # 探测位

    # 未设置时回到资源目录的上限（orders max_limit=200）
    monkeypatch.delenv("QUERY_MAX_LIMIT")
    _, _, params, limit, _ = qd.translate_query(
        qd.QueryDatabaseInput(datasource="demo-business", resource="orders",
                              limit=5000))
    assert limit == 200 and params["limit"] == 201


def test_env_override_is_reported_in_snapshot(monkeypatch):
    """覆盖值必须在 overridden 里点名，便于确认配置被读到。"""
    monkeypatch.setenv("AGENT_MAX_TOOL_CALLS", "7")
    monkeypatch.setenv("EVENT_RETENTION_DAYS", "3")
    data = limits_snapshot().as_dict()
    assert "agent.max_tool_calls" in data["overridden"]
    assert "event.retention_days" in data["overridden"]
    assert data["categories"]["agent"]["max_tool_calls"] == 7
    assert data["categories"]["event"]["retention_days"] == 3


def test_invalid_env_falls_back_and_is_marked(monkeypatch):
    """非法值不静默生效，回退默认并在来源上标记。"""
    monkeypatch.setenv("QUERY_MAX_LIMIT", "not-a-number")
    data = limits_snapshot().as_dict()
    entry = next(e for e in data["entries"] if e["key"] == "query.max_limit")
    assert entry["source"] == "default(invalid)"
    assert entry["value"] == 200
    monkeypatch.setenv("QUERY_MAX_LIMIT", "-1")
    assert limits_snapshot().as_dict()["categories"]["query"]["max_limit"] == 200


def test_limits_endpoint_is_public_and_readonly():
    """/api/limits 只读、无鉴权（与 health 同类元信息），且不含任何密钥字段。"""
    from fastapi.testclient import TestClient
    from app.main import create_app

    client = TestClient(create_app(process="api"))
    resp = client.get("/api/limits")
    assert resp.status_code == 200
    body = resp.json()
    assert len(body["entries"]) == 28
    text = json.dumps(body, ensure_ascii=False).lower()
    for banned in ("apikey", "api_key", "password", "secret", "token"):
        assert banned not in text


# ---------------------------------------------------------------- 清理保护引用


@pytest.fixture()
def owner():
    session = get_session_factory()()
    user, _ = identity_service.create_user(
        session, actor_role="admin", username=f"t-p1008-{uuid.uuid4().hex[:8]}",
        password=PASSWORD, display_name="P10-08 所有者")
    session.commit()
    yield user
    session.rollback()
    session.execute(Run.__table__.update().where(
        Run.owner_user_id == user.id).values(waiting_on_run_id=None))
    skill_ids = [row[0] for row in session.execute(
        select(skill_models.Skill.id).where(
            skill_models.Skill.owner_user_id == user.id))]
    if skill_ids:
        run_ids = [row[0] for row in session.execute(
            select(Run.id).where(Run.owner_user_id == user.id))]
        if run_ids:
            session.execute(delete(RunEvent).where(RunEvent.run_id.in_(run_ids)))
            session.execute(delete(Run).where(Run.id.in_(run_ids)))
        revision_ids = [row[0] for row in session.execute(
            select(skill_models.SkillRevision.id).where(
                skill_models.SkillRevision.skill_id.in_(skill_ids)))]
        session.execute(skill_models.Skill.__table__.update().where(
            skill_models.Skill.id.in_(skill_ids)).values(current_revision_id=None))
        session.execute(delete(skill_models.SkillFile).where(
            skill_models.SkillFile.revision_id.in_(revision_ids)))
        session.execute(delete(skill_models.SkillRevision).where(
            skill_models.SkillRevision.id.in_(revision_ids)))
        session.execute(delete(skill_models.Skill).where(
            skill_models.Skill.id.in_(skill_ids)))
    session.execute(delete(identity_models.User).where(
        identity_models.User.id == user.id))
    session.commit()
    session.close()


def _make_run(session, owner, *, revision_id: str, status: str,
              finished: dt.datetime | None) -> Run:
    run = Run(id=str(uuid.uuid4()), kind="workflow_run", status=status,
              mode="trial", owner_user_id=owner.id,
              skill_revision_id=revision_id, finished_at=finished)
    session.add(run)
    session.flush()
    return run


def _add_event(session, run: Run, *, seq: int, occurred: dt.datetime) -> RunEvent:
    event = RunEvent(id=str(uuid.uuid4()), task_id=run.id, run_id=run.id,
                     sequence=seq, event_type="run_finished",
                     payload={"status": run.status}, occurred_at=occurred)
    session.add(event)
    session.flush()
    return event


def test_prune_keeps_revisions_referenced_by_runs(owner):
    """保留数压到 1：被运行引用的旧修订必须留下。

    场景：rev1 被历史运行引用，rev2 是当前指针——两者都受保护，因此实际
    保留 2 个（>keep=1）。这正是策略要求的行为：清理只删「既超出保留数、
    又无人引用」的修订，绝不因为数量到点就删掉历史的锚点。
    """
    session = get_session_factory()()
    try:
        skill, rev1 = skill_storage.create_skill(
            session, owner_user_id=owner.id, name="引用保护技能",
            files=_files("p1008-keep", "v1"))
        rev2 = skill_storage.save_revision(
            session, actor_user_id=owner.id, skill_id=skill.id,
            files=_files("p1008-keep", "v2"))
        # 运行指向旧修订 rev1；当前指针在 rev2
        run = _make_run(session, owner, revision_id=rev1.id,
                        status="succeeded",
                        finished=dt.datetime.utcnow() - dt.timedelta(days=90))
        session.commit()

        report = retention.prune_skill_revisions(session, dry_run=True, keep=1)
        assert report.considered >= 2
        assert report.protected >= 1        # rev1 被运行引用
        assert report.deleted == 0          # 干跑不删

        report = retention.prune_skill_revisions(session, dry_run=False, keep=1)
        # 报告计数是全库口径（独立库可能残留他技能），精确语义由下方
        # remaining 集合锁定：rev1 受保护、rev2 在名额内，一个都不能少。
        assert report.protected >= 1

        remaining = {row[0] for row in session.execute(
            select(skill_models.SkillRevision.id).where(
                skill_models.SkillRevision.skill_id == skill.id))}
        assert remaining == {rev1.id, rev2.id}
        # 运行仍能按修订回读（引用完整性未被破坏）
        assert session.get(Run, run.id).skill_revision_id == rev1.id
    finally:
        session.rollback()
        session.close()


def test_prune_deletes_unreferenced_old_revision(owner):
    """反向确认：无人引用的旧修订确实会被删，策略不是「什么都不删」。"""
    session = get_session_factory()()
    try:
        skill, rev1 = skill_storage.create_skill(
            session, owner_user_id=owner.id, name="无引用旧修订",
            files=_files("p1008-free", "v1"))
        rev2 = skill_storage.save_revision(
            session, actor_user_id=owner.id, skill_id=skill.id,
            files=_files("p1008-free", "v2"))
        # 当前指针在 rev2，没有任何运行指向 rev1
        session.commit()

        report = retention.prune_skill_revisions(session, dry_run=False, keep=1)
        assert report.deleted >= 1  # 全库口径；本技能的精确删除由 remaining 锁定
        remaining = {row[0] for row in session.execute(
            select(skill_models.SkillRevision.id).where(
                skill_models.SkillRevision.skill_id == skill.id))}
        assert remaining == {rev2.id}
        assert rev1.id not in remaining
    finally:
        session.rollback()
        session.close()


def test_prune_never_deletes_current_revision(owner):
    """当前指针指向的修订即使超出保留数也受保护。"""
    session = get_session_factory()()
    try:
        skill, rev1 = skill_storage.create_skill(
            session, owner_user_id=owner.id, name="当前指针保护",
            files=_files("p1008-cur", "v1"))
        rev2 = skill_storage.save_revision(
            session, actor_user_id=owner.id, skill_id=skill.id,
            files=_files("p1008-cur", "v2"))
        # 当前指针停在 rev1（少见但合法：保存后回退指针的场景）
        skill.current_revision_id = rev1.id
        session.commit()

        report = retention.prune_skill_revisions(session, dry_run=False, keep=1)
        remaining = {row[0] for row in session.execute(
            select(skill_models.SkillRevision.id).where(
                skill_models.SkillRevision.skill_id == skill.id))}
        assert rev1.id in remaining
        assert report.protected >= 1
    finally:
        session.rollback()
        session.close()


def test_prune_events_skips_running_runs(owner):
    """事件超窗：终态运行的事件可删，进行中运行的事件必须留（流还要补发）。"""
    session = get_session_factory()()
    try:
        skill, rev = skill_storage.create_skill(
            session, owner_user_id=owner.id, name="事件窗口技能",
            files=_files("p1008-ev", "v1"))
        old = dt.datetime.utcnow() - dt.timedelta(days=90)
        finished = _make_run(session, owner, revision_id=rev.id,
                             status="succeeded", finished=old)
        running = _make_run(session, owner, revision_id=rev.id,
                            status="running", finished=None)
        ev_done = _add_event(session, finished, seq=1, occurred=old)
        ev_running = _add_event(session, running, seq=1, occurred=old)
        session.commit()

        report = retention.prune_run_events(session, dry_run=False,
                                            retention_days=30)
        assert report.deleted >= 1  # 全库口径；精确语义由下方 left 集合锁定
        assert report.protected >= 1

        left = {row[0] for row in session.execute(select(RunEvent.id))}
        assert ev_done.id not in left
        assert ev_running.id in left
    finally:
        session.rollback()
        session.close()


def test_retention_dry_run_is_default():
    """组合入口默认干跑——误调用不应删数据。"""
    import inspect

    sig = inspect.signature(retention.run_retention)
    assert sig.parameters["dry_run"].default is True
    sig = inspect.signature(retention.prune_skill_revisions)
    assert sig.parameters["dry_run"].default is True
    sig = inspect.signature(retention.prune_run_events)
    assert sig.parameters["dry_run"].default is True
