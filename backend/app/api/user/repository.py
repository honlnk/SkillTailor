"""用户端共享仓库路由（P08-02 上传入口；P08-07 浏览搜索/详情/版本视图）。

上传与浏览和页面/工具共用同一 repository 服务（P08-10 工具接入后同源）。
"""

from __future__ import annotations

import json

from fastapi import APIRouter, Depends, Query

from app.infrastructure.db import session_scope
from app.infrastructure.errors import ValidationAppError
from app.infrastructure.security import require_user_session
from app.modules.identity import models
from app.modules.repository import service

router = APIRouter()


@router.get("/repository/skills")
async def browse_repository(
    q: str | None = Query(None, description="名称/简介搜索词"),
    user: models.User = Depends(require_user_session),
) -> dict:
    """仓库搜索（P08-07）：只列对本人有可见版本的技能；版本仅已发布
    或本人上传（他人未发布不可读）。"""
    with session_scope() as session:
        return {"skills": service.browse_skills(
            session, actor_user_id=user.id, q=q)}


@router.get("/repository/skills/{skill_id}")
async def repository_skill_detail(
    skill_id: str,
    user: models.User = Depends(require_user_session),
) -> dict:
    """共享技能详情：作者/简介/推荐指针 + 可见版本清单。"""
    with session_scope() as session:
        return service.skill_detail(
            session, actor_user_id=user.id, skill_id=skill_id)


@router.get("/repository/versions/{version_id}")
async def repository_version_detail(
    version_id: str,
    user: models.User = Depends(require_user_session),
) -> dict:
    """共享版本详情：输入 Schema、依赖、示例与文件清单（安装前兼容
    检查数据源，P08-08 安装接续）。他人未发布版本 403。"""
    with session_scope() as session:
        return service.version_detail(
            session, actor_user_id=user.id, version_id=version_id)


@router.get("/repository/versions/{version_id}/download")
async def download_repository_version(
    version_id: str,
    user: models.User = Depends(require_user_session),
) -> dict:
    """指定版本下载（P08-08）：允许文件全集 + 内容哈希（完整性核对）。"""
    with session_scope() as session:
        return service.download_version(
            session, actor_user_id=user.id, version_id=version_id)


@router.get("/repository/versions/{version_id}/compatibility")
async def repository_version_compatibility(
    version_id: str,
    user: models.User = Depends(require_user_session),
) -> dict:
    """安装前兼容检查（P08-08）：以当前工具契约重校验流程与依赖。"""
    with session_scope() as session:
        return service.compatibility_report(
            session, actor_user_id=user.id, version_id=version_id)


@router.post("/repository/versions/{version_id}/install")
async def install_repository_version(
    version_id: str,
    user: models.User = Depends(require_user_session),
) -> dict:
    """安装已发布版本为个人副本（P08-08）：来源指针与内容哈希可追踪、
    安装事实行落库；安装不增加业务权限。已装其它版本时指引走升级。"""
    with session_scope() as session:
        return service.install_version(
            session, actor_user_id=user.id, version_id=version_id)


@router.post("/repository/versions/{version_id}/upgrade")
async def upgrade_repository_version(
    version_id: str,
    user: models.User = Depends(require_user_session),
) -> dict:
    """升级已有安装到目标已发布版本（P08-09，用户主动选择）：同一份个人
    副本追加新修订并移动当前指针——旧运行和等待中的问题用自带快照不受
    影响，新运行用新修订；旧安装事实行标 superseded（历史可查）。废弃
    版本阻止升级；未安装指引先安装。"""
    with session_scope() as session:
        return service.upgrade_version(
            session, actor_user_id=user.id, version_id=version_id)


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
