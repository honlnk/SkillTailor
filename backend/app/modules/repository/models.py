"""共享仓库数据模型：repository_skills、repository_versions、
repository_files、installations（P08-01）。

规则（架构文档"数据模型与版本""技能包与流程协议"）：
- 与个人技能分开保存：上传从个人修订复制允许文件生成独立共享版本，
  删除个人技能不删除已上传的仓库版本（来源修订外键 SET NULL 软化），
  删除安装副本不删除安装记录（skill_id SET NULL）；
- repository_versions 不可变：只插入新行，任何代码路径不得 UPDATE 内容
  列；已发布内容不原地覆盖，修改=上传新版本；同一技能 version_no 递增；
- 版本状态作用于版本（draft/pending/published/deprecated，P08-05 流转），
  推荐版本是 repository_skills.recommended_version_id 指针，不能用
  "最新一条"隐式决定；
- 安装固定版本与内容哈希；安装不增加业务权限（运行仍按用户授权复查）。
"""

from __future__ import annotations

import datetime as dt

from sqlalchemy import (
    CheckConstraint,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
    func,
)
from sqlalchemy.dialects.mysql import MEDIUMTEXT
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.infrastructure.db import Base

# 外键指向的表（导入即加入同一 Base 元数据）
from app.modules.identity import models as _identity_models  # noqa: E402,F401
from app.modules.skills import models as _skills_models  # noqa: E402,F401

VERSION_STATUSES = ("draft", "pending", "published", "deprecated")
INSTALLATION_STATUSES = ("installed", "removed")


class RepositorySkill(Base):
    """共享技能：全局唯一名称；推荐版本是指针（同一技能可多版本同时发布）。"""

    __tablename__ = "repository_skills"

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    """共享名（全局唯一，与个人技能名互不影响）。"""
    name: Mapped[str] = mapped_column(String(200), nullable=False)
    """简介（上传时取自 SKILL.md 首个非空行，P08-02）。"""
    summary: Mapped[str | None] = mapped_column(String(300), nullable=True)
    """首版上传者（作者展示与追溯用 P08-07）。"""
    created_by: Mapped[str] = mapped_column(
        String(36), ForeignKey("users.id"), nullable=False)
    """推荐版本指针；显式设置，不能由最新版本隐式决定。"""
    recommended_version_id: Mapped[str | None] = mapped_column(
        String(36), ForeignKey("repository_versions.id", use_alter=True,
                               name="fk_repo_skills_recommended"),
        nullable=True)
    created_at: Mapped[dt.datetime] = mapped_column(
        DateTime, nullable=False, server_default=func.now())
    updated_at: Mapped[dt.datetime] = mapped_column(
        DateTime, nullable=False, server_default=func.now(), onupdate=func.now())

    versions: Mapped[list["RepositoryVersion"]] = relationship(
        back_populates="repository_skill", cascade="all, delete-orphan",
        foreign_keys="RepositoryVersion.repository_skill_id")

    __table_args__ = (
        UniqueConstraint("name", name="uq_repository_skills_name"),
    )


