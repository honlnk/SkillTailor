"""p04 model_calls metering table

Revision ID: 7c2f1a90e4d3
Revises: 43d764fdc208
Create Date: 2026-11-02

model_calls：每次实际模型请求一行（id=唯一调用 ID，主键唯一约束即重复保存
去重机制）。usage 归一化列、价格快照列、内核 Amount 分子/分母整数字符串；
归属 CHECK 强制系统调用不带普通用户、普通用户调用必带 user_id。
"""
from alembic import op
import sqlalchemy as sa


revision = '7c2f1a90e4d3'
down_revision = '43d764fdc208'
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table('model_calls',
    sa.Column('id', sa.String(length=36), nullable=False),
    sa.Column('attempt_no', sa.Integer(), nullable=False),
    sa.Column('purpose', sa.String(length=32), nullable=False),
    sa.Column('user_id', sa.String(length=36), nullable=True),
    sa.Column('is_system', sa.Boolean(), nullable=False),
    sa.Column('task_ref', sa.String(length=128), nullable=True),
    sa.Column('step_ref', sa.String(length=128), nullable=True),
    sa.Column('provider_id', sa.String(length=36), nullable=False),
    sa.Column('provider_revision_id', sa.String(length=36), nullable=False),
    sa.Column('provider_revision_no', sa.Integer(), nullable=False),
    sa.Column('price_revision_id', sa.String(length=36), nullable=True),
    sa.Column('model', sa.String(length=128), nullable=False),
    sa.Column('responded_model', sa.String(length=128), nullable=True),
    sa.Column('status', sa.String(length=16), nullable=False),
    sa.Column('error_code', sa.String(length=32), nullable=True),
    sa.Column('started_at', sa.DateTime(), nullable=False),
    sa.Column('finished_at', sa.DateTime(), nullable=True),
    sa.Column('first_chunk_latency_ms', sa.Integer(), nullable=True),
    sa.Column('input_tokens', sa.Integer(), nullable=True),
    sa.Column('output_tokens', sa.Integer(), nullable=True),
    sa.Column('total_tokens', sa.Integer(), nullable=True),
    sa.Column('cache_hit_tokens', sa.Integer(), nullable=True),
    sa.Column('cache_miss_tokens', sa.Integer(), nullable=True),
    sa.Column('usage_complete', sa.Boolean(), nullable=False),
    sa.Column('usage_issues', sa.String(length=255), nullable=True),
    sa.Column('usage_raw', sa.JSON(), nullable=True),
    sa.Column('price_currency', sa.String(length=3), nullable=True),
    sa.Column('price_unit_tokens', sa.Integer(), nullable=True),
    sa.Column('price_input_mode', sa.String(length=16), nullable=True),
    sa.Column('price_input_price', sa.Numeric(precision=24, scale=12), nullable=True),
    sa.Column('price_output_price', sa.Numeric(precision=24, scale=12), nullable=True),
    sa.Column('price_cache_hit_price', sa.Numeric(precision=24, scale=12), nullable=True),
    sa.Column('price_cache_miss_price', sa.Numeric(precision=24, scale=12), nullable=True),
    sa.Column('final_amount_numerator', sa.String(length=64), nullable=True),
    sa.Column('final_amount_denominator', sa.String(length=64), nullable=True),
    sa.Column('known_amount_numerator', sa.String(length=64), nullable=True),
    sa.Column('known_amount_denominator', sa.String(length=64), nullable=True),
    sa.Column('amount_issues', sa.String(length=255), nullable=True),
    sa.Column('request_id', sa.String(length=128), nullable=True),
    sa.Column('created_at', sa.DateTime(), server_default=sa.text('CURRENT_TIMESTAMP'), nullable=False),
    sa.CheckConstraint('attempt_no >= 1', name='ck_model_calls_attempt'),
    sa.CheckConstraint("status IN ('succeeded', 'failed', 'cancelled', 'timeout')", name='ck_model_calls_status'),
    sa.CheckConstraint('(is_system = 1 AND user_id IS NULL) OR (is_system = 0 AND user_id IS NOT NULL)', name='ck_model_calls_attribution'),
    sa.ForeignKeyConstraint(['user_id'], ['users.id'], ),
    sa.ForeignKeyConstraint(['provider_id'], ['providers.id'], ),
    sa.ForeignKeyConstraint(['provider_revision_id'], ['provider_revisions.id'], ),
    sa.PrimaryKeyConstraint('id')
    )
    op.create_index('ix_model_calls_user_created', 'model_calls', ['user_id', 'created_at'], unique=False)
    op.create_index('ix_model_calls_provider_revision', 'model_calls', ['provider_revision_id'], unique=False)
    op.create_index('ix_model_calls_task', 'model_calls', ['task_ref'], unique=False)


def downgrade() -> None:
    op.drop_index('ix_model_calls_task', table_name='model_calls')
    op.drop_index('ix_model_calls_provider_revision', table_name='model_calls')
    op.drop_index('ix_model_calls_user_created', table_name='model_calls')
    op.drop_table('model_calls')
