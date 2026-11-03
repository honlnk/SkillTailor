"""技能数据模型：skills、skill_revisions、skill_files（P06-05）。

规则（架构文档"数据模型与版本""技能包与流程协议"）：
- skill_revisions 不可变：只插入新行，任何代码路径不得 UPDATE；同一技能内
  revision_no 递增，历史修订永久保留供运行快照回读；
- skill_files 按修订与规范化相对路径唯一；包文件保存在应用库（文本内容），
  不落磁盘，读取走受限服务接口（P06-06）；
- 当前修订是 skills.current_revision_id 指针，不能用"最新一条"隐式决定；
- 来源追踪：从共享仓库安装版本复制而来时记 source_repository_version_id
  （P08 仓库表落地后补外键；届时删除个人技能不抹除独立共享版本）；
- status 启停只影响新运行；历史运行使用锁定快照并复查授权。
"""

from __future__ import annotations

import datetime as dt

from sqlalchemy import (
    JSON,
    CheckConstraint,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    String,
    UniqueConstraint,
    func,
)
from sqlalchemy.dialects.mysql import MEDIUMTEXT
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.infrastructure.db import Base

# skills.created_by/updated_by 外键指向的 users 表（导入即加入同一 Base 元数据）
from app.modules.identity import models as _identity_models  # noqa: E402,F401

SKILL_STATUSES = ("enabled", "disabled")


class Skill(Base):
    """个人技能：归属唯一用户，展示名同一所有者内唯一；当前修订是指针。"""

    __tablename__ = "skills"

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    owner_user_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("users.id"), nullable=False, index=True)
    """展示名（同一所有者内唯一）。"""
    name: Mapped[str] = mapped_column(String(200), nullable=False)
    """enabled/disabled：启停只影响新运行。"""
    status: Mapped[str] = mapped_column(String(16), nullable=False)
    """当前修订指针；新建尚无修订时为 NULL。"""
    current_revision_id: Mapped[str | None] = mapped_column(
        String(36), ForeignKey("skill_revisions.id", use_alter=True,
                               name="fk_skills_current_revision"),
        nullable=True)
    """从共享仓库安装版本复制而来时记来源版本 ID（P08 前为普通列）。"""
    source_repository_version_id: Mapped[str | None] = mapped_column(
        String(36), nullable=True)
    """草稿文件集（可变工作副本，P06-07）：路径 -> 内容；NULL = 无草稿。

    草稿与不可变修订是两种状态：草稿只做路径/类型/数量/大小限制，不产生
    修订行；正式保存（完整文件集 + 全图校验）后清空。
    """
    draft_files: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    draft_updated_at: Mapped[dt.datetime | None] = mapped_column(
        DateTime, nullable=True)
    created_at: Mapped[dt.datetime] = mapped_column(
        DateTime, nullable=False, server_default=func.now())
    updated_at: Mapped[dt.datetime] = mapped_column(
        DateTime, nullable=False, server_default=func.now(), onupdate=func.now())

    revisions: Mapped[list["SkillRevision"]] = relationship(
        back_populates="skill", cascade="all, delete-orphan",
        foreign_keys="SkillRevision.skill_id")

    __table_args__ = (
        UniqueConstraint("owner_user_id", "name", name="uq_skills_owner_name"),
        CheckConstraint("status IN ('enabled', 'disabled')", name="ck_skills_status"),
    )


class SkillRevision(Base):
    """不可变个人修订：一次保存的全部包文件与内容哈希。"""

    __tablename__ = "skill_revisions"

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    skill_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("skills.id", ondelete="CASCADE"), nullable=False)
    """同一技能内递增的修订号。"""
    revision_no: Mapped[int] = mapped_column(Integer, nullable=False)
    """workflow.json 声明的协议版本（schema_version，如 1.0）。"""
    protocol_version: Mapped[str] = mapped_column(String(16), nullable=False)
    """workflow.json 声明的流程 ID。"""
    workflow_id: Mapped[str] = mapped_column(String(64), nullable=False)
    """技能展示版本（与个人修订 ID、协议版本分别保存）。"""
    display_version: Mapped[str | None] = mapped_column(String(32), nullable=True)
    """规范化文件集（路径排序 + 内容）的 sha256。"""
    content_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    file_count: Mapped[int] = mapped_column(Integer, nullable=False)
    total_bytes: Mapped[int] = mapped_column(Integer, nullable=False)
    created_by: Mapped[str] = mapped_column(
        String(36), ForeignKey("users.id"), nullable=False)
    created_at: Mapped[dt.datetime] = mapped_column(
        DateTime, nullable=False, server_default=func.now())

    skill: Mapped[Skill] = relationship(
        back_populates="revisions", foreign_keys=[skill_id])
    files: Mapped[list["SkillFile"]] = relationship(
        back_populates="revision", cascade="all, delete-orphan")

    __table_args__ = (
        UniqueConstraint("skill_id", "revision_no", name="uq_skill_revisions_no"),
        Index("ix_skill_revisions_skill_created", "skill_id", "created_at"),
    )


class SkillFile(Base):
    """修订内的受限文本文件：路径白名单与大小限制见 storage 模块。"""

    __tablename__ = "skill_files"

    revision_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("skill_revisions.id", ondelete="CASCADE"),
        primary_key=True)
    """规范化相对路径（SKILL.md/workflow.json/examples.json/references/*.md|txt）。"""
    path: Mapped[str] = mapped_column(String(256), primary_key=True)
    content: Mapped[str] = mapped_column(MEDIUMTEXT, nullable=False)
    bytes: Mapped[int] = mapped_column(Integer, nullable=False)

    revision: Mapped[SkillRevision] = relationship(back_populates="files")
