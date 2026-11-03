"""p06 skill run columns

Revision ID: c8e6f2a4b1d9
Revises: b7d2e4f1a9c3
Create Date: 2026-11-03 17:10:00.000000

runs 增加技能运行列（P06-08/09）：skill_snapshot（运行锁定的文件集/流程
定义/协议与执行器与工具契约版本/内容哈希）、executed_path（已执行节点路径）。
运行自带快照，不依赖技能表存活。
"""

from alembic import op
import sqlalchemy as sa

revision = 'c8e6f2a4b1d9'
down_revision = 'b7d2e4f1a9c3'
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column('runs', sa.Column('skill_snapshot', sa.JSON(), nullable=True))
    op.add_column('runs', sa.Column('executed_path', sa.JSON(), nullable=True))


def downgrade() -> None:
    op.drop_column('runs', 'executed_path')
    op.drop_column('runs', 'skill_snapshot')
