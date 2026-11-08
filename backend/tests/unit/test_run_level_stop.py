"""R3.6 离线回归：运行记录页独立取消入口——运行级停止语义。

只使用进程内 SQLite。锁定 stop_run 服务契约：待确认/等待运行即时终态、
运行中受理为停止中、终态拒绝、他人运行 404、答案受理窗口拒绝、
取消传播子运行、子运行即时终态入队父唤醒恰一次。
确认、拒绝走答案端点（既有语义），取消走本入口——三者分离。
"""

from __future__ import annotations

import json

import pytest
from sqlalchemy import create_engine, select
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.infrastructure.db import Base
from app.modules import jobs_models  # noqa: F401 - 注册任务表
from app.modules.conversations import models as conversation_models  # noqa: F401
from app.modules.conversations.service import StopRejected, stop_run
from app.modules.jobs_models import Job
from app.modules.runtime_models import Run, RunEvent, UserQuestion


@pytest.fixture()
def session(monkeypatch):
    """进程内独立库；全局会话工厂定向测试库（取消原语经全局工厂取会话）。"""
    engine = create_engine(
        "sqlite+pysqlite:///:memory:",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(engine, tables=[
        Run.__table__, RunEvent.__table__, UserQuestion.__table__, Job.__table__,
        conversation_models.Conversation.__table__,
        conversation_models.ConversationMessage.__table__,
    ])
    factory = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)
    from app.infrastructure import db as app_db

    monkeypatch.setattr(app_db, "_session_factory", factory)
    db_session = factory()
    try:
        yield db_session
    finally:
        db_session.close()
        engine.dispose()


def _waiting_run(run_id: str, *, owner: str = "owner", parent: str | None = None,
                 waiting_on: str | None = None) -> Run:
    return Run(id=run_id, kind="skill_run", status="waiting_user",
               owner_user_id=owner, parent_task_id=parent,
               waiting_on_run_id=waiting_on)


def test_waiting_run_with_open_question_stops_immediately(session):
    session.add(_waiting_run("run-w"))
    session.add(UserQuestion(id="q-w", run_id="run-w", sequence_no=1,
                             owner_user_id="owner", kind="confirmation",
                             question_text="确认保存？", status="open"))
    session.commit()

    result = stop_run(session, run_id="run-w", owner_user_id="owner")

    assert result == {"run_id": "run-w", "status": "cancelled", "child_runs": {}}
    run = session.get(Run, "run-w")
    assert run.status == "cancelled" and run.finished_at is not None
    question = session.get(UserQuestion, "q-w")
    assert question.status == "cancelled"
    events = session.execute(
        select(RunEvent).where(RunEvent.task_id == "run-w")).scalars().all()
    assert [e.payload for e in events] == [{"status": "cancelled"}]


def test_queued_run_cancels_and_voids_job(session):
    session.add(Run(id="run-q", kind="skill_run", status="queued",
                    owner_user_id="owner"))
    session.add(Job(id="job-q", kind="skill_run", run_id="run-q", status="queued",
                    payload=json.dumps({"run_id": "run-q"})))
    session.commit()

    result = stop_run(session, run_id="run-q", owner_user_id="owner")

    assert result["status"] == "cancelled"
    assert session.get(Run, "run-q").status == "cancelled"
    job = session.get(Job, "job-q")
    assert job.status == "cancelled" and job.lease_expires_at is None


def test_running_run_accepts_stop_request(session):
    session.add(Run(id="run-r", kind="skill_run", status="running",
                    owner_user_id="owner"))
    session.commit()

    result = stop_run(session, run_id="run-r", owner_user_id="owner")

    assert result["status"] == "stopping"
    run = session.get(Run, "run-r")
    assert run.status == "running" and run.cancel_requested_at is not None


def test_terminal_run_rejected(session):
    session.add(Run(id="run-d", kind="skill_run", status="succeeded",
                    owner_user_id="owner"))
    session.commit()
    with pytest.raises(StopRejected, match="已结束"):
        stop_run(session, run_id="run-d", owner_user_id="owner")


def test_other_owner_run_is_404(session):
    session.add(_waiting_run("run-x", owner="someone-else"))
    session.commit()
    from app.infrastructure.errors import NotFoundError

    with pytest.raises(NotFoundError):
        stop_run(session, run_id="run-x", owner_user_id="owner")
    with pytest.raises(NotFoundError):
        stop_run(session, run_id="no-such", owner_user_id="owner")


def test_answer_accepted_window_rejected(session):
    """答案刚受理（无开放问题、有已答问题、未等子运行）：先答者获胜。"""
    session.add(_waiting_run("run-a"))
    session.add(UserQuestion(id="q-a", run_id="run-a", sequence_no=1,
                             owner_user_id="owner", kind="text",
                             question_text="备注", status="answered",
                             answer={"value": "好"}))
    session.commit()
    with pytest.raises(StopRejected, match="答案已提交"):
        stop_run(session, run_id="run-a", owner_user_id="owner")


def test_stop_propagates_to_children(session):
    session.add(_waiting_run("run-p"))
    session.add(Run(id="run-c", kind="skill_run", status="queued",
                    owner_user_id="owner", parent_task_id="run-p"))
    session.commit()

    result = stop_run(session, run_id="run-p", owner_user_id="owner")

    assert result["child_runs"] == {"run-c": "cancelled"}
    assert session.get(Run, "run-c").status == "cancelled"


def test_child_cancel_wakes_parent_once(session, monkeypatch):
    """子运行即时终态：父唤醒任务恰一次（幂等键防重复）。"""
    session.add(Run(id="parent", kind="conversation", status="waiting_user",
                    owner_user_id="owner", waiting_on_run_id="child"))
    session.add(_waiting_run("child", parent="parent"))
    session.add(UserQuestion(id="q-c", run_id="child", sequence_no=1,
                             owner_user_id="owner", kind="choice",
                             question_text="继续？", status="open"))
    session.commit()

    result = stop_run(session, run_id="child", owner_user_id="owner")

    assert result["status"] == "cancelled"
    wakes = session.execute(
        select(Job).where(Job.kind == "conversation_resume")).scalars().all()
    assert len(wakes) == 1
    payload = json.loads(wakes[0].payload)
    assert payload["run_id"] == "parent"
    assert payload["child"] == {"child_run_id": "child", "status": "cancelled"}

    # 重复停止幂等：不再入队第二次唤醒
    stop_run(session, run_id="child", owner_user_id="owner")
    assert session.execute(
        select(Job).where(Job.kind == "conversation_resume")).scalars().all() == wakes


def test_running_child_defers_parent_wake_to_convergence(session):
    """running 子运行只落取消请求：父唤醒由节点边界收敛路径负责（不入队）。"""
    session.add(Run(id="parent-r", kind="conversation", status="waiting_user",
                    owner_user_id="owner", waiting_on_run_id="child-r"))
    session.add(Run(id="child-r", kind="skill_run", status="running",
                    owner_user_id="owner", parent_task_id="parent-r"))
    session.commit()

    result = stop_run(session, run_id="child-r", owner_user_id="owner")

    assert result["status"] == "stopping"
    assert session.execute(
        select(Job).where(Job.kind == "conversation_resume")).scalars().all() == []
