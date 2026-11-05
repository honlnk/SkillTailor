"""p10 run model_pinned

Revision ID: c5e8b1f7a3d2
Revises: f4d8a2c6e9b1
Create Date: 2026-11-05 22:10:00.000000

runs.model_pinned（P10-04/A12）：对话任务首个执行时段固定的模型配置快照
（PinnedModelConfig 的 JSON 形态）。此前 pinned 只存于 make_metered_chat
闭包内存——回答恢复/崩溃接管重建工厂后回落当前指针，等待期间管理员切换
指针会中途更换在途任务的模型与价格，违反「修订/价格变更只影响新任务」。
存量行 NULL：首个执行时段补固定；技能运行不用模型，恒空。
"""

from alembic import op
import sqlalchemy as sa


revision = 'c5e8b1f7a3d2'
down_revision = 'f4d8a2c6e9b1'
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column('runs',
                  sa.Column('model_pinned', sa.JSON(), nullable=True))


def downgrade() -> None:
    op.drop_column('runs', 'model_pinned')