class RepositoryVersion(Base):
    """不可变共享版本：一次上传的允许文件副本与内容哈希。

    内容列（protocol_version/workflow_id/content_hash/file_count/total_bytes
    与文件行）只插入不更新；状态列（status/status_note）按 P08-05 流转。
    """

    __tablename__ = "repository_versions"

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    repository_skill_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("repository_skills.id", ondelete="CASCADE"),
        nullable=False)
    """同一共享技能内递增的版本号。"""
    version_no: Mapped[int] = mapped_column(Integer, nullable=False)
    """draft/pending/published/deprecated：上传即 pending（待验证）。"""
    status: Mapped[str] = mapped_column(String(16), nullable=False)
    """状态流转说明（验证退回原因/废弃原因），只追加不覆盖语义由服务层保证。"""
    status_note: Mapped[str | None] = mapped_column(Text, nullable=True)
    protocol_version: Mapped[str] = mapped_column(String(16), nullable=False)
    workflow_id: Mapped[str] = mapped_column(String(64), nullable=False)
    """上传者明确绑定的共享版本号（P08-02）。"""
    display_version: Mapped[str | None] = mapped_column(String(32), nullable=True)
    """规范化文件集（路径排序 + 内容）的 sha256，与个人修订同一算法。"""
    content_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    file_count: Mapped[int] = mapped_column(Integer, nullable=False)
    total_bytes: Mapped[int] = mapped_column(Integer, nullable=False)
    uploaded_by: Mapped[str] = mapped_column(
        String(36), ForeignKey("users.id"), nullable=False)
    """来源个人修订（可追溯）；删除个人技能时置空，共享版本独立保留。"""
    source_revision_id: Mapped[str | None] = mapped_column(
        String(36), ForeignKey("skill_revisions.id", ondelete="SET NULL"),
        nullable=True)
    """上传内容扫描标记（P08-03）：疑似业务数据等需人工复核的发现，
    JSON 数组（路径/类型/掩码摘录）；凭据类在上传时直接阻断不落行。
    与 status_note（状态流转说明）分开，只随上传插入。"""
    scan_flags: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[dt.datetime] = mapped_column(
        DateTime, nullable=False, server_default=func.now())

    repository_skill: Mapped[RepositorySkill] = relationship(
        back_populates="versions",
        foreign_keys=[repository_skill_id])
    files: Mapped[list["RepositoryFile"]] = relationship(
        back_populates="version", cascade="all, delete-orphan")

    __table_args__ = (
        UniqueConstraint("repository_skill_id", "version_no",
                         name="uq_repository_versions_no"),
        CheckConstraint(
            "status IN ('draft', 'pending', 'published', 'deprecated')",
            name="ck_repository_versions_status"),
        Index("ix_repository_versions_skill_created",
              "repository_skill_id", "created_at"),
    )


class RepositoryFile(Base):
    """共享版本内的文件副本：与个人 skill_files 同一白名单与限制。"""

    __tablename__ = "repository_files"

    version_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("repository_versions.id", ondelete="CASCADE"),
        primary_key=True)
    path: Mapped[str] = mapped_column(String(256), primary_key=True)
    content: Mapped[str] = mapped_column(MEDIUMTEXT, nullable=False)
    bytes: Mapped[int] = mapped_column(Integer, nullable=False)

    version: Mapped[RepositoryVersion] = relationship(
        back_populates="files")


class Installation(Base):
    """安装记录：用户 × 共享版本的事实行，固定内容哈希。

    当前安装状态以个人技能（skills.source_repository_version_id）与
    status 为准；升级/重装新增行，不覆盖旧行（历史可查）。
    """

    __tablename__ = "installations"

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    user_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("users.id"), nullable=False, index=True)
    repository_skill_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("repository_skills.id"), nullable=False)
    repository_version_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("repository_versions.id"), nullable=False)
    """安装产生的个人副本技能；副本被删除后置空，安装记录保留。"""
    skill_id: Mapped[str | None] = mapped_column(
        String(36), ForeignKey("skills.id", ondelete="SET NULL"), nullable=True)
    """安装时固定的共享版本内容哈希。"""
    content_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    """installed/superseded/removed：superseded=升级到其它版本（P08-09），
    removed=副本删除；两种状态都保留事实行与历史。"""
    status: Mapped[str] = mapped_column(String(16), nullable=False)
    installed_at: Mapped[dt.datetime] = mapped_column(
        DateTime, nullable=False, server_default=func.now())

    __table_args__ = (
        CheckConstraint(
            "status IN ('installed', 'superseded', 'removed')",
            name="ck_installations_status"),
        Index("ix_installations_user_skill", "user_id", "repository_skill_id"),
    )
