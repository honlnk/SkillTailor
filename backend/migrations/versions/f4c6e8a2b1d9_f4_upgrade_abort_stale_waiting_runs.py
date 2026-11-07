"""f4 升级中止：无法安全排水的旧等待运行明确取消并标记

Revision ID: f4c6e8a2b1d9
Revises: b8e3adc4b04e
Create Date: 2026-11-07 12:00:00.000000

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
      AND NOT EXISTS (
          SELECT 1 FROM user_questions q
          WHERE q.run_id = r.id AND q.status = 'open')
      AND NOT EXISTS (
          SELECT 1 FROM jobs j
          WHERE j.run_id = r.id AND j.kind = 'conversation_resume'
            AND j.status IN ('queued', 'claimed', 'running'))
"""


def upgrade() -> None:
    conn = op.get_bind()
    stale = [row[0] for row in conn.execute(sa.text(_STALE_SQL)).fetchall()]
    if not stale:
        print("[f4 升级中止报告] 无无法排水的旧等待运行")
        return
    print(f"[f4 升级中止报告] 取消并标记 {len(stale)} 个无法排水的等待运行：")
    for run_id in stale:
        seq = conn.execute(sa.text(
            "SELECT COALESCE(MAX(sequence), 0) + 1 FROM run_events "
            "WHERE task_id = :run_id"), {"run_id": run_id}).scalar_one()
        updated = conn.execute(sa.text(
            "UPDATE runs SET status = 'cancelled', "
            "error = CAST(:error AS JSON), finished_at = NOW() "
            "WHERE id = :run_id AND status = 'waiting_user'"),
            {"error": _ERROR_PAYLOAD, "run_id": run_id})
        if updated.rowcount == 0:
            continue  # 升级窗口内并发排水或已终态：以行锁收敛为准
        conn.execute(sa.text(
            "INSERT INTO run_events (id, task_id, run_id, sequence, "
            "event_type, payload, dedup_key) VALUES (UUID(), :run_id, :run_id, "
            ":seq, 'run_finished', "
            "CAST(:payload AS JSON), 'cancelled')"),
            {"run_id": run_id, "seq": seq,
             "payload": json.dumps({"status": "cancelled",
                                    "reason": "upgrade_aborted"})})
        print(f"  - run={run_id} → cancelled (upgrade_aborted)")


def downgrade() -> None:
    # 升级中止是终态收敛，不可逆：不恢复悬挂运行（重放历史无意义）。
    pass
