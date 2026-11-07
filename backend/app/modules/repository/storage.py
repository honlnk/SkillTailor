"""共享仓库存储原语（P08-01）：共享技能、不可变版本、推荐指针、安装记录。

- 文件集校验复用个人技能同一实现（skills.storage.validate_file_set：
  路径白名单/必选文件/数量大小限制/真实契约流程校验/内容哈希算法）——
  上传包与个人修订同一规范，单一事实来源；
- 版本内容不可变：create_version 只插入；状态流转（P08-05）经
  set_version_status 显式更新 status/status_note，内容列无任何更新路径；
- 推荐版本是显式指针：set_recommended_version 校验版本属于该技能且已
  发布（推荐必须指向可安装内容）；
- 安装记录为事实行：record_installation 只插入；副本删除时
  mark_removed 仅改 status（历史保留，P08-09）。
- 版本状态机（P08-05）：pending→published（发布）/ pending→draft（验证
  不通过退回，必须记原因）/ draft→pending（重新提交验证）/
  published→deprecated（废弃）；published 不回退、deprecated 终态——
  已发布内容不原地覆盖，修改=上传新版本；废弃被推荐版本前须先切换或
  清空指针（推荐始终指向明确已发布版本，A20）。
"""

from __future__ import annotations

import datetime as dt
import json
import uuid
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.infrastructure.errors import ConflictError, NotFoundError
from app.modules.repository import models
from app.modules.skills import storage as skill_storage

# 允许的状态流转（P08-05）：同状态、回退发布、复活终态均拒绝
ALLOWED_TRANSITIONS = frozenset({
    ("pending", "published"),   # 管理员验证通过并发布
    ("pending", "draft"),       # 验证不通过退回（必须记原因）
    ("draft", "pending"),       # 重新提交验证
    ("published", "deprecated"),  # 废弃（阻止新安装，P08-09）
})


class RepositorySkillRejected(ConflictError):
    """共享技能创建被拒（名称冲突等）。"""


class RepositoryVersionRejected(ConflictError):
    """共享版本操作被拒（状态流转/推荐指针不合法）。"""


def create_skill(session: Session, *, name: str, uploaded_by: str,
                 summary: str | None = None) -> models.RepositorySkill:
    """新建共享技能（名称全局唯一）；首版上传者记为作者。"""
    if not name or not name.strip():
        raise RepositorySkillRejected("共享技能名不能为空")
    name = name.strip()
    exists = session.execute(
        select(models.RepositorySkill.id)
        .where(models.RepositorySkill.name == name)).scalar_one_or_none()
    if exists is not None:
        raise RepositorySkillRejected(f"共享技能名已存在：{name}")
    skill = models.RepositorySkill(
        id=uuid.uuid4().hex, name=name,
        summary=(summary or "").strip()[:300] or None, created_by=uploaded_by)
    session.add(skill)
    session.flush()
    return skill


def get_skill(session: Session, skill_id: str) -> models.RepositorySkill:
    skill = session.get(models.RepositorySkill, skill_id)
    if skill is None:
        raise NotFoundError("共享技能不存在")
    return skill


def get_skill_by_name(session: Session, name: str) -> models.RepositorySkill:
    skill = session.execute(
        select(models.RepositorySkill)
        .where(models.RepositorySkill.name == name)).scalar_one_or_none()
    if skill is None:
        raise NotFoundError("共享技能不存在")
    return skill


def _next_version_no(session: Session, skill_id: str) -> int:
    current = session.execute(
        select(func.max(models.RepositoryVersion.version_no))
        .where(models.RepositoryVersion.repository_skill_id == skill_id)
    ).scalar_one()
    return (current or 0) + 1


