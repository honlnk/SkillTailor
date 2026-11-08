"""r1 runs.authorization_version：运行启动授权版本锚点

Revision ID: d4a8c2f6e1b9
Revises: f4c6e8a2b1d9
Create Date: 2026-11-08 10:00:00.000000

复核修复批 R1（问题 1）：在途权限变更不得让旧运行半途换新范围继续。
运行在开始执行时锚定当时的 users.authorization_version 到
runs.authorization_version；恢复/接管/子运行唤醒入口与图内节点边界都按
「启动版本 == 当前版本」复查，变化即关闭式终止（failed/authorization_changed
或 stop_reason=actor_unavailable），已发生的模型用量与已提交动作如实保留。

旧部署处理：存量行保持 NULL（不回填伪造历史版本），由接管/恢复入口在
新执行段开始处按当前版本补锚定——锚定动作只发生在段首，段内仍按版本
对账关闭。新任务一律以执行时最新权限锚定。
"""

from alembic import op
import sqlalchemy as sa

revision = "d4a8c2f6e1b9"
down_revision = "f4c6e8a2b1d9"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("runs", sa.Column(
        "authorization_version", sa.Integer(), nullable=True,
        comment="启动执行时锚定的用户授权版本；NULL=存量运行未锚定（段首补锚定）"))


def downgrade() -> None:
    op.drop_column("runs", "authorization_version")
