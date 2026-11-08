"""复核修复批收尾（R5）：两条升级迁移的「已有取消终态事件」冲突回归。

独立复核在真实 MySQL 合成旧数据上复现：目标运行已有取消终态事件
（run_finished + dedup_key='cancelled'）时，f4c6e8a2b1d9 与 e6c9b3d7f2a4
都直接 INSERT 同 dedup_key 的 run_finished，撞 uq_run_event_dedup 唯一
约束（MySQL 1062），升级中断。本文件在独立测试库（真实 MySQL）锁定
修复后的行为：

- 已有取消终态事件的等待运行/孤儿子运行收敛为 cancelled 时，读取并
  复用同键已提交事件，不伪造第二条终态事件，不重复取消已收敛状态；
- 正常父子等待、级联中止、running 子运行交给 Worker 收敛、可排水运行
  保留、历史已完成运行不变等既有语义保持；
- 两条迁移重复执行不产生新冲突或重复副作用（含 cancel_requested_at
  不被重复刷新）。

迁移经 runpy + Operations.context 以真实连接直接执行 upgrade()（与
alembic CLI 同一函数体，不经过版本表；本套件运行时测试库已在 head，
两条迁移均无 DDL，行为与从旧版本升级完全一致）。
"""

from __future__ import annotations

import json
import runpy
import uuid
from pathlib import Path

import pytest
import sqlalchemy as sa
from alembic.migration import MigrationContext
from alembic.operations import Operations

from app.infrastructure import db

_MIGRATIONS = Path(__file__).resolve().parents[2] / "migrations" / "versions"
_F4 = _MIGRATIONS / "f4c6e8a2b1d9_f4_upgrade_abort_stale_waiting_runs.py"
_R1 = _MIGRATIONS / "e6c9b3d7f2a4_r1_upgrade_abort_parent_cascade.py"

_ABORTED_PAYLOAD = json.dumps({
    "code": "upgrade_aborted",
    "message": "系统升级中止：原任务无法继续，请重新发起",
}, ensure_ascii=False)


def _run_migration_file(path: Path) -> None:
    namespace = runpy.run_path(str(path))
    with db._engine.begin() as conn:  # 迁移体自身不提交，由事务边界统一提交
        context = MigrationContext.configure(conn)
        with Operations.context(context):
            namespace["upgrade"]()


def _run_f4_migration() -> None:
    _run_migration_file(_F4)


def _run_r1_migration() -> None:
    _run_migration_file(_R1)


@pytest.fixture()
def wrap_rows():
    """登记本用例创建的运行 id，收尾按范围清理（不整表删除）。"""
    ids: list[str] = []

    def register(run_id: str) -> str:
        ids.append(run_id)
        return run_id

    yield register
    with db._engine.begin() as conn:
        conn.execute(sa.text(
            "UPDATE runs SET waiting_on_run_id = NULL WHERE id IN :ids "
            "OR waiting_on_run_id IN :ids").bindparams(
            sa.bindparam("ids", expanding=True)), {"ids": ids})
        for sql in ("DELETE FROM run_events WHERE task_id IN :ids",
                    "DELETE FROM user_questions WHERE run_id IN :ids",
                    "DELETE FROM jobs WHERE run_id IN :ids",
                    "DELETE FROM runs WHERE id IN :ids"):
            conn.execute(sa.text(sql).bindparams(
                sa.bindparam("ids", expanding=True)), {"ids": ids})


def _seed_run(conn, run_id: str, *, status: str, parent_task_id: str | None = None,
              waiting_on_run_id: str | None = None, error: str | None = None,
              finished: bool = False) -> None:
    conn.execute(sa.text(
        "INSERT INTO runs (id, kind, status, mode, owner_user_id, parent_task_id, "
        f"waiting_on_run_id, error, finished_at) VALUES (:id, 'conversation', "
        f":status, 'formal', :owner, :parent, :waiting, :error, "
        f"{'NOW()' if finished else 'NULL'})"), {
        "id": run_id, "status": status, "owner": f"f6wrap-{run_id}",
        "parent": parent_task_id, "waiting": waiting_on_run_id, "error": error})


def _seed_cancelled_parent(conn, parent_id: str, *, aborted: bool = True) -> None:
    """已终态父任务：aborted=True 为升级中止口径（error.code=upgrade_aborted）。"""
    _seed_run(conn, parent_id, status="cancelled",
              error=_ABORTED_PAYLOAD if aborted else None, finished=True)


