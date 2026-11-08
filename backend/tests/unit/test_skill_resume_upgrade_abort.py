"""R2.4/R2.5 离线回归：问题事件结构与旧技能快照恢复收敛。

只使用进程内 SQLite 和脚本化父图；不读取应用配置、不连接业务数据库。
MySQL 专属事务/租约/检查点行为仍由独立测试库集成测试负责。
"""

from __future__ import annotations

import json
from types import SimpleNamespace

import pytest
from sqlalchemy import create_engine, select
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.infrastructure.db import Base
from app.modules import jobs_models  # noqa: F401 - 注册任务表
from app.modules.conversations import agent_runner
from app.modules.conversations import models as conversation_models  # noqa: F401
from app.modules.jobs_models import Job
from app.modules.runtime_models import Run, RunEvent, UserQuestion
from app.modules.skills import runner
from app.modules.worker import run_worker_once


@pytest.fixture()
def session(monkeypatch):
    """进程内独立库；所有业务新会话都定向到它，禁止回退应用配置。

    必须patch全局 `db._session_factory`：records.emit_event、minimal_flow.record_step
    等经 get_session_factory() 取会话——只 patch 各模块自己的入口会漏掉
    它们，事件/过程行会写进应用库（本次施工实测踩中并已定向清理）。
    """
    engine = create_engine(
        "sqlite+pysqlite:///:memory:",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(
        engine,
        tables=[
            Run.__table__, RunEvent.__table__, UserQuestion.__table__, Job.__table__,
            conversation_models.Conversation.__table__,
            conversation_models.ConversationMessage.__table__,
        ],
    )
    factory = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)
    from app.infrastructure import db as app_db

    monkeypatch.setattr(app_db, "_session_factory", factory)
    monkeypatch.setattr(runner, "_new_session", factory)
    monkeypatch.setattr(agent_runner, "_session_factory", factory)
    monkeypatch.setattr(runner, "get_actor_scope", lambda _user_id: object())
    monkeypatch.setattr(agent_runner, "get_actor_scope", lambda _user_id: object())
    db_session = factory()
    try:
        yield db_session
    finally:
        db_session.close()
        engine.dispose()


def _events(session, run_id: str) -> list[RunEvent]:
    return session.execute(
        select(RunEvent).where(RunEvent.task_id == run_id)
        .order_by(RunEvent.sequence)
    ).scalars().all()


def _legacy_snapshot(**overrides) -> dict:
    snapshot = {
        "skill_id": "legacy-skill", "skill_name": "旧技能", "source": "current_revision",
        "revision_id": "legacy-revision", "revision_no": 1, "display_version": "1.0.0",
        "files": {"SKILL.md": "# 旧技能"},
        "workflow": {
            "schema_version": "1.0", "id": "legacy",
            "inputs_schema": {"type": "object"}, "dependencies": [], "entry": "done",
            "nodes": [{"id": "done", "type": "output", "value": {"ok": True}}],
        },
        "protocol_version": "1.0", "workflow_id": "legacy",
        "executor_version": runner.EXECUTOR_VERSION,
        "tool_contracts": {}, "content_hash": "legacy-hash",
    }
    snapshot.update(overrides)
    return snapshot


def _resume_job(run_id: str, question_id: str) -> SimpleNamespace:
    return SimpleNamespace(payload=json.dumps({
        "run_id": run_id, "question_id": question_id, "answer": "继续",
    }))


def test_conversation_question_event_matches_persisted_response_schema(session):
    session.add(Run(id="conversation-r2-4", kind="conversation", owner_user_id="user"))
    session.commit()
    payload = {
        "question_id": "conversation-r2-4:ask:1", "question": "请提供备注",
        "kind": "text", "response_schema": {"type": "string", "minLength": 1},
    }

    agent_runner._persist_pending_questions(
        "conversation-r2-4", owner_user_id="user", pending=[payload])

    question = session.get(UserQuestion, payload["question_id"])
    event = _events(session, "conversation-r2-4")[0]
    assert event.event_type == "user_question"
    assert event.payload == {
        "question_id": question.id, "node_id": agent_runner.ASK_NODE,
        "kind": question.kind, "question": question.question_text,
        "options": question.options, "response_schema": question.response_schema,
        "action": None,
    }


def test_skill_question_event_matches_persisted_response_schema(session):
    session.add(Run(id="skill-r2-4", kind="skill_run", owner_user_id="user"))
    session.commit()
    snapshot = _legacy_snapshot()
    snapshot["workflow"]["nodes"][0] = {
        "id": "ask", "type": "ask_user", "kind": "information",
        "question": "请输入数量",
        "response_schema": {"type": "integer", "minimum": 1}, "next": "done",
    }
    snapshot["workflow"]["nodes"].append(
        {"id": "done", "type": "output", "value": {"ref": "steps.ask#"}})
    ctx = runner.RunContext(
        run_id="skill-r2-4", actor_user="user", definition=snapshot["workflow"],
        contracts={}, snapshot=runner.RunSnapshot(
            skill_id=snapshot["skill_id"], skill_name=snapshot["skill_name"],
            source=snapshot["source"], revision_id=snapshot["revision_id"],
            revision_no=snapshot["revision_no"], display_version=snapshot["display_version"],
            files=snapshot["files"], workflow=snapshot["workflow"],
            protocol_version=snapshot["protocol_version"], workflow_id=snapshot["workflow_id"],
            executor_version=snapshot["executor_version"], tool_contracts={},
            content_hash=snapshot["content_hash"],
        ),
    )
    node = snapshot["workflow"]["nodes"][0]

    # 真正的节点函数先落问题、发事件，再在 interrupt 暂停；无需执行图。
    with pytest.raises(Exception):
        runner._ask_node_fn(ctx, node)({"path": []})

    question = session.execute(
        select(UserQuestion).where(UserQuestion.run_id == "skill-r2-4")
    ).scalar_one()
    event = _events(session, "skill-r2-4")[0]
    assert event.event_type == "user_question"
    assert event.payload == {
        "question_id": question.id, "node_id": "ask", "kind": "information",
        "question": "请输入数量", "options": None,
        "response_schema": {"type": "integer", "minimum": 1}, "action": None,
    }
    assert event.payload["response_schema"] == question.response_schema == {
        "type": "integer", "minimum": 1,
    }


