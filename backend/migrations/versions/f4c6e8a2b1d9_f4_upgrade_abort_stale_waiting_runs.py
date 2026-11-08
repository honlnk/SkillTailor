"""f4 升级中止：无法安全排水的旧等待运行明确取消并标记

Revision ID: f4c6e8a2b1d9
Revises: b8e3adc4b04e
Create Date: 2026-11-07 12:00:00.000000

R1 修正（复核修复批问题 2）：初版 _STALE_SQL 未排除 waiting_on_run_id 非空的
父任务——父任务等待子技能运行时，开放问题在子运行上，父自身没有开放问题
和恢复任务，会被误判为无法排水而取消，子运行却仍可继续，父子状态分裂。
修正后：
- 候选必须 waiting_on_run_id IS NULL（停泊等待子运行的父任务保留，由子运行
  终态唤醒正常排水）；
- 被中止的运行若是子运行（父任务停泊等待它），经父子链把等待中的父任务
  一并收敛（_CASCADE_SQL 按 parent_task_id + waiting_on_run_id 双向对账），
  开放问题失效、父唤醒与终态事件各一次；历史已完成运行不动。

已应用初版迁移的环境不会因本文件被编辑而重跑：误取消父任务遗留的仍在
执行的孤儿子运行由补偿迁移 e6c9b3d7f2a4 收敛（不恢复已取消父任务、不伪造
成功、不重放写工具）。

R5 修正（复核修复批收尾）：目标运行已有取消终态事件（run_finished +
dedup_key='cancelled'）但仍处等待态时，初版直接 INSERT 同 dedup_key 的
run_finished 撞 uq_run_event_dedup 唯一约束（MySQL 1062），升级中断。
修正为与运行时 emit_event 同口径：先读同键已提交事件，存在即复用、
只把运行行收敛到该事件已声明的终态，不伪造第二条终态事件；UPDATE 的
waiting_user 守卫保证已收敛状态不被重复取消。真实 MySQL 回归见
tests/integration/test_upgrade_terminal_event_reuse.py。

升级中止策略（计划第 4 节第 7 条）：升级时尚未结束的旧运行先停止新任务并
等待正常排水；正常完成的运行保留原终态；无法安全排水的等待或重试运行
明确标记为升级中止并取消，由用户重新发起。

F4 后仍可正常排水的旧等待运行保留兼容路径，不动：
- 无标识问题按文本对账恢复（F2/问题 11 兼容口径）；
- 旧确认问题（缺动作快照）可拒绝或停止（F4 只读守卫，禁止执行确认）。

无法排水的口径：waiting_user 且没有任何开放问题行（用户无从作答）且没有
待执行的恢复任务（服务不会再推进）——该状态只能静默悬挂。本迁移把这类
运行取消并标记 error.code=upgrade_aborted，补发 run_finished(cancelled)
事件（F3 去重键口径），不伪造成功、不静默等待、不自动重放其写工具。
"""

import json

from alembic import op
import sqlalchemy as sa

revision = "f4c6e8a2b1d9"
down_revision = "b8e3adc4b04e"
branch_labels = None
depends_on = None

_ERROR_PAYLOAD = json.dumps({
    "code": "upgrade_aborted",
    "message": "系统升级中止：原任务无法继续，请重新发起",
}, ensure_ascii=False)

_STALE_SQL = """
    SELECT r.id FROM runs r
    WHERE r.status = 'waiting_user'
      AND r.waiting_on_run_id IS NULL
      AND NOT EXISTS (
          SELECT 1 FROM user_questions q
          WHERE q.run_id = r.id AND q.status = 'open')
      AND NOT EXISTS (
          SELECT 1 FROM jobs j
          WHERE j.run_id = r.id AND j.kind = 'conversation_resume'
            AND j.status IN ('queued', 'claimed', 'running'))
"""

# 父子一致收敛（R1）：被中止运行若是子运行，停泊等待它的父任务一并进入
# 中止集——父的开放问题在子运行上，子运行被中止后父同样无法排水。
_CASCADE_SQL = """
    SELECT DISTINCT p.id FROM runs p
    JOIN runs c ON c.parent_task_id = p.id
    WHERE p.status = 'waiting_user'
      AND p.waiting_on_run_id = c.id
      AND c.id IN :child_ids
"""


