"""共享仓库服务（P08-02 起）：上传绑定、内容筛查与仓库写入口。

上传规则（架构文档"共享上传要求存在与具体修订绑定的用户共享意图"）：
- 绑定明确选定的个人修订：revision_id 必填，不默认当前指针——当前修订可能
  已移动，共享内容必须是上传者点名的那一份；
- 绑定共享版本号：display_version 必填（用户显式给出的版本标识）；
- 绑定共享意图：confirm_share=True 必填——意图只来自显式请求参数，任何
  SKILL.md 说明文本不参与判定（本模块不解析说明内容，由测试固化）；
- 保存草稿/保存修订/试运行不触发上传：本服务是仓库版本唯一的创建入口，
  skills 的 crud/runner 不 import 本模块（结构性保证，由测试固化）；
- 共享名是公共资源：新建要求全局唯一；向已有共享技能续传版本仅限该技能
  作者（repository_skills.created_by），他人 403——防止借他人名下追加内容；
- 上传包内容筛查（P08-03）：格式/路径/依赖/大小复用个人修订同一校验，
  疑似凭据阻断（不落行）、疑似业务数据标记随版本落库供人工复核；包
  内容只来自选定修订的允许文件——会话、执行日志与模型 Key 无进入通道。
"""

from __future__ import annotations

import json
import re

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.infrastructure.errors import (
    ConflictError,
    NotFoundError,
    PermissionDeniedError,
    ValidationAppError,
)
from app.modules.identity import models as identity_models
from app.modules.ownership import ensure_owned
from app.modules.repository import models, screening, storage
from app.modules.skills import inspection as skill_inspection
from app.modules.skills import models as skill_models
from app.modules.skills import storage as skill_storage


class UploadRejected(ValidationAppError):
    """上传请求缺少明确绑定（意图/版本号/目标）被拒。"""


def _derive_summary(files: dict[str, str]) -> str | None:
    """简介缺省取 SKILL.md 首个非空标题行（去 # 前缀），无则空。"""
    for line in (files.get("SKILL.md") or "").splitlines():
        text = line.strip().lstrip("#").strip()
        if text:
            return text[:300]
    return None


def upload_from_revision(
    session: Session, *, actor_user_id: str, skill_id: str,
    revision_id: str, display_version: str, confirm_share: bool = False,
    name: str | None = None, repository_skill_id: str | None = None,
    summary: str | None = None,
) -> models.RepositoryVersion:
    """把本人明确选定的个人修订单独上传为共享版本（内容复制，不可变）。

    新建共享技能（name 全局唯一）或向本人创建的共享技能续传新版本；
    版本插入即 pending，发布由管理员在 P08-05/06 流转。返回共享版本行。
    confirm_share 缺省 False：没有显式意图即拒绝（缺省不能是共享）。
    """
    if confirm_share is not True:
        raise UploadRejected("缺少明确的共享意图：请确认后重试（confirm_share）")
    if not isinstance(revision_id, str) or not revision_id:
        raise UploadRejected("必须明确选定的个人修订（revision_id）")
    if not isinstance(display_version, str) or not display_version.strip():
        raise UploadRejected("必须提供共享版本号（display_version）")
    display_version = display_version.strip()
    if len(display_version) > 32:
        raise UploadRejected("共享版本号超过 32 字符上限")
    if repository_skill_id is None and not (
            isinstance(name, str) and name.strip()):
        raise UploadRejected("必须提供共享技能名（新建）或已有共享技能 ID（续传）")

    # 归属：技能必须是本人的（他人 403、不存在 404，与技能服务同语义）
    skill = skill_storage.get_owned_skill(
        session, actor_user_id=actor_user_id, skill_id=skill_id)
    revision = session.execute(
        select(skill_models.SkillRevision)
        .where(skill_models.SkillRevision.id == revision_id,
               skill_models.SkillRevision.skill_id == skill.id)
    ).scalar_one_or_none()
    if revision is None:
        raise NotFoundError("技能修订不存在")

    # 目标共享技能：新建（名全局唯一）或续传（仅作者）
    if repository_skill_id is not None:
        target = storage.get_skill(session, repository_skill_id)
        ensure_owned(owner_user_id=target.created_by,
                     actor_user_id=actor_user_id, what="共享技能",
                     exc_factory=PermissionDeniedError)
    else:
        target = storage.create_skill(
            session, name=name, uploaded_by=actor_user_id,   # type: ignore[arg-type]
            summary=(summary or _derive_summary(
                skill_inspection.revision_files_for_copy(
                    session, revision=revision)) or None))

    files = skill_inspection.revision_files_for_copy(session, revision=revision)
    # 内容筛查（P08-03）：疑似凭据阻断（ScreeningRejected，掩码反馈），
    # 疑似业务数据标记随版本落库（管理员人工复核，P08-06 展示）
    flags = screening.screen_upload_files(files)
    return storage.create_version(
        session, skill=target, files=files, uploaded_by=actor_user_id,
        display_version=display_version, source_revision_id=revision.id,
        scan_flags=screening.findings_payload(flags) or None)