@pytest.mark.parametrize(
    ("code", "snapshot"),
    [
        ("executor_incompatible", _legacy_snapshot(executor_version="skill-executor/0")),
        ("protocol_incompatible", _legacy_snapshot(protocol_version="0.9")),
        ("contract_incompatible", _legacy_snapshot(tool_contracts={"query_database": "0"})),
    ],
)
def test_incompatible_resume_aborts_without_worker_retry(
        session, monkeypatch, code, snapshot):
    session.add_all([
        Run(id=f"run-{code}", kind="skill_run", status="waiting_user",
            owner_user_id="user", skill_snapshot=snapshot),
        UserQuestion(
            id=f"question-{code}", run_id=f"run-{code}", sequence_no=1,
            owner_user_id="user", kind="choice", question_text="旧问题",
            response_schema={"type": "string"}, status="open"),
        Job(id=f"job-{code}", kind="skill_resume", run_id=f"run-{code}",
            payload=json.dumps({"run_id": f"run-{code}", "question_id": f"question-{code}",
                                "answer": "继续"})),
    ])
    session.commit()

    outcome = run_worker_once(None, f"worker-{code}", session=session)

    run = session.get(Run, f"run-{code}")
    question = session.get(UserQuestion, f"question-{code}")
    job = session.get(Job, f"job-{code}")
    assert outcome["status"] == "done"
    assert outcome["outcome"]["resume_outcome"] == "upgrade_aborted"
    assert run.status == "cancelled" and run.error["code"] == "upgrade_aborted"
    assert run.error["reason"] == code and run.finished_at is not None
    assert question.status == "cancelled"
    assert job.status == "succeeded" and job.attempt == 1
    assert [event.payload for event in _events(session, run.id)] == [{
        "status": "cancelled", "reason": "upgrade_aborted",
    }]
    assert run_worker_once(None, f"retry-{code}", session=session) == {"status": "idle"}


def test_transient_resume_failure_still_requeues(session, monkeypatch):
    session.add_all([
        Run(id="run-transient", kind="skill_run", status="waiting_user",
            owner_user_id="user", skill_snapshot=_legacy_snapshot()),
        Job(id="job-transient", kind="skill_resume", run_id="run-transient",
            payload=json.dumps({"run_id": "run-transient", "question_id": "question",
                                "answer": "继续"})),
    ])
    session.commit()

    def temporary_database_failure(_run):
        raise RuntimeError("temporary database unavailable")

    monkeypatch.setattr(runner, "load_context", temporary_database_failure)
    outcome = run_worker_once(None, "worker-transient", session=session)

    assert outcome["status"] == "error" and outcome["disposition"] == "requeued"
    assert session.get(Job, "job-transient").status == "queued"
    assert session.get(Run, "run-transient").status == "waiting_user"


def test_child_upgrade_abort_emits_then_wakes_parent_once(session, monkeypatch):
    session.add_all([
        Run(id="parent", kind="conversation", status="waiting_user", owner_user_id="user",
            waiting_on_run_id="child"),
        Run(id="child", kind="skill_run", status="waiting_user", owner_user_id="user",
            parent_task_id="parent", skill_snapshot=_legacy_snapshot(
                executor_version="skill-executor/0")),
        UserQuestion(id="child-question", run_id="child", sequence_no=1,
                     owner_user_id="user", kind="choice", question_text="旧问题",
                     response_schema={"type": "string"}, status="open"),
        Job(id="child-resume", kind="skill_resume", run_id="child",
            payload=json.dumps({"run_id": "child", "question_id": "child-question",
                                "answer": "继续"})),
    ])
    session.commit()
    parent_calls: list[dict] = []

    def parent_wake(_saver, _session, payload):
        parent_calls.append(payload)
        return "executed"

    monkeypatch.setattr(agent_runner, "_execute_child_wake_job", parent_wake)
    first = run_worker_once(None, "worker-child", session=session)

    child = session.get(Run, "child")
    assert first["status"] == "done" and child.status == "cancelled"
    assert [event.payload for event in _events(session, "child")] == [{
        "status": "cancelled", "reason": "upgrade_aborted",
    }]
    wakes = session.execute(select(Job).where(Job.kind == "conversation_resume")).scalars().all()
    assert len(wakes) == 1
    assert json.loads(wakes[0].payload)["child"] == {
        "child_run_id": "child", "status": "cancelled",
    }

    second = run_worker_once(None, "worker-parent", session=session)
    assert second["status"] == "done"
    assert parent_calls == [{
        "run_id": "parent",
        "child": {"child_run_id": "child", "status": "cancelled"},
    }]
    assert runner.execute_skill_resume_job(
        None, session, _resume_job("child", "child-question")) == "cancelled"
    assert session.execute(select(Job).where(Job.kind == "conversation_resume")).scalars().all() \
        == wakes
    assert run_worker_once(None, "worker-after-replay", session=session) == {"status": "idle"}
