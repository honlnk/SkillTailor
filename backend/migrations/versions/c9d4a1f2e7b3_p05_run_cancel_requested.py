"""P05-07 运行取消请求标记

Revision ID: c9d4a1f2e7b3
Revises: ee1cbce3eba1
Create Date: 2026-11-02

停止对话任务时，对 running 运行先落取消请求（cancel_requested_at），
Worker 在节点边界检查该列后收敛 cancelled——状态机仍为六态，
"停止中"由「running + cancel_requested_at 非空」推导，不新增对外状态。
"""

from alembic import op
import sqlalchemy as sa

revision = 'c9d4a1f2e7b3'
down_revision = 'ee1cbce3eba1'
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column('runs', sa.Column('cancel_requested_at', sa.DateTime(), nullable=True))


def downgrade() -> None:
    op.drop_column('runs', 'cancel_requested_at')
