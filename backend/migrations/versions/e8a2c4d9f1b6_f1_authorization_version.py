"""f1 users.authorization_version 持久化授权版本

Revision ID: e8a2c4d9f1b6
Revises: c5e8b1f7a3d2
Create Date: 2026-11-07 10:00:00.000000

users.authorization_version（问题 21/F1）：客户范围/账号状态变化在同一
事务内递增。执行上下文（ActorScope）携带该版本，订单白名单进程内缓存
按「用户 + 授权版本 + 当前范围」隔离——改权提交后任何进程重新解析都会
拿到新版本号从而推导新白名单，跨进程正确性不再依赖本进程失效调用
（invalidate_actor_cache 退化为同进程内存优化）。
既有数据从初始版本 1 开始，不要求重置用户会话以外的数据。
"""

from alembic import op
import sqlalchemy as sa

revision = "e8a2c4d9f1b6"
down_revision = "c5e8b1f7a3d2"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("users", sa.Column(
        "authorization_version", sa.Integer(), nullable=False,
        server_default=sa.text("1")))


def downgrade() -> None:
    op.drop_column("users", "authorization_version")
