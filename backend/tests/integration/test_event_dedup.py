"""F3/问题 6 失败先行：完成事件并发补写恰一条（应用级去重键）。

- 两个 Worker 同时对账同一终态运行：反选「缺事件」后各自插入——旧实现
  两条 run_finished 各占一个序号（emit_event 序号冲突重试换下一序号）；
  修复口径：完成事件按（运行, 终态类型）赋应用级去重键，数据库唯一约束
  是最终防线，冲突方读取并复用已提交事件（不换序号重插）。
- 无去重键的普通事件仍按序号冲突重试正常落两条（回归，防去重扩大化）。
- 迁移在含重复完成事件的副本数据上回填：历史行数不减少、每组最早一条
  补键、其余重复保留空键与原序号、新重复无法插入（阶段门禁 5）。
"""

from __future__ import annotations

import threading
import uuid

import pytest
from sqlalchemy import delete, select

from tests.integration.test_conversations import env  # noqa: F401 复用夹具

from app.infrastructure.db import get_session_factory
from app.modules.runtime_models import Run, RunEvent
from app.modules.worker import reconcile_run_finished_events


@pytest.fixture()
def terminal_run(env):
    """终态 succeeded 且缺 run_finished 事件的运行（对账目标）。"""
    session = env["session"]
    run_id = uuid.uuid4().hex
    session.add(Run(id=run_id, kind="workflow_run", status="succeeded",
                    owner_user_id=env["user"].id))
    session.commit()
    yield run_id
    session.execute(delete(RunEvent).where(RunEvent.task_id == run_id))
    session.execute(delete(Run).where(Run.id == run_id))
    session.commit()


def _flush_pending_reconciles() -> None:
    """先把库里其它「终态缺事件」的遗留运行对账干净，保证竞态目标唯一。"""
    for _ in range(50):
        if not reconcile_run_finished_events(limit=50):
            return


def _run_finished_rows(session, run_id: str) -> list[RunEvent]:
    session.rollback()
    return list(session.execute(
        select(RunEvent).where(RunEvent.task_id == run_id,
                               RunEvent.event_type == "run_finished")
        .order_by(RunEvent.sequence)).scalars())