def create_version(
    session: Session, *, skill: models.RepositorySkill,
    files: dict[str, str], uploaded_by: str,
    display_version: str | None = None,
    source_revision_id: str | None = None,
    scan_flags: list[dict] | None = None,
) -> models.RepositoryVersion:
    """上传一个不可变共享版本：同一文件集校验 → 复制文件副本 → 插入行。

    新版本固定 status='pending'（待验证，P08-05 由管理员流转）。
    scan_flags 是上传内容筛查标记（P08-03，疑似业务数据供人工复核），
    只随插入写入；凭据类内容在服务层已阻断，不会到达这里。
    同一内容重复上传也会得到新 version_no——共享版本按上传事实递增，
    内容去重由上层（P08-02）决定是否拒绝。
    """
    info = skill_storage.validate_file_set(files)
    version = models.RepositoryVersion(
        id=uuid.uuid4().hex, repository_skill_id=skill.id,
        version_no=_next_version_no(session, skill.id), status="pending",
        protocol_version=info.protocol_version, workflow_id=info.workflow_id,
        display_version=display_version, content_hash=info.content_hash,
        file_count=len(info.files), total_bytes=info.total_bytes,
        uploaded_by=uploaded_by, source_revision_id=source_revision_id,
        scan_flags=(json.dumps(scan_flags, ensure_ascii=False)
                    if scan_flags else None))
    session.add(version)
    session.flush()
    session.add_all(
        models.RepositoryFile(
            version_id=version.id, path=path, content=content,
            bytes=len(content.encode("utf-8")))
        for path, content in sorted(info.files.items()))
    session.flush()
    return version


def get_version(session: Session, version_id: str) -> models.RepositoryVersion:
    version = session.get(models.RepositoryVersion, version_id)
    if version is None:
        raise NotFoundError("共享版本不存在")
    return version


def list_versions(session: Session, skill_id: str) -> list[models.RepositoryVersion]:
    return list(session.execute(
        select(models.RepositoryVersion)
        .where(models.RepositoryVersion.repository_skill_id == skill_id)
        .order_by(models.RepositoryVersion.version_no.desc())
    ).scalars())


def set_recommended_version(session: Session, *, skill_id: str,
                            version_id: str) -> models.RepositorySkill:
    """推荐版本指针：版本必须属于该技能且已发布。

    P18/F1：复扫命中凭据类发现的版本不可设为推荐——推荐是拉新安装的
    入口，命中版本必须先处理（换版本上传或废弃）。
    """
    from app.modules.repository import screening

    skill = get_skill(session, skill_id)
    version = get_version(session, version_id)
    if version.repository_skill_id != skill.id:
        raise RepositoryVersionRejected("推荐版本不属于该共享技能")
    if version.status != "published":
        raise RepositoryVersionRejected("只能推荐已发布的版本")
    blocked = screening.credential_findings(
        json.loads(version.scan_flags) if version.scan_flags else [])
    if blocked:
        raise RepositoryVersionRejected(
            f"版本命中疑似凭据检查（{len(blocked)} 处），不可设为推荐")
    skill.recommended_version_id = version.id
    session.flush()
    return skill


def clear_recommended_version(session: Session, *,
                              skill_id: str) -> models.RepositorySkill:
    """清空推荐指针（废弃当前推荐版本前的显式动作；置空总是允许）。"""
    skill = get_skill(session, skill_id)
    skill.recommended_version_id = None
    session.flush()
    return skill