# ---------------------------------------------------------------- 用户端浏览


def _visible_versions(skill: models.RepositorySkill,
                      actor_user_id: str) -> list[models.RepositoryVersion]:
    """可见版本：已发布，或本人上传的（他人未发布/草稿/废弃不可见）。"""
    return [v for v in skill.versions
            if v.status == "published" or v.uploaded_by == actor_user_id]


def _workflow_of(files: dict[str, str]) -> dict:
    try:
        return json.loads(files.get("workflow.json") or "{}")
    except json.JSONDecodeError:
        return {}


def _browse_version_payload(version: models.RepositoryVersion,
                            names: dict[str, str]) -> dict:
    return {
        "version_id": version.id,
        "version_no": version.version_no,
        "display_version": version.display_version,
        "status": version.status,
        "content_hash": version.content_hash,
        "file_count": version.file_count,
        "total_bytes": version.total_bytes,
        "uploaded_by_name": names.get(version.uploaded_by),
        # P18/F1：凭据类命中标记（前端据此提示风险；命中版本停止新安装）
        "credential_blocked": _credential_blocked(version),
        "created_at": version.created_at.isoformat(),
    }


def _my_installation(session: Session, *, actor_user_id: str,
                     skill: models.RepositorySkill) -> dict | None:
    """本人当前生效安装（P08-09）：升级入口/页面展示用；无则 None。"""
    active = _active_installations(
        session, user_id=actor_user_id, repository_skill_id=skill.id)
    if not active:
        return None
    current = active[0]
    return {
        "installation_id": current.id,
        "skill_id": current.skill_id,
        "version_id": current.repository_version_id,
        "content_hash": current.content_hash,
    }


def browse_skills(session: Session, *, actor_user_id: str,
                  q: str | None = None) -> list[dict]:
    """仓库搜索（P08-07）：按名称/简介模糊匹配；只返回对当前用户有可见
    版本的技能（无已发布版本且非本人上传的技能整体不可见）。"""
    skills = list(session.execute(
        select(models.RepositorySkill)
        .order_by(models.RepositorySkill.created_at.desc())).scalars())
    keyword = (q or "").strip()
    visible = [s for s in skills if _visible_versions(s, actor_user_id)]
    if keyword:
        visible = [s for s in visible
                   if keyword in s.name or keyword in (s.summary or "")]
    if not visible:
        return []
    names = _user_names(session, {
        s.created_by for s in visible}
        | {v.uploaded_by for s in visible for v in _visible_versions(s, actor_user_id)})
    return [{
        "repository_skill_id": skill.id,
        "name": skill.name,
        "summary": skill.summary,
        "author_name": names.get(skill.created_by),
        "is_mine": skill.created_by == actor_user_id,  # F4：我的技能页续传目标筛选
        "recommended_version_id": skill.recommended_version_id,
        "published_count": sum(
            1 for v in skill.versions if v.status == "published"),
        "latest_published": next(
            (v.version_no for v in sorted(
                skill.versions, key=lambda v: v.version_no, reverse=True)
             if v.status == "published"), None),
        "versions": [_browse_version_payload(v, names)
                     for v in sorted(
                         _visible_versions(skill, actor_user_id),
                         key=lambda v: v.version_no, reverse=True)],
        "my_installation": _my_installation(
            session, actor_user_id=actor_user_id, skill=skill),
    } for skill in visible]


def _get_visible_skill(session: Session, *, actor_user_id: str,
                       skill_id: str) -> models.RepositorySkill:
    skill = storage.get_skill(session, skill_id)
    if not _visible_versions(skill, actor_user_id):
        # 与平台同语义：他人未发布不可读（403），不存在的技能 404
        ensure_owned(owner_user_id=skill.created_by,
                     actor_user_id=actor_user_id, what="共享技能",
                     exc_factory=PermissionDeniedError)
    return skill