def _seed_event(conn, task_id: str, sequence: int, event_type: str,
                dedup_key: str | None, payload: dict) -> str:
    event_id = uuid.uuid4().hex
    conn.execute(sa.text(
        "INSERT INTO run_events (id, task_id, run_id, sequence, event_type, "
        "payload, dedup_key) VALUES (:id, :task, :task, :seq, :etype, "
        "CAST(:payload AS JSON), :dedup)"), {
        "id": event_id, "task": task_id, "seq": sequence, "etype": event_type,
        "payload": json.dumps(payload, ensure_ascii=False), "dedup": dedup_key})
    return event_id


def _seed_question(conn, run_id: str, status: str = "open") -> str:
    conn.execute(sa.text(
        "INSERT INTO user_questions (id, run_id, task_id, sequence_no, "
        "owner_user_id, kind, question_text, status) VALUES (:id, :run, :run, "
        "1, :owner, 'text', '收尾回归演练问题', :status)"), {
        "id": f"{run_id}:q1", "run": run_id,
        "owner": f"f6wrap-{run_id}", "status": status})
    return f"{run_id}:q1"


def _link_child(conn, parent_id: str, child_id: str) -> None:
    conn.execute(sa.text(
        "UPDATE runs SET parent_task_id = :parent WHERE id = :child"),
        {"parent": parent_id, "child": child_id})


def _run_row(run_id: str) -> dict:
    with db._engine.connect() as conn:
        row = conn.execute(sa.text(
            "SELECT status, JSON_UNQUOTE(JSON_EXTRACT(error, '$.code')), "
            "cancel_requested_at, finished_at FROM runs WHERE id = :id"),
            {"id": run_id}).fetchone()
    assert row is not None, f"run {run_id} 不存在"
    return {"status": row[0], "error_code": row[1],
            "cancel_requested_at": row[2], "finished_at": row[3]}


def _finished_events(run_id: str) -> list[dict]:
    with db._engine.connect() as conn:
        rows = conn.execute(sa.text(
            "SELECT id, dedup_key, JSON_UNQUOTE(JSON_EXTRACT(payload, '$.reason')) "
            "FROM run_events WHERE task_id = :id AND event_type = 'run_finished' "
            "ORDER BY sequence"), {"id": run_id}).fetchall()
    return [{"id": r[0], "dedup_key": r[1], "reason": r[2]} for r in rows]


def _question_status(run_id: str) -> list[str]:
    with db._engine.connect() as conn:
        rows = conn.execute(sa.text(
            "SELECT status FROM user_questions WHERE run_id = :id"),
            {"id": run_id}).fetchall()
    return [r[0] for r in rows]


# ---------------------------------------------------------------- f4 原迁移


def test_stale_run_with_existing_cancelled_event_reuses_committed_event(wrap_rows):
    """无法排水的等待运行已有取消终态事件：收敛运行行并复用该事件，不重插。"""
    stale = wrap_rows(f"f6wrap-{uuid.uuid4().hex[:12]}")
    with db._engine.begin() as conn:
        _seed_run(conn, stale, status="waiting_user")
        reused_id = _seed_event(conn, stale, 1, "run_finished", "cancelled",
                                {"status": "cancelled", "reason": "user_stop"})
        _seed_question(conn, stale, status="answered")  # 已答问题不受影响

    _run_f4_migration()

    row = _run_row(stale)
    assert row["status"] == "cancelled", "等待运行必须收敛为取消终态"
    assert row["error_code"] == "upgrade_aborted"
    events = _finished_events(stale)
    assert len(events) == 1, f"终态事件必须恰一条，实际 {len(events)}"
    assert events[0]["id"] == reused_id, "必须复用已提交同键事件，不得另插新行"
    assert _question_status(stale) == ["answered"], "已答问题不重复失效"


def test_drainable_run_with_cancelled_event_untouched(wrap_rows):
    """可排水（有开放问题）的运行即使带取消终态事件也保持等待，不被重复取消。"""
    drainable = wrap_rows(f"f6wrap-{uuid.uuid4().hex[:12]}")
    with db._engine.begin() as conn:
        _seed_run(conn, drainable, status="waiting_user")
        _seed_event(conn, drainable, 1, "run_finished", "cancelled",
                    {"status": "cancelled", "reason": "user_stop"})
        _seed_question(conn, drainable, status="open")

    _run_f4_migration()

    row = _run_row(drainable)
    assert row["status"] == "waiting_user", "可排水运行保留等待，交由正常路径排水"
    assert _question_status(drainable) == ["open"]
    assert len(_finished_events(drainable)) == 1


