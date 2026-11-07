"""技能 CRUD、草稿、启停与删除（P06-07）。

- 草稿是技能行上的可变 JSON（draft_files）：未过全图校验的工作副本，仅做
  路径/类型/数量/大小限制；正式保存（save_revision）必过统一校验并清空草稿
  ——草稿与已保存修订是两种状态，草稿不产生修订行；
- 启停幂等（同状态重复设置返回当前状态，P03-05 语义）：status 只影响新运行；
- 删除级联清理本人技能的修订与文件行；历史运行在 P06-09 起使用自己的内容
  快照，不依赖技能表存活；独立共享版本（P08 仓库表）不受影响；
- 列表/历史读取都经归属校验。
"""

from __future__ import annotations

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.infrastructure.errors import ConflictError, NotFoundError, PermissionDeniedError
from app.modules.ownership import ensure_owned
from app.modules.skills import models
from app.modules.skills import storage


def _locked_skill(session: Session, actor_user_id: str, skill_id: str) -> models.Skill:
    skill = storage._get_skill(session, skill_id, for_update=True)
    ensure_owned(owner_user_id=skill.owner_user_id, actor_user_id=actor_user_id,
                 what="技能", exc_factory=PermissionDeniedError)
    return skill


def _validate_draft_files(files: object) -> dict[str, str]:
    """草稿校验：逐文件路径/内容限制与数量/总量；不要求必选文件、不做图校验。"""
    if not isinstance(files, dict):
        raise storage.SkillFileRejected("草稿必须是 路径 -> 内容 的映射")
    normalized: dict[str, str] = {}
    for raw_path, raw_content in files.items():
        path = storage.check_path(raw_path)
        if path in normalized:
            raise storage.SkillFileRejected(f"文件路径重复：{path}")
        normalized[path] = storage._check_content(path, raw_content)
    references = [p for p in normalized if p.startswith("references/")]
    if len(references) > storage.MAX_REFERENCE_FILES:
        raise storage.SkillFileRejected(
            f"references 文件数量超过上限（{storage.MAX_REFERENCE_FILES}）")
    if len(normalized) > storage.MAX_TOTAL_FILES:
        raise storage.SkillFileRejected(
            f"文件总数超过上限（{storage.MAX_TOTAL_FILES}）")
    total = sum(len(c.encode("utf-8")) for c in normalized.values())
    if total > storage.MAX_TOTAL_BYTES:
        raise storage.SkillFileRejected(
            f"包总大小超过上限（{storage.MAX_TOTAL_BYTES} 字节）")
    return normalized


# ---------------------------------------------------------------- 草稿（可变工作副本）


def save_draft(session: Session, *, actor_user_id: str, skill_id: str,
               files: dict[str, str]) -> None:
    """保存草稿文件集到技能行（不产生修订、不动当前指针）。"""
    skill = _locked_skill(session, actor_user_id, skill_id)
    skill.draft_files = _validate_draft_files(files)
    skill.draft_updated_at = func.now()
    session.flush()


def get_draft(session: Session, *, actor_user_id: str, skill_id: str) -> dict[str, str] | None:
    """读取草稿（无草稿返回 None）；经归属校验。"""
    skill = storage.get_owned_skill(session, actor_user_id=actor_user_id,
                                    skill_id=skill_id)
    return dict(skill.draft_files) if skill.draft_files else None


def discard_draft(session: Session, *, actor_user_id: str, skill_id: str) -> None:
    """清空草稿；幂等（无草稿也成功）。"""
    skill = _locked_skill(session, actor_user_id, skill_id)
    skill.draft_files = None
    skill.draft_updated_at = None
    session.flush()


def save_revision_from_draft(
    session: Session, *, actor_user_id: str, skill_id: str,
    display_version: str | None = None,
) -> models.SkillRevision:
    """把当前草稿作为新修订正式保存（完整文件集 + 全图校验），成功后清空草稿。

    F2/问题 9：进入服务即锁定技能行——读草稿、全图校验、建修订、移动当前
    指针、清空草稿在同一把行锁与同一事务内完成（save_draft 共用同一把锁）。
    并发保存的新草稿要么先于本事务提交（本事务读到它、修订即取它）、要么
    在本事务之后写入（保留为新草稿），不会出现"保存旧 A 却删掉并发的新 B"。
    校验失败回滚：草稿与指针都不变。
    """
    skill = _locked_skill(session, actor_user_id, skill_id)
    if not skill.draft_files:
        raise NotFoundError("没有可保存的草稿")
    files = dict(skill.draft_files)
    revision = storage.save_revision(
        session, actor_user_id=actor_user_id, skill_id=skill_id,
        files=files, display_version=display_version)
    skill.draft_files = None
    skill.draft_updated_at = None
    session.flush()
    return revision