def skill_detail(session: Session, *, actor_user_id: str,
                 skill_id: str) -> dict:
    """仓库技能详情（P08-07）：作者/简介/推荐指针 + 可见版本清单 +
    本人当前安装（P08-09 升级入口）。"""
    skill = _get_visible_skill(
        session, actor_user_id=actor_user_id, skill_id=skill_id)
    versions = sorted(_visible_versions(skill, actor_user_id),
                      key=lambda v: v.version_no, reverse=True)
    names = _user_names(session, {skill.created_by}
                        | {v.uploaded_by for v in versions})
    return {
        "repository_skill_id": skill.id,
        "name": skill.name,
        "summary": skill.summary,
        "author_name": names.get(skill.created_by),
        "recommended_version_id": skill.recommended_version_id,
        "versions": [_browse_version_payload(v, names) for v in versions],
        "my_installation": _my_installation(
            session, actor_user_id=actor_user_id, skill=skill),
    }


def version_detail(session: Session, *, actor_user_id: str,
                   version_id: str) -> dict:
    """仓库版本详情（P08-07）：输入 Schema、依赖、示例与文件清单——
    安装前的兼容检查数据源（P08-08）。他人未发布/草稿/废弃版本 403。"""
    version = storage.get_version(session, version_id)
    if version.status != "published" and version.uploaded_by != actor_user_id:
        raise PermissionDeniedError("只能读取已发布的共享版本")
    skill = storage.get_skill(session, version.repository_skill_id)
    files = storage.version_files(session, version.id)
    workflow = _workflow_of(files)
    examples = None
    if "examples.json" in files:
        try:
            examples = json.loads(files["examples.json"])
        except json.JSONDecodeError:
            examples = None
    payload = _browse_version_payload(version, _user_names(
        session, {version.uploaded_by, skill.created_by}))
    payload.update({
        "repository_skill_id": skill.id,
        "repository_skill_name": skill.name,
        "is_recommended": skill.recommended_version_id == version.id,
        "inputs_schema": workflow.get("inputs_schema"),
        "dependencies": workflow.get("dependencies", []),
        "examples": examples,
        "nodes": [{"id": n.get("id"), "type": n.get("type")}
                  for n in workflow.get("nodes", [])
                  if isinstance(n, dict)],
        "files": [{"path": p, "bytes": len(c.encode("utf-8"))}
                  for p, c in sorted(files.items())],
    })
    return payload


# ---------------------------------------------------------------- 下载/兼容/安装


def _require_readable_version(session: Session, *, actor_user_id: str,
                              version_id: str) -> models.RepositoryVersion:
    """下载/兼容检查/安装共用的可见性闸门：已发布或本人上传。"""
    version = storage.get_version(session, version_id)
    if version.status != "published" and version.uploaded_by != actor_user_id:
        raise PermissionDeniedError("只能读取已发布的共享版本")
    return version


def download_version(session: Session, *, actor_user_id: str,
                     version_id: str) -> dict:
    """指定版本下载（P08-08）：允许文件全集 + 内容哈希（完整性核对用）。"""
    version = _require_readable_version(
        session, actor_user_id=actor_user_id, version_id=version_id)
    skill = storage.get_skill(session, version.repository_skill_id)
    return {
        "repository_skill_id": skill.id,
        "repository_skill_name": skill.name,
        "version_id": version.id,
        "version_no": version.version_no,
        "display_version": version.display_version,
        "content_hash": version.content_hash,
        "files": storage.version_files(session, version.id),
    }


def compatibility_report(session: Session, *, actor_user_id: str,
                         version_id: str) -> dict:
    """安装前兼容检查（P08-08）：以当前平台工具契约重校验版本流程——
    上传时的校验通过不代表今天仍兼容（契约可能演进）。"""
    from app.modules.runtime.workflow_validation import validate_workflow
    from app.modules.skills import contracts as skill_contracts

    version = _require_readable_version(
        session, actor_user_id=actor_user_id, version_id=version_id)
    files = storage.version_files(session, version.id)
    workflow = _workflow_of(files)
    issues = validate_workflow(
        workflow, tool_contracts=skill_contracts.tool_contracts())
    return {
        "version_id": version.id,
        "compatible": not issues,
        "issues": [
            {"code": i.code, "node_id": i.node_id,
             "config_path": i.config_path, "reason": i.reason}
            for i in issues],
        "dependencies": workflow.get("dependencies", []),
        "protocol_version": version.protocol_version,
    }