def test_parent_waiting_running_child_untouched(wrap_rows):
    """正常父子等待：父任务不被旧迁移取消，running 子运行交给 Worker 收敛。"""
    child = wrap_rows(f"f6wrap-{uuid.uuid4().hex[:12]}")
    parent = wrap_rows(f"f6wrap-{uuid.uuid4().hex[:12]}")
    with db._engine.begin() as conn:
        _seed_run(conn, child, status="running")
        _seed_run(conn, parent, status="waiting_user", waiting_on_run_id=child)

    _run_f4_migration()

    assert _run_row(parent)["status"] == "waiting_user", "等待子运行的父任务不得误取消"
    assert _run_row(child)["status"] == "running"
    assert _finished_events(parent) == []
    assert _finished_events(child) == []


def test_cascade_aborts_parent_when_stale_child_aborted(wrap_rows):
    """级联中止：等待运行被中止后，停泊等待它的父任务一并收敛，事件与失效各一次。"""
    child = wrap_rows(f"f6wrap-{uuid.uuid4().hex[:12]}")
    parent = wrap_rows(f"f6wrap-{uuid.uuid4().hex[:12]}")
    with db._engine.begin() as conn:
        _seed_run(conn, child, status="waiting_user")  # 无问题无任务：无法排水
        _seed_run(conn, parent, status="waiting_user", waiting_on_run_id=child)
        _link_child(conn, parent, child)  # 级联对账按 child.parent_task_id 定位
        _seed_question(conn, parent, status="open")

    _run_f4_migration()

    child_row = _run_row(child)
    parent_row = _run_row(parent)
    assert child_row["status"] == "cancelled" and child_row["error_code"] == "upgrade_aborted"
    assert parent_row["status"] == "cancelled" and parent_row["error_code"] == "upgrade_aborted"
    assert len(_finished_events(child)) == 1
    assert len(_finished_events(parent)) == 1
    assert _question_status(parent) == ["cancelled"], "父运行开放问题失效一次"
    assert _question_status(child) == []


def test_completed_history_run_untouched(wrap_rows):
    """历史已完成运行保持原终态，事件不增不改。"""
    done = wrap_rows(f"f6wrap-{uuid.uuid4().hex[:12]}")
    with db._engine.begin() as conn:
        _seed_run(conn, done, status="succeeded", finished=True)
        done_event = _seed_event(conn, done, 1, "run_finished", "succeeded",
                                 {"status": "succeeded"})

    _run_f4_migration()
    _run_r1_migration()

    row = _run_row(done)
    assert row["status"] == "succeeded"
    events = _finished_events(done)
    assert len(events) == 1 and events[0]["id"] == done_event


# ------------------------------------------------------------- r1 补偿迁移


def test_compensation_running_child_only_requests_cancel(wrap_rows):
    """running 孤儿子运行：只落取消请求，终态与事件交给 Worker 收敛。"""
    child = wrap_rows(f"f6wrap-{uuid.uuid4().hex[:12]}")
    parent = wrap_rows(f"f6wrap-{uuid.uuid4().hex[:12]}")
    with db._engine.begin() as conn:
        _seed_run(conn, child, status="running")
        _seed_cancelled_parent(conn, parent)
        _link_child(conn, parent, child)

    _run_r1_migration()

    row = _run_row(child)
    assert row["cancel_requested_at"] is not None, "running 子运行必须请求取消"
    assert row["status"] == "running", "终态由 Worker 节点边界收敛，不在迁移里伪造"
    assert _finished_events(child) == [], "running 子运行不补发终态事件"
    assert _run_row(parent)["status"] == "cancelled", "已收敛的父任务不回滚不重处理"


def test_compensation_queued_and_waiting_children_cancelled_once(wrap_rows):
    """queued 与 waiting_user 孤儿子运行：直接取消、问题失效、终态事件恰一次。"""
    queued_child = wrap_rows(f"f6wrap-{uuid.uuid4().hex[:12]}")
    waiting_child = wrap_rows(f"f6wrap-{uuid.uuid4().hex[:12]}")
    parent = wrap_rows(f"f6wrap-{uuid.uuid4().hex[:12]}")
    with db._engine.begin() as conn:
        _seed_run(conn, queued_child, status="queued")
        _seed_run(conn, waiting_child, status="waiting_user")
        _seed_cancelled_parent(conn, parent)
        _link_child(conn, parent, queued_child)
        _link_child(conn, parent, waiting_child)
        _seed_question(conn, waiting_child, status="open")

    _run_r1_migration()

    for run_id in (queued_child, waiting_child):
        row = _run_row(run_id)
        assert row["status"] == "cancelled" and row["error_code"] == "upgrade_aborted"
        events = _finished_events(run_id)
        assert len(events) == 1 and events[0]["reason"] == "upgrade_aborted_parent"
    assert _question_status(waiting_child) == ["cancelled"], "开放问题失效"


