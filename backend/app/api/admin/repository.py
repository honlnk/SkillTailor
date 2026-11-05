"""管理端共享仓库路由（P08-06）：版本校验、发布、废弃与推荐指针。

全部经管理台路由级会话守卫（require_admin_access：管理台用途会话 +
管理员角色；变更操作带来源白名单 CSRF 校验）。状态流转/推荐指针与
状态机服务同一实现（repository.storage），非法流转 409、不存在 404；
同一技能允许多版本同时发布（推荐是指针，不锁"最新"）。P09-07 起写
操作成败均落 admin_audit_log（操作者/动作/对象/结果）；版本侧流转
细节另由 status_note 追加记录（校验视图展示用）。
"""

from __future__ import annotations

from fastapi import APIRouter, Depends

from app.infrastructure.db import session_scope
from app.infrastructure.errors import AppError, ValidationAppError
from app.infrastructure.security import require_admin_session
from app.modules.audit import service as audit
from app.modules.identity import models
from app.modules.repository import models as repo_models
from app.modules.repository import service, storage

router = APIRouter()


@router.get("/repository/skills")
async def list_repository_skills(
    admin: models.User = Depends(require_admin_session),
) -> dict:
    """共享技能全量清单（含各版本状态/筛查标记/流转记录）。"""
    with session_scope() as session:
        return {"skills": service.admin_list_skills(session)}


@router.get("/repository/versions/{version_id}")
async def repository_version_detail(
    version_id: str,
    admin: models.User = Depends(require_admin_session),
) -> dict:
    """版本详情：元数据 + 状态记录 + 筛查标记 + 文件清单（校验入口）。"""
    with session_scope() as session:
        return service.admin_version_detail(session, version_id=version_id)


@router.get("/repository/versions/{version_id}/files/{file_path:path}")
async def repository_version_file(
    version_id: str,
    file_path: str,
    admin: models.User = Depends(require_admin_session),
) -> dict:
    """读取版本内单个文件内容（校验复核；白名单外与不存在同样 404）。"""
    with session_scope() as session:
        content = service.admin_read_version_file(
            session, version_id=version_id, path=file_path)
        return {"path": file_path, "content": content}


@router.post("/repository/versions/{version_id}/status")
async def set_repository_version_status(
    version_id: str,
    body: dict,
    admin: models.User = Depends(require_admin_session),
) -> dict:
    """版本状态流转：校验通过发布（pending→published）、验证不通过退回
    草稿（pending→draft，原因必填）、废弃（published→deprecated，推荐
    指针须先切换/清空）、重新提交验证（draft→pending）。非法流转 409。"""
    to_status = body.get("to_status")
    note = body.get("note")
    try:
        if to_status not in repo_models.VERSION_STATUSES:
            raise ValidationAppError(
                "to_status 只允许 published/draft/pending/deprecated")
        if note is not None and not isinstance(note, str):
            raise ValidationAppError("note 必须是字符串")
        with session_scope() as session:
            version = storage.set_version_status(
                session, version_id=version_id, to_status=to_status, note=note)
            skill = storage.get_skill(session, version.repository_skill_id)
            payload = {"version_id": version.id, "status": version.status,
                       "status_note": version.status_note}
            label = f"{skill.name} #{version.version_no}"
        audit.record(actor=admin, action="repository.version_status",
                     target_type="repository_version", target_id=version_id,
                     target_label=label, ok=True,
                     detail={"to_status": to_status, "note": note})
        return payload
    except AppError as exc:
        audit.record(actor=admin, action="repository.version_status",
                     target_type="repository_version", target_id=version_id,
                     ok=False, error=exc, detail={"to_status": to_status})
        raise


@router.post("/repository/skills/{skill_id}/recommended")
async def set_recommended(
    skill_id: str,
    body: dict,
    admin: models.User = Depends(require_admin_session),
) -> dict:
    """设置推荐版本指针：必须为该技能的已发布版本（多版本并存时显式点名）。"""
    version_id = body.get("version_id")
    try:
        if not isinstance(version_id, str) or not version_id:
            raise ValidationAppError("version_id 必须是非空字符串")
        with session_scope() as session:
            skill = storage.set_recommended_version(
                session, skill_id=skill_id, version_id=version_id)
            version = storage.get_version(session, skill.recommended_version_id)
            payload = {"repository_skill_id": skill.id,
                       "recommended_version_id": skill.recommended_version_id}
            label = f"{skill.name} #{version.version_no}"
            if version.display_version:
                label += f"（{version.display_version}）"
        audit.record(actor=admin, action="repository.recommended_set",
                     target_type="repository_skill", target_id=skill_id,
                     target_label=label, ok=True,
                     detail={"version_id": version.id})
        return payload
    except AppError as exc:
        audit.record(actor=admin, action="repository.recommended_set",
                     target_type="repository_skill", target_id=skill_id,
                     ok=False, error=exc, detail={"version_id": version_id})
        raise


@router.delete("/repository/skills/{skill_id}/recommended")
async def clear_recommended(
    skill_id: str,
    admin: models.User = Depends(require_admin_session),
) -> dict:
    """清空推荐指针（废弃当前推荐版本前的显式动作）。"""
    try:
        with session_scope() as session:
            skill = storage.clear_recommended_version(session, skill_id=skill_id)
            payload = {"repository_skill_id": skill.id,
                       "recommended_version_id": None}
        audit.record(actor=admin, action="repository.recommended_clear",
                     target_type="repository_skill", target_id=skill_id,
                     target_label=skill.name, ok=True)
        return payload
    except AppError as exc:
        audit.record(actor=admin, action="repository.recommended_clear",
                     target_type="repository_skill", target_id=skill_id,
                     ok=False, error=exc)
        raise
