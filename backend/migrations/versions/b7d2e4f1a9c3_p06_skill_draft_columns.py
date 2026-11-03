"""p06 skill draft columns

Revision ID: b7d2e4f1a9c3
Revises: a1f5c8d3e2b7
Create Date: 2026-11-03 16:20:00.000000

skills 增加草稿列（P06-07）：draft_files JSON 工作副本 + draft_updated_at。
"""

from alembic import op
import sqlalchemy as sa


revision = 'b7d2e4f1a9c3'
down_revision = 'a1f5c8d3e2b7'
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column('skills',
                  sa.Column('draft_files', sa.JSON(), nullable=True))
    op.add_column('skills',
                  sa.Column('draft_updated_at', sa.DateTime(), nullable=True))


def downgrade() -> None:
    op.drop_column('skills', 'draft_updated_at')
    op.drop_column('skills', 'draft_files')
