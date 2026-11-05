"""p09 admin audit log

Revision ID: f4d8a2c6e9b1
Revises: b7c3e9f2a5d8
Create Date: 2026-11-05 10:30:00.000000

admin_audit_log（P09-07）：管理端写操作审计——Provider 维护/切换、
账号操作、仓库状态变更与推荐指针，成功与业务失败（AppError）同样落行。
只追加不更新；detail 仅必要事实，不落口令、密钥或明文 Key。
actor_user_id 不设外键：审计行独立存续，不随用户生命周期受限。
"""

from alembic import op
import sqlalchemy as sa


revision = 'f4d8a2c6e9b1'
down_revision = 'b7c3e9f2a5d8'
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table('admin_audit_log',
    sa.Column('id', sa.String(length=36), nullable=False),
    sa.Column('created_at', sa.DateTime(), server_default=sa.text('CURRENT_TIMESTAMP'), nullable=False),
    sa.Column('actor_user_id', sa.String(length=36), nullable=True),
    sa.Column('actor_username', sa.String(length=64), nullable=False),
    sa.Column('action', sa.String(length=64), nullable=False),
    sa.Column('target_type', sa.String(length=32), nullable=False),
    sa.Column('target_id', sa.String(length=64), nullable=False),
    sa.Column('target_label', sa.String(length=255), nullable=True),
    sa.Column('ok', sa.Boolean(), nullable=False),
    sa.Column('error_code', sa.String(length=64), nullable=True),
    sa.Column('detail', sa.Text(), nullable=True),
    sa.PrimaryKeyConstraint('id'))
    op.create_index('ix_admin_audit_created', 'admin_audit_log', ['created_at'])
    op.create_index('ix_admin_audit_action', 'admin_audit_log', ['action'])


def downgrade() -> None:
    op.drop_index('ix_admin_audit_action', table_name='admin_audit_log')
    op.drop_index('ix_admin_audit_created', table_name='admin_audit_log')
    op.drop_table('admin_audit_log')