class InstallRejected(ConflictError):
    """安装被拒（版本不可安装或与已有安装冲突）。"""


def _active_installations(session: Session, *, user_id: str,
                          repository_skill_id: str) -> list[models.Installation]:
    """该共享技能的生效安装（副本仍在）；副本已删的旧安装顺带标 removed。"""
    active: list[models.Installation] = []
    for installation in storage.list_installations(
            session, user_id=user_id, repository_skill_id=repository_skill_id):
        if installation.status != "installed":
            continue
        if installation.skill_id is None or session.get(
                skill_models.Skill, installation.skill_id) is None:
            storage.mark_installation_removed(session, installation.id)
            continue
        active.append(installation)
    return active


def _credential_blocked(version) -> bool:
    """版本是否命中凭据类筛查（P18/F1：停止新安装/升级）。"""
    flags = json.loads(version.scan_flags) if version.scan_flags else []
    return bool(screening.credential_findings(flags))


def annotate_credential_risk(session: Session, entries: list[dict]) -> list[dict]:
    """给技能清单条目补 repository_credential_risk（P18/F1）。

    已安装副本不删除、不静默改写，只向用户暴露来源版本命中筛查的风险。
    放在 repository 侧供 API 层组合调用——skills 模块保持与仓库解耦
    （结构性保证：保存/执行路径没有 repository 依赖）。
    """
    source_ids = {e["source_repository_version_id"] for e in entries
                  if e.get("source_repository_version_id")}
    blocked_sources: set[str] = set()
    if source_ids:
        for version in session.execute(
            select(models.RepositoryVersion)
            .where(models.RepositoryVersion.id.in_(source_ids))
        ).scalars():
            if _credential_blocked(version):
                blocked_sources.add(version.id)
    for entry in entries:
        entry["repository_credential_risk"] = (
            entry.get("source_repository_version_id") in blocked_sources)
    return entries


def install_version(session: Session, *, actor_user_id: str,
                    version_id: str) -> dict:
    """安装已发布版本为个人副本（P08-08）：

    - 副本=个人技能（修订 1 + 同内容草稿，与复制修改同语义），来源指针
      skills.source_repository_version_id 指向共享版本——来源与内容哈希
      可追踪（副本修订哈希=共享版本哈希，同一文件集同一算法）；
    - 安装事实行固定版本与哈希；升级语义在 P08-09（存在其它版本安装时
      指引走升级，不静默替换）；
    - 安装不增加业务权限：只创建个人技能，不动用户授权（数据访问仍按
      运行时授权复查）；
    - P18/F1：复扫命中凭据类发现的版本停止新安装（既有副本保留并提示
      风险，见 skills 清单的 repository_credential_risk）。
    """
    version = storage.get_version(session, version_id)
    skill = storage.get_skill(session, version.repository_skill_id)
    if version.status != "published":
        raise InstallRejected("只能安装已发布版本")
    if _credential_blocked(version):
        raise InstallRejected(
            "该版本命中疑似凭据检查，已停止新安装（详见版本筛查标记）")
    active = _active_installations(
        session, user_id=actor_user_id, repository_skill_id=skill.id)
    if any(i.repository_version_id == version.id for i in active):
        raise InstallRejected("已安装该版本（副本在「我的技能」中）")
    if active:
        raise InstallRejected(
            "已安装该技能的其它版本，请对目标版本使用升级更换")

    files = storage.version_files(session, version.id)
    name = skill.name
    taken = session.execute(
        select(skill_models.Skill.id).where(
            skill_models.Skill.owner_user_id == actor_user_id,
            skill_models.Skill.name == name)).scalar_one_or_none()
    if taken is not None:
        name = f"{skill.name} 共享副本"
        taken = session.execute(
            select(skill_models.Skill.id).where(
                skill_models.Skill.owner_user_id == actor_user_id,
                skill_models.Skill.name == name)).scalar_one_or_none()
        if taken is not None:
            raise InstallRejected("同名个人技能已存在，请先改名或删除后安装")
    copy, revision = skill_storage.create_skill(
        session, owner_user_id=actor_user_id, name=name, files=files,
        source_repository_version_id=version.id)
    # 同内容草稿起步：与「复制修改」同语义（对话修改/试运行可用）
    from app.modules.skills import crud as skill_crud
    skill_crud.save_draft(session, actor_user_id=actor_user_id,
                          skill_id=copy.id, files=files)
    installation = storage.record_installation(
        session, user_id=actor_user_id, version=version, skill_id=copy.id)
    return {
        "skill_id": copy.id,
        "name": copy.name,
        "revision_no": revision.revision_no,
        "installation_id": installation.id,
        "repository_skill_id": skill.id,
        "version_id": version.id,
        "version_no": version.version_no,
        "content_hash": version.content_hash,
    }