def set_version_status(
    session: Session, *, version_id: str, to_status: str,
    note: str | None = None,
) -> models.RepositoryVersion:
    """版本状态流转（P08-05）；只改 status/status_note（追加），内容列
    不可变。退回草稿必须记录原因；废弃推荐版本前须先切换/清空指针。"""
    version = get_version(session, version_id)
    if to_status not in models.VERSION_STATUSES:
        raise RepositoryVersionRejected(f"未知版本状态：{to_status}")
    if (version.status, to_status) not in ALLOWED_TRANSITIONS:
        raise RepositoryVersionRejected(
            f"不允许的状态流转：{version.status} → {to_status}"
            + ("（已发布内容不原地覆盖，修改请上传新版本）"
               if version.status == "published" else
               "（已废弃版本为终态）" if version.status == "deprecated" else ""))
    if to_status == "published":
        # P18/F1：复扫命中的凭据类发现阻断发布——待验证版本先处理命中
        # （换文件上传新版本）再谈发布；业务数据类标记仍走人工复核。
        from app.modules.repository import screening

        blocked = screening.credential_findings(
            json.loads(version.scan_flags) if version.scan_flags else [])
        if blocked:
            paths = "、".join(sorted({f.get("path", "?") for f in blocked})[:3])
            raise RepositoryVersionRejected(
                f"版本命中疑似凭据检查（{len(blocked)} 处，如 {paths}），不得发布")
    if to_status == "draft" and not (note and note.strip()):
        raise RepositoryVersionRejected("验证不通过退回草稿必须记录原因")
    if to_status == "deprecated":
        skill = get_skill(session, version.repository_skill_id)
        if skill.recommended_version_id == version.id:
            raise RepositoryVersionRejected(
                "该版本是推荐版本，请先切换或清空推荐指针再废弃")
    # 流转时间取数据库时钟（与 created_at 同源同口径；宿主机本地时区
    # 与会话时区不一致时，P09-05 处理记录与上传时间曾在同视图出现两个时钟）
    now = session.execute(select(func.now())).scalar()
    stamp = now.strftime("%Y-%m-%d %H:%M")
    entry = f"[{stamp}][{to_status}] {(note or '').strip()}".rstrip()
    version.status_note = ((version.status_note + "\n") if version.status_note
                           else "") + entry
    version.status = to_status
    session.flush()
    return version


def record_installation(session: Session, *, user_id: str,
                        version: models.RepositoryVersion,
                        skill_id: str | None = None) -> models.Installation:
    """记录一次安装事实：固定共享版本与内容哈希（P08-08 接服务层）。"""
    installation = models.Installation(
        id=uuid.uuid4().hex, user_id=user_id,
        repository_skill_id=version.repository_skill_id,
        repository_version_id=version.id, skill_id=skill_id,
        content_hash=version.content_hash, status="installed")
    session.add(installation)
    session.flush()
    return installation


def list_installations(session: Session, *, user_id: str,
                       repository_skill_id: str | None = None,
) -> list[models.Installation]:
    stmt = select(models.Installation).where(
        models.Installation.user_id == user_id)
    if repository_skill_id is not None:
        stmt = stmt.where(
            models.Installation.repository_skill_id == repository_skill_id)
    return list(session.execute(
        stmt.order_by(models.Installation.installed_at.desc())).scalars())


def mark_installation_removed(session: Session,
                              installation_id: str) -> models.Installation:
    """安装副本被删除时标记 removed：只改状态，事实行与历史保留。"""
    installation = session.get(models.Installation, installation_id)
    if installation is None:
        raise NotFoundError("安装记录不存在")
    if installation.status == "removed":
        return installation  # 幂等
    installation.status = "removed"
    session.flush()
    return installation


def mark_installation_superseded(session: Session,
                                 installation_id: str) -> models.Installation:
    """升级到其它版本时标记 superseded（P08-09）：事实行与历史保留。"""
    installation = session.get(models.Installation, installation_id)
    if installation is None:
        raise NotFoundError("安装记录不存在")
    if installation.status == "superseded":
        return installation  # 幂等
    installation.status = "superseded"
    session.flush()
    return installation


def version_files(session: Session, version_id: str) -> dict[str, str]:
    """版本文件副本全集（路径 -> 内容）；下载/安装复制用（P08-08）。"""
    return {
        row.path: row.content
        for row in session.execute(
            select(models.RepositoryFile)
            .where(models.RepositoryFile.version_id == version_id)
            .order_by(models.RepositoryFile.path)).scalars()}