def _cancelled_event_exists(conn, run_id: str) -> bool:
    """同键取消终态事件是否已提交（F3 唯一约束口径：读取并复用，不重插）。

    收尾修正（R5）：目标运行已有取消终态事件（run_finished +
    dedup_key='cancelled'）但仍处 waiting_user 时，直接 INSERT 同 dedup_key
    的 run_finished 会撞 uq_run_event_dedup 唯一约束（MySQL 1062），升级
    中断。与运行时 emit_event 的唯一冲突处理同口径：同键事件已提交则
    读取并复用，不伪造第二条终态事件；行状态仍 waiting_user 属未完成的
    收敛半态，这里只把行收敛到事件已声明的终态（UPDATE 的 waiting_user
    守卫保证已终态运行不会被重复触碰）。
    """
    row = conn.execute(sa.text(
        "SELECT id FROM run_events WHERE task_id = :run_id "
        "AND event_type = 'run_finished' AND dedup_key = 'cancelled' LIMIT 1"),
        {"run_id": run_id}).fetchone()
    return row is not None


def _abort_one(conn, run_id: str) -> bool:
    """取消单个等待运行并补发终态事件；并发排水/已终态时让位返回 False。"""
    seq = conn.execute(sa.text(
        "SELECT COALESCE(MAX(sequence), 0) + 1 FROM run_events "
        "WHERE task_id = :run_id"), {"run_id": run_id}).scalar_one()
    updated = conn.execute(sa.text(
        "UPDATE runs SET status = 'cancelled', "
        "error = CAST(:error AS JSON), finished_at = NOW() "
        "WHERE id = :run_id AND status = 'waiting_user'"),
        {"error": _ERROR_PAYLOAD, "run_id": run_id})
    if updated.rowcount == 0:
        return False  # 升级窗口内并发排水或已终态：以行锁收敛为准
    if not _cancelled_event_exists(conn, run_id):  # 同键已提交事件：复用不重插
        conn.execute(sa.text(
            "INSERT INTO run_events (id, task_id, run_id, sequence, "
            "event_type, payload, dedup_key) VALUES (UUID(), :run_id, :run_id, "
            ":seq, 'run_finished', "
            "CAST(:payload AS JSON), 'cancelled')"),
            {"run_id": run_id, "seq": seq,
             "payload": json.dumps({"status": "cancelled",
                                    "reason": "upgrade_aborted"})})
    conn.execute(sa.text(
        "UPDATE user_questions SET status = 'cancelled' "
        "WHERE run_id = :run_id AND status = 'open'"), {"run_id": run_id})
    return True


def _cascade_query(child_ids: list[str]):
    """按子运行 id 集合查停泊等待中的父任务（IN 需要 expanding 绑定）。"""
    return sa.text(_CASCADE_SQL).bindparams(
        sa.bindparam("child_ids", expanding=True))


def upgrade() -> None:
    conn = op.get_bind()
    stale = [row[0] for row in conn.execute(sa.text(_STALE_SQL)).fetchall()]
    if not stale:
        print("[f4 升级中止报告] 无无法排水的旧等待运行")
        return
    print(f"[f4 升级中止报告] 取消并标记 {len(stale)} 个无法排水的等待运行：")
    aborted: set[str] = set()
    frontier = list(stale)
    while frontier:  # 级联收敛：子运行被中止后，停泊等待它的父任务同样无法排水
        newly = [run_id for run_id in frontier if _abort_one(conn, run_id)]
        for run_id in newly:
            print(f"  - run={run_id} → cancelled (upgrade_aborted)")
        for run_id in frontier:
            if run_id not in newly:
                print(f"  - run={run_id} 保持原状（升级窗口内已排水或已终态）")
        aborted.update(newly)
        if not newly:
            break
        parents = [row[0] for row in conn.execute(
            _cascade_query(newly), {"child_ids": list(newly)}).fetchall()]
        frontier = [p for p in parents if p not in aborted]
    if not aborted:
        print("[f4 升级中止报告] 无运行被实际中止")


def downgrade() -> None:
    # 升级中止是终态收敛，不可逆：不恢复悬挂运行（重放历史无意义）。
    pass