def test_compensation_child_with_existing_cancelled_event_reuses_it(wrap_rows):
    """孤儿子运行已有取消终态事件：收敛运行行并复用该事件，不撞唯一约束。"""
    child = wrap_rows(f"f6wrap-{uuid.uuid4().hex[:12]}")
    parent = wrap_rows(f"f6wrap-{uuid.uuid4().hex[:12]}")
    with db._engine.begin() as conn:
        _seed_run(conn, child, status="waiting_user")
        reused_id = _seed_event(conn, child, 1, "run_finished", "cancelled",
                                {"status": "cancelled", "reason": "user_stop"})
        _seed_cancelled_parent(conn, parent)
        _link_child(conn, parent, child)
        _seed_question(conn, child, status="open")

    _run_r1_migration()

    row = _run_row(child)
    assert row["status"] == "cancelled", "孤儿等待子运行收敛为取消"
    assert _question_status(child) == ["cancelled"]
    events = _finished_events(child)
    assert len(events) == 1, f"终态事件必须恰一条，实际 {len(events)}"
    assert events[0]["id"] == reused_id, "必须复用已提交同键事件"


def test_compensation_ignores_parents_cancelled_for_other_reasons(wrap_rows):
    """父任务非 upgrade_aborted 取消（如用户停止）：其子运行不是补偿对象。"""
    child = wrap_rows(f"f6wrap-{uuid.uuid4().hex[:12]}")
    parent = wrap_rows(f"f6wrap-{uuid.uuid4().hex[:12]}")
    with db._engine.begin() as conn:
        _seed_run(conn, child, status="waiting_user")
        _seed_cancelled_parent(conn, parent, aborted=False)
        _link_child(conn, parent, child)

    _run_r1_migration()

    assert _run_row(child)["status"] == "waiting_user", "非升级中止孤儿不由补偿处理"
    assert _finished_events(child) == []


# --------------------------------------------------------------- 重跑安全


def test_migrations_rerun_without_new_conflicts_or_side_effects(wrap_rows):
    """两条迁移重复执行：不产生新冲突、不重复取消、不新增事件或刷新请求。"""
    stale = wrap_rows(f"f6wrap-{uuid.uuid4().hex[:12]}")
    stale_with_event = wrap_rows(f"f6wrap-{uuid.uuid4().hex[:12]}")
    child = wrap_rows(f"f6wrap-{uuid.uuid4().hex[:12]}")
    running_child = wrap_rows(f"f6wrap-{uuid.uuid4().hex[:12]}")
    waiting_parent = wrap_rows(f"f6wrap-{uuid.uuid4().hex[:12]}")
    orphan_parent = wrap_rows(f"f6wrap-{uuid.uuid4().hex[:12]}")
    done = wrap_rows(f"f6wrap-{uuid.uuid4().hex[:12]}")
    with db._engine.begin() as conn:
        _seed_run(conn, stale, status="waiting_user")
        _seed_run(conn, stale_with_event, status="waiting_user")
        _seed_event(conn, stale_with_event, 1, "run_finished", "cancelled",
                    {"status": "cancelled", "reason": "user_stop"})
        _seed_run(conn, child, status="waiting_user")
        _seed_run(conn, waiting_parent, status="waiting_user",
                  waiting_on_run_id=child)
        _link_child(conn, waiting_parent, child)
        _seed_run(conn, running_child, status="running")
        _seed_run(conn, done, status="succeeded", finished=True)
        _seed_event(conn, done, 1, "run_finished", "succeeded", {"status": "succeeded"})
        _seed_cancelled_parent(conn, orphan_parent)
        _link_child(conn, orphan_parent, running_child)

    def snapshot() -> dict:
        rows = {}
        for run_id in (stale, stale_with_event, child, running_child,
                       waiting_parent, orphan_parent, done):
            rows[run_id] = _run_row(run_id)
            rows[run_id]["events"] = _finished_events(run_id)
        return rows

    _run_f4_migration()
    _run_r1_migration()
    first = snapshot()

    # 第一轮语义断言
    assert first[stale]["status"] == "cancelled"
    assert first[stale_with_event]["status"] == "cancelled"
    assert len(first[stale_with_event]["events"]) == 1, "已有事件场景不新增事件"
    assert first[child]["status"] == "cancelled", "级联中止子运行"
    assert first[waiting_parent]["status"] == "cancelled", "级联中止等待父任务"
    assert first[orphan_parent]["status"] == "cancelled"
    assert first[running_child]["status"] == "running"
    assert first[running_child]["cancel_requested_at"] is not None
    assert first[done]["status"] == "succeeded"

    _run_f4_migration()
    _run_r1_migration()
    second = snapshot()

    assert second == first, (
        "迁移重跑必须幂等：无新冲突、无重复取消、无新增终态事件或取消请求刷新")
