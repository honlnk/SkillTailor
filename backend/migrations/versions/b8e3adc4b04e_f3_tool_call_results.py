"""f3 tool_call_results 写工具调用结果记录表

Revision ID: b8e3adc4b04e
Revises: ad83c2cc837b
Create Date: 2026-11-07 12:01:00.000000

写工具调用结果记录（F3/问题 13）：以（父运行, 工具调用标识）唯一，保存
工具名、规范化参数哈希（不存参数原文）、业务结果与完成时间。业务副作用
与记录同一事务提交；同批 interrupt 触发的节点重放按记录复用首次结果，
参数不一致关闭式冲突。只记录成功完成的写调用；只读工具不入表。
"""

from alembic import op
import sqlalchemy as sa

revision = "b8e3adc4b04e"
down_revision = "ad83c2cc837b"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "tool_call_results",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("run_id", sa.String(36), nullable=False),
        sa.Column("call_id", sa.String(64), nullable=False),
        sa.Column("tool_name", sa.String(48), nullable=False),
        sa.Column("arguments_hash", sa.String(64), nullable=False),
        sa.Column("result", sa.JSON(), nullable=True),
        sa.Column("completed_at", sa.DateTime(), nullable=False,
                  server_default=sa.func.now()),
        sa.UniqueConstraint("run_id", "call_id", name="uq_tool_call_result"),
    )
    op.create_index("ix_tool_call_results_run_id", "tool_call_results", ["run_id"])


def downgrade() -> None:
    op.drop_index("ix_tool_call_results_run_id", table_name="tool_call_results")
    op.drop_table("tool_call_results")