class UpgradeRejected(ConflictError):
    """升级被拒（无已有安装或目标版本不可升级）。"""


def upgrade_version(session: Session, *, actor_user_id: str,
                    version_id: str) -> dict:
    """把已有安装升级到目标已发布版本（P08-09，用户主动选择）：

    - 前提：已安装同一共享技能的其它版本（无安装指引先安装；同版本
      提示已是当前版本）；
    - 目标必须 published——废弃版本阻止新安装/升级（已有副本与安装
      历史不受废弃影响，照常保留）；
    - 升级=在**同一份个人副本**上追加新修订（不可变修订，旧修订保留）
      并移动当前指针：旧运行和等待中的问题使用运行自带的文件快照，
      不受升级影响；新运行使用新修订；
    - 副本草稿刷新为新版本内容（与安装同语义；要自定内容请用复制
      修改另存个人技能）；来源指针改指新版本，内容哈希随之可追踪；
    - 安装事实行追加新行（installed），旧行标 superseded——历史可查。
    """
    version = storage.get_version(session, version_id)
    skill = storage.get_skill(session, version.repository_skill_id)
    if version.status != "published":
        raise UpgradeRejected("只能升级到已发布版本（废弃版本不可安装）")
    if _credential_blocked(version):  # P18/F1：与安装同口径停止升级
        raise UpgradeRejected(
            "目标版本命中疑似凭据检查，已停止升级（详见版本筛查标记）")
    active = _active_installations(
        session, user_id=actor_user_id, repository_skill_id=skill.id)
    if not active:
        raise UpgradeRejected("尚未安装该技能，请先安装")
    if any(i.repository_version_id == version.id for i in active):
        raise UpgradeRejected("已是当前安装版本")
    current = active[0]
    copy = session.get(skill_models.Skill, current.skill_id)

    files = storage.version_files(session, version.id)
    revision = skill_storage.save_revision(
        session, actor_user_id=actor_user_id, skill_id=copy.id, files=files,
        display_version=f"共享 {version.display_version}")
    # 草稿同步为新版本内容：副本跟随共享版本（自定内容走复制修改）
    from app.modules.skills import crud as skill_crud
    skill_crud.save_draft(session, actor_user_id=actor_user_id,
                          skill_id=copy.id, files=files)
    copy.source_repository_version_id = version.id
    for stale in active:
        storage.mark_installation_superseded(session, stale.id)
    installation = storage.record_installation(
        session, user_id=actor_user_id, version=version, skill_id=copy.id)
    return {
        "skill_id": copy.id,
        "name": copy.name,
        "revision_no": revision.revision_no,
        "installation_id": installation.id,
        "repository_skill_id": skill.id,
        "version_id": version.id,
        "version_no": version.version_no,
        "content_hash": version.content_hash,
        "previous_version_id": current.repository_version_id,
        "previous_content_hash": current.content_hash,
    }


# ---------------------------------------------------------------- 管理端视图


_STATUS_NOTE_LINE = re.compile(
    r"^\[(\d{4}-\d{2}-\d{2} \d{2}:\d{2})\]\[(\w+)\]\s*(.*)$")


def _status_history(note: str | None) -> list[dict]:
    """status_note 追加行（P08-05 格式 [时间][目标状态] 原因）解析为
    结构化处理记录（P09-05）；无法解析的行原样保留 note 字段。"""
    if not note:
        return []
    history: list[dict] = []
    for line in note.splitlines():
        text = line.strip()
        if not text:
            continue
        match = _STATUS_NOTE_LINE.match(text)
        if match:
            history.append(
                {"at": match.group(1), "to_status": match.group(2),
                 "note": match.group(3).strip()})
        else:
            history.append({"at": None, "to_status": None, "note": text})
    return history


