"""p06 skills tables

Revision ID: a1f5c8d3e2b7
Revises: c9d4a1f2e7b3
Create Date: 2026-11-03 15:30:00.000000

skills / skill_revisions / skill_files（P06-05）：修订不可变（只插入），
文件按修订与规范化相对路径唯一，当前修订是 skills 指针（建表后 ALTER 添加，
避免与 skill_revisions.skill_id 循环依赖阻塞建表）。
"""

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import mysql


revision = 'a1f5c8d3e2b7'
down_revision = 'c9d4a1f2e7b3'
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table('skills',
    sa.Column('id', sa.String(length=36), nullable=False),
    sa.Column('owner_user_id', sa.String(length=36), nullable=False),
    sa.Column('name', sa.String(length=200), nullable=False),
    sa.Column('status', sa.String(length=16), nullable=False),
    sa.Column('current_revision_id', sa.String(length=36), nullable=True),
    sa.Column('source_repository_version_id', sa.String(length=36), nullable=True),
    sa.Column('created_at', sa.DateTime(), server_default=sa.text('CURRENT_TIMESTAMP'), nullable=False),
    sa.Column('updated_at', sa.DateTime(), server_default=sa.text('CURRENT_TIMESTAMP'), nullable=False),
    sa.CheckConstraint("status IN ('enabled', 'disabled')", name='ck_skills_status'),
    sa.ForeignKeyConstraint(['owner_user_id'], ['users.id'], name='fk_skills_owner'),
    sa.PrimaryKeyConstraint('id'),
    sa.UniqueConstraint('owner_user_id', 'name', name='uq_skills_owner_name')
    )
    op.create_index('ix_skills_owner_user_id', 'skills', ['owner_user_id'], unique=False)

    op.create_table('skill_revisions',
    sa.Column('id', sa.String(length=36), nullable=False),
    sa.Column('skill_id', sa.String(length=36), nullable=False),
    sa.Column('revision_no', sa.Integer(), nullable=False),
    sa.Column('protocol_version', sa.String(length=16), nullable=False),
    sa.Column('workflow_id', sa.String(length=64), nullable=False),
    sa.Column('display_version', sa.String(length=32), nullable=True),
    sa.Column('content_hash', sa.String(length=64), nullable=False),
    sa.Column('file_count', sa.Integer(), nullable=False),
    sa.Column('total_bytes', sa.Integer(), nullable=False),
    sa.Column('created_by', sa.String(length=36), nullable=False),
    sa.Column('created_at', sa.DateTime(), server_default=sa.text('CURRENT_TIMESTAMP'), nullable=False),
    sa.ForeignKeyConstraint(['skill_id'], ['skills.id'], name='fk_skill_revisions_skill', ondelete='CASCADE'),
    sa.ForeignKeyConstraint(['created_by'], ['users.id'], name='fk_skill_revisions_created_by'),
    sa.PrimaryKeyConstraint('id'),
    sa.UniqueConstraint('skill_id', 'revision_no', name='uq_skill_revisions_no')
    )
    op.create_index('ix_skill_revisions_skill_created', 'skill_revisions',
                    ['skill_id', 'created_at'], unique=False)

    op.create_table('skill_files',
    sa.Column('revision_id', sa.String(length=36), nullable=False),
    sa.Column('path', sa.String(length=256), nullable=False),
    sa.Column('content', mysql.MEDIUMTEXT(), nullable=False),
    sa.Column('bytes', sa.Integer(), nullable=False),
    sa.ForeignKeyConstraint(['revision_id'], ['skill_revisions.id'], name='fk_skill_files_revision', ondelete='CASCADE'),
    sa.PrimaryKeyConstraint('revision_id', 'path')
    )

    op.create_foreign_key('fk_skills_current_revision', 'skills',
                          'skill_revisions', ['current_revision_id'], ['id'],
                          ondelete='SET NULL')


def downgrade() -> None:
    # MySQL 8 不允许 DROP 与循环依赖中的列/约束顺序错误：先删指针外键再删表。
    op.drop_constraint('fk_skills_current_revision', 'skills', type_='foreignkey')
    op.drop_table('skill_files')
    op.drop_table('skill_revisions')
    op.drop_index('ix_skills_owner_user_id', table_name='skills')
    op.drop_table('skills')
