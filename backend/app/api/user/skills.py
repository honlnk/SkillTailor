"""用户端技能读取路由（P07-03/04）：对话技能成果展示所需的只读面。

与 manage_workflows 工具共用同一 skills 服务（crud/storage/inspection），
归属过滤在服务层（ensure_owned）——他人技能 permission_denied（403）、不存在
的技能 404，与工具路径同一语义。写路径（启停/删除/改名）不走本路由：P07-07
「我的技能」页面再补，本阶段右侧工作区只读。P07-04 增补：草稿来源的流程/
文件视图（制作中盯草稿）、运行列表（执行路径对照）与内容差异（业务摘要 +
文件差异）。
"""

from __future__ import annotations

from fastapi import APIRouter, Depends, Query

from app.infrastructure.db import session_scope
from app.infrastructure.security import require_user_session
from app.modules.identity import models
from app.modules.skills import crud, inspection, storage

router = APIRouter()


@router.get("/skills")
async def list_skills(
    user: models.User = Depends(require_user_session),
) -> dict:
    """本人技能清单（名称/状态/草稿标记/当前修订摘要）。"""
    with session_scope() as session:
        return {"skills": crud.list_skills(session, actor_user_id=user.id)}


@router.get("/skills/{skill_id}")
async def skill_summary(
    skill_id: str,
    revision_id: str | None = None,
    user: models.User = Depends(require_user_session),
) -> dict:
    """技能摘要：元数据 + 文件清单（路径与大小，不含内容）。"""
    with session_scope() as session:
        return storage.skill_summary(
            session, actor_user_id=user.id, skill_id=skill_id,
            revision_id=revision_id)


@router.get("/skills/{skill_id}/revisions")
async def skill_revisions(
    skill_id: str,
    user: models.User = Depends(require_user_session),
) -> dict:
    """修订历史（修订号倒序，当前修订标记；不含文件内容）。"""
    with session_scope() as session:
        return {"revisions": crud.list_revisions(
            session, actor_user_id=user.id, skill_id=skill_id)}


@router.get("/skills/{skill_id}/workflow")
async def skill_workflow(
    skill_id: str,
    revision_id: str | None = None,
    source: str | None = Query(None, description="draft=草稿快照"),
    user: models.User = Depends(require_user_session),
) -> dict:
    """解析后的 workflow.json（流程预览数据源）；source=draft 读草稿。"""
    with session_scope() as session:
        if source == "draft":
            workflow = inspection.read_draft_workflow(
                session, actor_user_id=user.id, skill_id=skill_id)
        else:
            workflow = storage.read_workflow(
                session, actor_user_id=user.id, skill_id=skill_id,
                revision_id=revision_id)
        return {"workflow": workflow}


@router.get("/skills/{skill_id}/files/{file_path:path}")
async def skill_file(
    skill_id: str,
    file_path: str,
    revision_id: str | None = None,
    source: str | None = Query(None, description="draft=草稿快照"),
    user: models.User = Depends(require_user_session),
) -> dict:
    """读取单个包文件（说明 SKILL.md / 原始配置 workflow.json 等）。

    白名单外路径与不存在路径同样 404，不提供路径探测通道；
    source=draft 读草稿内容。
    """
    with session_scope() as session:
        if source == "draft":
            content = inspection.read_draft_file(
                session, actor_user_id=user.id, skill_id=skill_id,
                path=file_path)
        else:
            content = storage.read_file(
                session, actor_user_id=user.id, skill_id=skill_id,
                path=file_path, revision_id=revision_id)
        return {"path": file_path, "content": content}


@router.get("/skills/{skill_id}/runs")
async def skill_runs(
    skill_id: str,
    limit: int = Query(20, ge=1, le=50),
    user: models.User = Depends(require_user_session),
) -> dict:
    """本人该技能的运行列表（新在前）：状态/模式/版本/执行路径（P07-04
    流程预览的已执行路径对照；试运行经草稿快照关联）。"""
    with session_scope() as session:
        return {"runs": inspection.list_skill_runs(
            session, actor_user_id=user.id, skill_id=skill_id, limit=limit)}


@router.get("/skills/{skill_id}/diff")
async def skill_diff(
    skill_id: str,
    from_ref: str | None = Query(None, alias="from"),
    to_ref: str | None = Query(None, alias="to"),
    user: models.User = Depends(require_user_session),
) -> dict:
    """内容差异（P07-04 修改标签）：业务摘要 + 文件差异。from/to 取
    draft 或修订 ID；缺省为制作中视角（有草稿：当前修订→草稿；无草稿：
    前一修订→当前修订）。"""
    with session_scope() as session:
        return inspection.revision_diff(
            session, actor_user_id=user.id, skill_id=skill_id,
            from_ref=from_ref, to_ref=to_ref)
