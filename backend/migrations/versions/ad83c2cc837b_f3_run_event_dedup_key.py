"""f3 run_events.dedup_key 完成事件应用级去重键

Revision ID: ad83c2cc837b
Revises: e8a2c4d9f1b6
Create Date: 2026-11-07 12:00:00.000000

run_events 增加可空 dedup_key（F3/问题 6）：仅对需要领域幂等的事件赋值
——完成事件按（运行, 终态类型）唯一（run_finished=终态 status、error=错误
code），唯一约束 (task_id, event_type, dedup_key) 是并发补写的最终防线
（先查后写不是并发保护）；空键不参与唯一约束，普通过程事件不去重。

回填口径：每个既有完成事件组（task_id, event_type, 终态类型）中最早一条
（最小 sequence）补去重键；其余历史重复行保留空键与原始序号，不删除任何
历史事件，重复组在迁移日志中输出报告。
"""

from alembic import op
import sqlalchemy as sa

revision = "ad83c2cc837b"
down_revision = "e8a2c4d9f1b6"
branch_labels = None
depends_on = None

# 每组的键 = 终态类型：run_finished 取 payload.status，error 取 payload.code
_KIND_EXPR = (
    "COALESCE(JSON_UNQUOTE(JSON_EXTRACT(payload, '$.status')), "
    "JSON_UNQUOTE(JSON_EXTRACT(payload, '$.code')))"
)
# UPDATE 中 re 与 g 同名列并存，键表达式必须限定 re. 前缀。
# 键不带类型前缀：唯一约束已含 event_type（与运行时 fail_run_with_error 裸 code 一致）
_KEY_EXPR = (
    "CASE re.event_type WHEN 'run_finished' "
    "THEN JSON_UNQUOTE(JSON_EXTRACT(re.payload, '$.status')) "
    "ELSE COALESCE("
    "JSON_UNQUOTE(JSON_EXTRACT(re.payload, '$.code')), 'unknown') END"
)


def upgrade() -> None:
    op.add_column("run_events", sa.Column("dedup_key", sa.String(96), nullable=True))

    conn = op.get_bind()
    groups = conn.execute(sa.text(f"""
        SELECT task_id, event_type, {_KIND_EXPR} AS kind, COUNT(*) AS n
        FROM run_events
        WHERE event_type IN ('run_finished', 'error')
        GROUP BY task_id, event_type, kind
        HAVING COUNT(*) > 1
        ORDER BY task_id
    """)).fetchall()
    if groups:
        print(f"[f3 回填报告] 既有重复完成事件组 {len(groups)} 个（保留历史行，仅最早一条补键）：")
        for task_id, event_type, kind, n in groups:
            print(f"  - task={task_id} event_type={event_type} kind={kind} 重复行数={n}")

    # 每组最早一条（sequence 在 task 内唯一，按组取 MIN 即无歧义）补键
    conn.execute(sa.text(f"""
        UPDATE run_events re
        JOIN (
            SELECT task_id, event_type, {_KIND_EXPR} AS kind, MIN(sequence) AS min_seq
            FROM run_events
            WHERE event_type IN ('run_finished', 'error')
            GROUP BY task_id, event_type, kind
        ) g ON re.task_id = g.task_id AND re.event_type = g.event_type
           AND re.sequence = g.min_seq
        SET re.dedup_key = {_KEY_EXPR}
        WHERE re.dedup_key IS NULL
    """))

    op.create_unique_constraint(
        "uq_run_event_dedup", "run_events",
        ["task_id", "event_type", "dedup_key"])


def downgrade() -> None:
    op.drop_constraint("uq_run_event_dedup", "run_events", type_="unique")
    op.drop_column("run_events", "dedup_key")
