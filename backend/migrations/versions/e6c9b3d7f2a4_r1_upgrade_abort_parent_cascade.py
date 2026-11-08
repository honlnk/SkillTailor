"""r1 升级中止补偿：收敛误取消父任务遗留的孤儿子运行

Revision ID: e6c9b3d7f2a4
Revises: d4a8c2f6e1b9
Create Date: 2026-11-08 10:30:00.000000

背景（复核修复批问题 2）：初版 f4c6e8a2b1d9 迁移未排除停泊等待子运行的
父任务，会把「父任务 waiting_user 且自身无开放问题、无恢复任务」误判为
无法排水而取消——此时子运行可能仍在排队/执行/等待。已应用初版迁移的
环境不会因迁移文件被编辑而重跑，故以本补偿迁移处理遗留不一致。

补偿口径（不恢复、不伪造、不重放）：
- 只处理「父任务被标记 upgrade_aborted 取消，且子运行仍非终态」的孤儿；
- 仍在 running 的子运行：只落 cancel_requested_at，由 Worker 节点边界按
  既有取消语义收敛（强杀或改终态都交给运行时，不在迁移里伪造结果）；
- queued/waiting_user 的子运行：直接取消，开放问题失效，补发
  run_finished(cancelled) 终态事件一次（F3 去重键口径）；
- 已终态的子运行与历史已完成运行一律不动；
- 不恢复已被误取消的父任务（升级中止是终态收敛，用户重新发起）。

未应用过初版 f4c6e8a2b1d9 的新环境执行本迁移时无候选，等价于空操作。
"""

import json

from alembic import op
import sqlalchemy as sa

revision = "e6c9b3d7f2a4"
down_revision = "d4a8c2f6e1b9"
branch_labels = None
depends_on = None

_ERROR_PAYLOAD = json.dumps({
    "code": "upgrade_aborted",
    "message": "系统升级中止：原任务无法继续，请重新发起",
}, ensure_ascii=False)

# 孤儿子运行：父任务确因升级中止被取消，子运行自身仍未终态
_ORPHAN_SQL = """
    SELECT c.id, c.status FROM runs c
    JOIN runs p ON p.id = c.parent_task_id
    WHERE p.status = 'cancelled'
      AND JSON_UNQUOTE(JSON_EXTRACT(p.error, '$.code')) = 'upgrade_aborted'
      AND c.status NOT IN ('succeeded', 'cancelled', 'failed')
"""


def upgrade() -> None:
    conn = op.get_bind()
    orphans = conn.execute(sa.text(_ORPHAN_SQL)).fetchall()
    if not orphans:
        print("[r1 升级中止补偿报告] 无待收敛的孤儿子运行")
        return
    print(f"[r1 升级中止补偿报告] 收敛 {len(orphans)} 个孤儿子运行：")
    for run_id, status in orphans:
        seq = conn.execute(sa.text(
            "SELECT COALESCE(MAX(sequence), 0) + 1 FROM run_events "
            "WHERE task_id = :run_id"), {"run_id": run_id}).scalar_one()
        if status == "running":
            # 执行中的子运行：交给节点边界取消语义收敛，不在迁移里伪造结果
            conn.execute(sa.text(
                "UPDATE runs SET cancel_requested_at = NOW() "
                "WHERE id = :run_id AND status = 'running'"),
                {"run_id": run_id})
            print(f"  - run={run_id} 请求取消（running，由 Worker 节点边界收敛）")
            continue
        updated = conn.execute(sa.text(
            "UPDATE runs SET status = 'cancelled', "
            "error = CAST(:error AS JSON), finished_at = NOW() "
            "WHERE id = :run_id AND status = :status"),
            {"error": _ERROR_PAYLOAD, "run_id": run_id, "status": status})
        if updated.rowcount == 0:
            print(f"  - run={run_id} 保持原状（迁移窗口内已终态）")
            continue
        conn.execute(sa.text(
            "UPDATE user_questions SET status = 'cancelled' "
            "WHERE run_id = :run_id AND status = 'open'"), {"run_id": run_id})
        conn.execute(sa.text(
            "INSERT INTO run_events (id, task_id, run_id, sequence, "
            "event_type, payload, dedup_key) VALUES (UUID(), :run_id, :run_id, "
            ":seq, 'run_finished', "
            "CAST(:payload AS JSON), 'cancelled')"),
            {"run_id": run_id, "seq": seq,
             "payload": json.dumps({"status": "cancelled",
                                    "reason": "upgrade_aborted_parent"})})
        print(f"  - run={run_id} → cancelled (upgrade_aborted_parent)")


def downgrade() -> None:
    # 补偿是终态收敛，不可逆：不恢复悬挂运行。
    pass
