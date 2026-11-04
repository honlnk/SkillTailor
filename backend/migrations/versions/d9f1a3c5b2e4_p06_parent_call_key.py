"""p06 parent call key

Revision ID: d9f1a3c5b2e4
Revises: c8e6f2a4b1d9
Create Date: 2026-11-03 18:05:00.000000

runs 增加工具调用幂等键（P06-10）：parent_call_key 与 parent_task_id 组成
唯一约束——同一父任务内同一工具调用只对应一个子运行（重放查回原子运行）。
"""

from alembic import op
import sqlalchemy as sa

revision = 'd9f1a3c5b2e4'
down_revision = 'c8e6f2a4b1d9'
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column('runs',
                  sa.Column('parent_call_key', sa.String(length=128), nullable=True))
    op.create_unique_constraint('uq_runs_parent_call', 'runs',
                                ['parent_task_id', 'parent_call_key'])


def downgrade() -> None:
    op.drop_constraint('uq_runs_parent_call', 'runs', type_='unique')
    op.drop_column('runs', 'parent_call_key')
