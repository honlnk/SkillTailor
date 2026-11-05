"""用户端共享仓库路由（P08-02 起上传入口；浏览/安装随 P08-07/08 增补）。

上传与页面/工具共用同一 repository 服务（P08-10 工具接入后同源）。
"""

from __future__ import annotations

import json

from fastapi import APIRouter, Depends

from app.infrastructure.db import session_scope
from app.infrastructure.errors import ValidationAppError
from app.infrastructure.security import require_user_session
from app.modules.identity import models
from app.modules.repository import service

router = APIRouter()


@router.post("/repository/upload")
async def upload_to_repository(
    body: dict,
    user: models.User = Depends(require_user_session),
) -> dict:
    """上传本人选定的个人修订为共享版本（P08-02）。

    请求体：skill_id、revision_id（明确选定，不默认当前修订）、
    display_version（共享版本号）、confirm_share=true（明确共享意图——
    保存/试运行不会触发上传，技能说明文本也不能自行授予意图）；新建共享
    技能给 name（全局唯一），续传给 repository_skill_id（仅该共享技能作者）。
    返回共享技能与版本标识；版本插入即 pending，发布由管理员流转。
    """
    skill_id = body.get("skill_id")
    revision_id = body.get("revision_id")
    display_version = body.get("display_version")
    confirm_share = body.get("confirm_share")
    name = body.get("name")
    repository_skill_id = body.get("repository_skill_id")
    summary = body.get("summary")
    if not isinstance(skill_id, str) or not skill_id:
        raise ValidationAppError("skill_id 必须是非空字符串")
    if not isinstance(revision_id, str):
        raise ValidationAppError("revision_id 必须是字符串")
    if display_version is not None and not isinstance(display_version, str):
        raise ValidationAppError("display_version 必须是字符串")
    if name is not None and not isinstance(name, str):
        raise ValidationAppError("name 必须是字符串")
    if summary is not None and not isinstance(summary, str):
        raise ValidationAppError("summary 必须是字符串")

    with session_scope() as session:
        version = service.upload_from_revision(
            session, actor_user_id=user.id, skill_id=skill_id,
            revision_id=revision_id, display_version=display_version,
            confirm_share=confirm_share, name=name,
            repository_skill_id=repository_skill_id, summary=summary)
        flags = json.loads(version.scan_flags) if version.scan_flags else []
        return {
            "repository_skill_id": version.repository_skill_id,
            "repository_skill_name": version.repository_skill.name,
            "version_id": version.id,
            "version_no": version.version_no,
            "display_version": version.display_version,
            "status": version.status,
            "content_hash": version.content_hash,
            "source_revision_id": version.source_revision_id,
            # 疑似业务数据标记（P08-03）：不阻断，管理员复核；凭据类已在上传
            # 时阻断，不会出现在这里
            "scan_flags": flags,
        }
