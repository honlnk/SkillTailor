"""installations.status 增加 superseded（P08-09 升级历史）

Revision ID: b7c3e9f2a5d8
Revises: a4b8d2e6c9f1
Create Date: 2026-11-04
"""

from alembic import op

# revision identifiers, used by Alembic.
revision = "b7c3e9f2a5d8"
down_revision = "a4b8d2e6c9f1"
branch_labels = None
depends_on = None


def upgrade() -> None:
    # 升级把旧安装标 superseded（事实行保留，历史可查），约束先放开
    op.drop_constraint("ck_installations_status", "installations",
                       type_="check")
    op.create_check_constraint(
        "ck_installations_status", "installations",
        "status IN ('installed', 'superseded', 'removed')")


def downgrade() -> None:
    op.drop_constraint("ck_installations_status", "installations",
                       type_="check")
    op.create_check_constraint(
        "ck_installations_status", "installations",
        "status IN ('installed', 'removed')")
