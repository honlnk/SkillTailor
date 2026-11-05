"""p08 repository tables

Revision ID: e3a7c9f5d1b8
Revises: d9f1a3c5b2e4
Create Date: 2026-11-04 16:40:00.000000

repository_skills / repository_versions / repository_files / installations
（P08-01）：共享技能与个人技能分开保存；共享版本不可变（只插入）、状态
作用于版本、推荐版本是指针；安装记录固定版本与内容哈希。同时把既有
skills.source_repository_version_id、runs.installed_version_id 补上外键
（P06 建表时为普通列，P08 仓库表落地后兑现）。

recommended_version_id 经 ALTER 添加（建表后），避免与
repository_versions.repository_skill_id 循环依赖阻塞建表——与 P06
skills.current_revision_id 同一手法。
"""

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import mysql


revision = 'e3a7c9f5d1b8'
down_revision = 'd9f1a3c5b2e4'
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table('repository_skills',
    sa.Column('id', sa.String(length=36), nullable=False),
    sa.Column('name', sa.String(length=200), nullable=False),
    sa.Column('summary', sa.String(length=300), nullable=True),
    sa.Column('created_by', sa.String(length=36), nullable=False),
    sa.Column('recommended_version_id', sa.String(length=36), nullable=True),
    sa.Column('created_at', sa.DateTime(), server_default=sa.text('CURRENT_TIMESTAMP'), nullable=False),
    sa.Column('updated_at', sa.DateTime(), server_default=sa.text('CURRENT_TIMESTAMP'), nullable=False),
    sa.ForeignKeyConstraint(['created_by'], ['users.id'], name='fk_repo_skills_created_by'),
    sa.PrimaryKeyConstraint('id'),
    sa.UniqueConstraint('name', name='uq_repository_skills_name')
    )
    op.create_table('repository_versions',
    sa.Column('id', sa.String(length=36), nullable=False),
    sa.Column('repository_skill_id', sa.String(length=36), nullable=False),
    sa.Column('version_no', sa.Integer(), nullable=False),
    sa.Column('status', sa.String(length=16), nullable=False),
    sa.Column('status_note', sa.Text(), nullable=True),
    sa.Column('protocol_version', sa.String(length=16), nullable=False),
    sa.Column('workflow_id', sa.String(length=64), nullable=False),
    sa.Column('display_version', sa.String(length=32), nullable=True),
    sa.Column('content_hash', sa.String(length=64), nullable=False),
    sa.Column('file_count', sa.Integer(), nullable=False),
    sa.Column('total_bytes', sa.Integer(), nullable=False),
    sa.Column('uploaded_by', sa.String(length=36), nullable=False),
    sa.Column('source_revision_id', sa.String(length=36), nullable=True),
    sa.Column('created_at', sa.DateTime(), server_default=sa.text('CURRENT_TIMESTAMP'), nullable=False),
    sa.CheckConstraint("status IN ('draft', 'pending', 'published', 'deprecated')", name='ck_repository_versions_status'),
    sa.ForeignKeyConstraint(['repository_skill_id'], ['repository_skills.id'], name='fk_repo_versions_skill', ondelete='CASCADE'),
    sa.ForeignKeyConstraint(['uploaded_by'], ['users.id'], name='fk_repo_versions_uploaded_by'),
    sa.ForeignKeyConstraint(['source_revision_id'], ['skill_revisions.id'], name='fk_repo_versions_source_revision', ondelete='SET NULL'),
    sa.PrimaryKeyConstraint('id'),
    sa.UniqueConstraint('repository_skill_id', 'version_no', name='uq_repository_versions_no')
    )
    op.create_index('ix_repository_versions_skill_created', 'repository_versions',
                    ['repository_skill_id', 'created_at'], unique=False)
    op.create_table('repository_files',
    sa.Column('version_id', sa.String(length=36), nullable=False),
    sa.Column('path', sa.String(length=256), nullable=False),
    sa.Column('content', mysql.MEDIUMTEXT(), nullable=False),
    sa.Column('bytes', sa.Integer(), nullable=False),
    sa.ForeignKeyConstraint(['version_id'], ['repository_versions.id'], name='fk_repo_files_version', ondelete='CASCADE'),
    sa.PrimaryKeyConstraint('version_id', 'path')
    )
    op.create_table('installations',
    sa.Column('id', sa.String(length=36), nullable=False),
    sa.Column('user_id', sa.String(length=36), nullable=False),
    sa.Column('repository_skill_id', sa.String(length=36), nullable=False),
    sa.Column('repository_version_id', sa.String(length=36), nullable=False),
    sa.Column('skill_id', sa.String(length=36), nullable=True),
    sa.Column('content_hash', sa.String(length=64), nullable=False),
    sa.Column('status', sa.String(length=16), nullable=False),
    sa.Column('installed_at', sa.DateTime(), server_default=sa.text('CURRENT_TIMESTAMP'), nullable=False),
    sa.CheckConstraint("status IN ('installed', 'removed')", name='ck_installations_status'),
    sa.ForeignKeyConstraint(['user_id'], ['users.id'], name='fk_installations_user'),
    sa.ForeignKeyConstraint(['repository_skill_id'], ['repository_skills.id'], name='fk_installations_repo_skill'),
    sa.ForeignKeyConstraint(['repository_version_id'], ['repository_versions.id'], name='fk_installations_repo_version'),
    sa.ForeignKeyConstraint(['skill_id'], ['skills.id'], name='fk_installations_skill', ondelete='SET NULL'),
    sa.PrimaryKeyConstraint('id')
    )
    op.create_index('ix_installations_user_id', 'installations', ['user_id'], unique=False)
    op.create_index('ix_installations_user_skill', 'installations',
                    ['user_id', 'repository_skill_id'], unique=False)
    # 循环指针：建表后补外键
    op.create_foreign_key('fk_repo_skills_recommended', 'repository_skills',
                          'repository_versions', ['recommended_version_id'], ['id'])
    # P06 普通列兑现外键（既有行均为 NULL，直接添加）
    op.create_foreign_key('fk_skills_source_repo_version', 'skills',
                          'repository_versions', ['source_repository_version_id'], ['id'])
    op.create_foreign_key('fk_runs_installed_version', 'runs',
                          'repository_versions', ['installed_version_id'], ['id'])


def downgrade() -> None:
    op.drop_constraint('fk_runs_installed_version', 'runs', type_='foreignkey')
    op.drop_constraint('fk_skills_source_repo_version', 'skills', type_='foreignkey')
    op.drop_constraint('fk_repo_skills_recommended', 'repository_skills', type_='foreignkey')
    op.drop_index('ix_installations_user_skill', table_name='installations')
    op.drop_index('ix_installations_user_id', table_name='installations')
    op.drop_table('installations')
    op.drop_table('repository_files')
    op.drop_index('ix_repository_versions_skill_created', table_name='repository_versions')
    op.drop_table('repository_versions')
    op.drop_table('repository_skills')
