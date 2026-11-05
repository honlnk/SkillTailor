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

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.infrastructure.errors import (
    NotFoundError,
    PermissionDeniedError,
    ValidationAppError,
)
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