def _user_names(session, user_ids: set[str]) -> dict[str, str]:
    if not user_ids:
        return {}
    rows = session.execute(
        select(identity_models.User.id, identity_models.User.display_name)
        .where(identity_models.User.id.in_(user_ids))).all()
    return {uid: name for uid, name in rows}


def _version_payload(version: models.RepositoryVersion,
                     names: dict[str, str]) -> dict:
    return {
        "version_id": version.id,
        "version_no": version.version_no,
        "display_version": version.display_version,
        "status": version.status,
        "status_note": version.status_note,
        # 处理记录（P09-05）：逐条流转（时间/目标状态/原因），前端不再自行解析
        "status_history": _status_history(version.status_note),
        "content_hash": version.content_hash,
        "protocol_version": version.protocol_version,
        "workflow_id": version.workflow_id,
        "file_count": version.file_count,
        "total_bytes": version.total_bytes,
        "uploaded_by": version.uploaded_by,
        "uploaded_by_name": names.get(version.uploaded_by),
        "scan_flags": (json.loads(version.scan_flags)
                       if version.scan_flags else []),
        # P18/F1：凭据类命中标记（前端据此提示风险/阻断入口）
        "credential_blocked": _credential_blocked(version),
        "created_at": version.created_at.isoformat(),
    }


def admin_list_skills(session: Session) -> list[dict]:
    """管理端共享技能清单：技能 + 全部版本（校验/发布/废弃/推荐的数据源）。

    全量视图——含未发布/草稿/废弃版本与筛查标记（普通用户视图在 P08-07
    另行过滤）。
    """
    skills = list(session.execute(
        select(models.RepositorySkill)
        .order_by(models.RepositorySkill.created_at.desc())).scalars())
    if not skills:
        return []
    versions = list(session.execute(
        select(models.RepositoryVersion)
        .where(models.RepositoryVersion.repository_skill_id.in_(
            [s.id for s in skills]))
        .order_by(models.RepositoryVersion.version_no.desc())).scalars())
    names = _user_names(session, (
        {s.created_by for s in skills} | {v.uploaded_by for v in versions}))
    by_skill: dict[str, list[models.RepositoryVersion]] = {}
    for version in versions:
        by_skill.setdefault(version.repository_skill_id, []).append(version)
    return [{
        "repository_skill_id": skill.id,
        "name": skill.name,
        "summary": skill.summary,
        "created_by": skill.created_by,
        "created_by_name": names.get(skill.created_by),
        "recommended_version_id": skill.recommended_version_id,
        "created_at": skill.created_at.isoformat(),
        "versions": [_version_payload(v, names)
                     for v in by_skill.get(skill.id, [])],
    } for skill in skills]


def admin_version_detail(session: Session, *, version_id: str) -> dict:
    """管理端版本详情：元数据 + 状态流转记录 + 筛查标记 + 文件清单。"""
    version = storage.get_version(session, version_id)
    skill = storage.get_skill(session, version.repository_skill_id)
    names = _user_names(session, {version.uploaded_by, skill.created_by})
    payload = _version_payload(version, names)
    payload["repository_skill_id"] = skill.id
    payload["repository_skill_name"] = skill.name
    payload["is_recommended"] = skill.recommended_version_id == version.id
    payload["files"] = [
        {"path": row.path, "bytes": row.bytes}
        for row in session.execute(
            select(models.RepositoryFile.path, models.RepositoryFile.bytes)
            .where(models.RepositoryFile.version_id == version.id)
            .order_by(models.RepositoryFile.path)).all()]
    return payload


def admin_read_version_file(session: Session, *, version_id: str,
                            path: str) -> str:
    """管理端读取版本内单个文件（校验用：说明/配置/示例同权）。

    白名单外路径与不存在路径同样 404，不提供探测通道（与个人技能读取
    同语义）。
    """
    storage.get_version(session, version_id)  # 404 校验
    try:
        normalized = skill_storage.check_path(path)
    except skill_storage.SkillFileRejected:
        raise NotFoundError("文件不存在") from None
    content = session.execute(
        select(models.RepositoryFile.content)
        .where(models.RepositoryFile.version_id == version_id,
               models.RepositoryFile.path == normalized)
    ).scalar_one_or_none()
    if content is None:
        raise NotFoundError("文件不存在")
    return content