# ---------------------------------------------------------------- 列表与历史


def list_skills(session: Session, *, actor_user_id: str) -> list[dict]:
    """本人技能清单（含当前修订摘要与草稿标记），更新时间倒序。

    不依赖 repository 模块（结构性保证：保存/执行路径与仓库解耦）；
    共享副本的凭据风险标注（P18/F1 repository_credential_risk）由
    repository 服务在 API 层组合补上（annotate_credential_risk）。
    """
    skills = session.execute(
        select(models.Skill)
        .where(models.Skill.owner_user_id == actor_user_id)
        .order_by(models.Skill.updated_at.desc(), models.Skill.id)
    ).scalars().all()
    result = []
    for skill in skills:
        revision = (session.get(models.SkillRevision, skill.current_revision_id)
                    if skill.current_revision_id else None)
        result.append({
            "skill_id": skill.id,
            "name": skill.name,
            "status": skill.status,
            "has_draft": bool(skill.draft_files),
            "current_revision_no": revision.revision_no if revision else None,
            "display_version": revision.display_version if revision else None,
            "protocol_version": revision.protocol_version if revision else None,
            "workflow_id": revision.workflow_id if revision else None,
            "content_hash": revision.content_hash if revision else None,
            "source_repository_version_id": skill.source_repository_version_id,
            "updated_at": skill.updated_at.isoformat() if skill.updated_at else None,
        })
    return result


def list_revisions(session: Session, *, actor_user_id: str, skill_id: str) -> list[dict]:
    """修订历史（不含文件内容），修订号倒序。"""
    skill = storage.get_owned_skill(session, actor_user_id=actor_user_id,
                                    skill_id=skill_id)
    revisions = session.execute(
        select(models.SkillRevision)
        .where(models.SkillRevision.skill_id == skill.id)
        .order_by(models.SkillRevision.revision_no.desc())
    ).scalars().all()
    return [{
        "revision_id": r.id,
        "revision_no": r.revision_no,
        "display_version": r.display_version,
        "protocol_version": r.protocol_version,
        "workflow_id": r.workflow_id,
        "content_hash": r.content_hash,
        "file_count": r.file_count,
        "total_bytes": r.total_bytes,
        "is_current": r.id == skill.current_revision_id,
        "created_at": r.created_at.isoformat() if r.created_at else None,
    } for r in revisions]


# ---------------------------------------------------------------- 改名 / 启停 / 删除


def rename_skill(session: Session, *, actor_user_id: str, skill_id: str,
                 name: str) -> None:
    """修改展示名；同一所有者内唯一。"""
    skill = _locked_skill(session, actor_user_id, skill_id)
    name = name.strip() if isinstance(name, str) else ""
    if not name or len(name) > 200:
        raise storage.SkillFileRejected("技能名称必须是 1~200 个字符")
    if name != skill.name:
        exists = session.execute(
            select(models.Skill.id).where(
                models.Skill.owner_user_id == skill.owner_user_id,
                models.Skill.name == name,
                models.Skill.id != skill.id)).scalar_one_or_none()
        if exists is not None:
            raise ConflictError("同名技能已存在")
        skill.name = name
    session.flush()


def set_skill_status(session: Session, *, actor_user_id: str, skill_id: str,
                     status: str) -> str:
    """启停（enabled/disabled）；同状态重复设置幂等返回当前状态。"""
    if status not in models.SKILL_STATUSES:
        raise storage.SkillFileRejected("status 只允许 enabled/disabled")
    skill = _locked_skill(session, actor_user_id, skill_id)
    skill.status = status
    session.flush()
    return skill.status


def delete_skill(session: Session, *, actor_user_id: str, skill_id: str) -> None:
    """删除本人技能（级联修订与文件行、草稿）。

    历史运行自 P06-09 起使用运行自带内容快照，不依赖技能表；独立共享版本
    （P08 仓库）是独立表，不受影响。
    """
    skill = _locked_skill(session, actor_user_id, skill_id)
    session.delete(skill)
    session.flush()