def test_concurrent_reconcile_emits_single_run_finished(env, monkeypatch):
    """门禁 1：两个对账者并发补写同一运行 → 恰一条完成事件。"""
    from app.modules.runtime import records

    session = env["session"]
    # 先把库里其它「终态缺事件」的遗留运行对账干净，再造本用例目标——
    # 顺序不能反：flush 会把任何缺事件的终态运行（包括本用例的）补掉。
    _flush_pending_reconciles()
    run_id = uuid.uuid4().hex
    session.add(Run(id=run_id, kind="workflow_run", status="succeeded",
                    owner_user_id=env["user"].id))
    session.commit()
    real_emit = records.emit_event
    barrier = threading.Barrier(2)

    def barrier_emit(*args, **kwargs):
        # 两边都完成「反选缺事件」后才真正写库——精确复现查后写竞态窗口
        barrier.wait(timeout=15)
        return real_emit(*args, **kwargs)

    monkeypatch.setattr(records, "emit_event", barrier_emit)
    errors: list[str] = []

    def reconcile_tx():
        try:
            reconcile_run_finished_events(limit=5)
        except BaseException as exc:  # noqa: BLE001
            errors.append(repr(exc))

    threads = [threading.Thread(target=reconcile_tx) for _ in range(2)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(timeout=30)
    assert not any(t.is_alive() for t in threads), "对账竞态未收敛"
    assert errors == []

    monkeypatch.undo()
    rows = _run_finished_rows(env["session"], run_id)
    # 旧实现：两边各插一条（sequence 1、2）；修复后：唯一约束兜底恰一条
    assert len(rows) == 1, [(r.sequence, r.payload) for r in rows]
    assert rows[0].payload["status"] == "succeeded"
    assert rows[0].dedup_key == "succeeded"

    session.execute(delete(RunEvent).where(RunEvent.task_id == run_id))
    session.execute(delete(Run).where(Run.id == run_id))
    session.commit()


def test_emit_event_dedup_key_reuses_committed_event(env, terminal_run):
    """同键事件重复发布（先来已提交）→ 复用，不追加、不换序号重插。"""
    from app.modules.runtime.records import emit_event

    for _ in range(2):  # 顺序重复
        emit_event(terminal_run, "run_finished", run_id=terminal_run,
                   payload={"status": "succeeded"}, dedup_key="succeeded")

    barrier = threading.Barrier(4)

    def barrier_publish():
        barrier.wait(timeout=15)
        emit_event(terminal_run, "run_finished", run_id=terminal_run,
                   payload={"status": "succeeded"}, dedup_key="succeeded")

    threads = [threading.Thread(target=barrier_publish) for _ in range(4)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(timeout=30)
    assert not any(t.is_alive() for t in threads), "并发发布未收敛"

    rows = _run_finished_rows(env["session"], terminal_run)
    assert len(rows) == 1, [(r.sequence, r.payload) for r in rows]


def test_events_without_dedup_key_still_get_distinct_sequences(env, terminal_run):
    """无键普通事件并发：序号冲突重试各占其位（去重不扩大化）。"""
    from app.modules.runtime.records import emit_event

    barrier = threading.Barrier(2)

    def publish():
        barrier.wait(timeout=15)
        emit_event(terminal_run, "note", run_id=terminal_run,
                   payload={"text": "x"})

    threads = [threading.Thread(target=publish) for _ in range(2)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(timeout=30)

    rows = [e for e in _run_finished_rows(env["session"], terminal_run)]  # 复位快照
    notes = list(env["session"].execute(
        select(RunEvent).where(RunEvent.task_id == terminal_run,
                               RunEvent.event_type == "note")
        .order_by(RunEvent.sequence)).scalars())
    assert len(notes) == 2
    assert sorted(n.sequence for n in notes) == [1, 2]


def test_migration_backfills_earliest_and_blocks_new_duplicates(env):
    """门禁 5：重复完成事件的副本数据上迁移——行数不减、最早补键、新重复被拒。"""
    from alembic import command
    from alembic.config import Config

    session = env["session"]
    run_id = uuid.uuid4().hex
    session.add(Run(id=run_id, kind="workflow_run", status="succeeded",
                    owner_user_id=env["user"].id))
    session.commit()

    cfg = Config("alembic.ini")
    # 回到 F3 之前结构：run_events 无 dedup_key 列、tool_call_results 不存在
    command.downgrade(cfg, "e8a2c4d9f1b6")
    try:
        session.rollback()
        raw = get_session_factory()()
        try:
            # 历史重复：同 (run, succeeded) 两条 run_finished + 一条 error
            for seq, status in ((1, "succeeded"), (2, "succeeded")):
                raw.execute(RunEvent.__table__.insert().values(
                    id=uuid.uuid4().hex, task_id=run_id, run_id=run_id,
                    sequence=seq, event_type="run_finished",
                    payload={"status": status}))
            raw.execute(RunEvent.__table__.insert().values(
                id=uuid.uuid4().hex, task_id=run_id, run_id=run_id,
                sequence=3, event_type="error",
                payload={"code": "worker_job_failed", "detail": "x"}))
            raw.commit()
        finally:
            raw.close()

        command.upgrade(cfg, "head")

        check = get_session_factory()()
        try:
            rows = list(check.execute(
                select(RunEvent).where(RunEvent.task_id == run_id)
                .order_by(RunEvent.sequence)).scalars())
            # 历史行数不减少：重复组保留空键与原始序号
            assert len(rows) == 3
            finished = [r for r in rows if r.event_type == "run_finished"]
            assert [r.dedup_key for r in finished] == ["succeeded", None]
            err = next(r for r in rows if r.event_type == "error")
            assert err.dedup_key == "worker_job_failed"
            # 新重复无法插入（唯一约束最终防线）
            from sqlalchemy.exc import IntegrityError

            with pytest.raises(IntegrityError):
                check.execute(RunEvent.__table__.insert().values(
                    id=uuid.uuid4().hex, task_id=run_id, run_id=run_id,
                    sequence=9, event_type="run_finished",
                    payload={"status": "succeeded"}, dedup_key="succeeded"))
                check.commit()
            check.rollback()
        finally:
            check.close()
    finally:
        # 清理本用例数据（run_events/run 已在 env teardown 覆盖 run 行，事件补删）
        session.rollback()
        session.execute(delete(RunEvent).where(RunEvent.task_id == run_id))
        session.commit()
