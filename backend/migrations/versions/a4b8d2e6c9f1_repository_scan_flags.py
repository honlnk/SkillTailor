"""repository scan flags

Revision ID: a4b8d2e6c9f1
Revises: e3a7c9f5d1b8
Create Date: 2026-11-04 17:40:00.000000

repository_versions.scan_flags（P08-03）：上传内容扫描标记——疑似业务
数据等需管理员人工复核的发现随版本落库（JSON 数组），供 P08-06 管理端
复核展示；凭据类内容在上传时直接阻断，不产生版本行。
"""

from alembic import op
import sqlalchemy as sa


revision = 'a4b8d2e6c9f1'
down_revision = 'e3a7c9f5d1b8'
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column('repository_versions',
                  sa.Column('scan_flags', sa.Text(), nullable=True))


def downgrade() -> None:
    op.drop_column('repository_versions', 'scan_flags')
