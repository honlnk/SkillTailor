"""用户端技能路由（P07-03..07）：对话技能成果展示 + 我的技能页面。

与 manage_workflows 工具共用同一 skills 服务（crud/storage/inspection），
归属过滤在服务层（ensure_owned）——他人技能 permission_denied（403）、不存在
的技能 404，与工具路径同一语义。写路径与工具同源：保存修订/发起运行
（P07-05/06）、改名/启停/删除/复制（P07-07）。P07-04 增补：草稿来源的
流程/文件视图（制作中盯草稿）、运行列表（执行路径对照）与内容差异
（业务摘要 + 文件差异）。
"""

from __future__ import annotations

from fastapi import APIRouter, Depends, Query

from app.infrastructure.db import session_scope
from app.infrastructure.errors import ValidationAppError
from app.infrastructure.security import require_user_session
from app.modules.identity import models
from app.modules.skills import crud, inspection, runner, storage
from app.modules.skills import models as models_skill

router = APIRouter()


@router.get("/skills")
async def list_skills(
    user: models.User = Depends(require_user_session),
) -> dict:
    """本人技能清单（名称/状态/草稿标记/当前修订摘要）。

    共享副本带 repository_credential_risk：来源版本命中凭据筛查时提示
    风险（P18/F1，已安装副本保留不删除）。
    """
    with session_scope() as session:
        entries = crud.list_skills(session, actor_user_id=user.id)
        from app.modules.repository import service as repo_service

        return {"skills": repo_service.annotate_credential_risk(session, entries)}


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


@router.get("/skills/{skill_id}/runs/{run_id}")
async def skill_run_detail(
    skill_id: str,
    run_id: str,
    user: models.User = Depends(require_user_session),
) -> dict:
    """运行详情（P07-05 试运行结果）：摘要 + 输入/输出/错误 + 步骤明细；
    归属校验在服务层（非本人或不属于该技能统一 404）。"""
    with session_scope() as session:
        return inspection.skill_run_detail(
            session, actor_user_id=user.id, skill_id=skill_id, run_id=run_id)


@router.post("/skills/{skill_id}/runs", status_code=202)
async def create_skill_run(
    skill_id: str,
    body: dict,
    user: models.User = Depends(require_user_session),
) -> dict:
    """页面发起技能运行（P07-05 试运行入口）：与对话 run_workflow 工具同一
    create_skill_run 服务（同校验/同快照锁定/同 Worker 执行）；trial 有草稿
    固定草稿快照，不改已保存修订。页面路径无对话上下文：含 ask_user 节点的
    流程拒绝创建（等待回答无提交通道，请在对话中运行——P07-08 运行详情页
    再补答案通道）；拒绝在事务内回滚运行与任务行，不产生孤儿。"""
    inputs = body.get("inputs")
    mode = body.get("mode", "trial")
    if not isinstance(inputs, dict):
        raise runner.SkillRunRejected("inputs 必须是对象")
    with session_scope() as session:
        run = runner.create_skill_run(
            session, actor_user_id=user.id, skill_id=skill_id,
            inputs=inputs, mode=mode)
        nodes = ((run.skill_snapshot or {}).get("workflow") or {}).get("nodes", [])
        if any(isinstance(n, dict) and n.get("type") == "ask_user" for n in nodes):
            raise runner.SkillRunRejected("流程包含用户交互节点，请在对话中运行")
        snapshot = run.skill_snapshot or {}
        return {
            "run_id": run.id,
            "status": run.status,
            "mode": run.mode,
            "source": snapshot.get("source"),
            "revision_no": snapshot.get("revision_no"),
        }


@router.post("/skills/{skill_id}/revisions")
async def save_revision(
    skill_id: str,
    body: dict,
    user: models.User = Depends(require_user_session),
) -> dict:
    """保存草稿为新个人修订（P07-06）：与对话 save_revision 工具同一
    crud.save_revision_from_draft 服务——必过统一校验（真实工具契约全图
    校验），通过即保存、清空草稿并移动当前指针，本人即可使用（无需上传
    或管理员发布）。校验未通过 400 app_error（问题清单在 message，节点内
    嵌），草稿保持原样，回对话继续修正；无草稿 404。"""
    display_version = body.get("display_version")
    if display_version is not None and not isinstance(display_version, str):
        raise ValidationAppError("display_version 必须是字符串")
    if isinstance(display_version, str):
        display_version = display_version.strip() or None
    with session_scope() as session:
        revision = crud.save_revision_from_draft(
            session, actor_user_id=user.id, skill_id=skill_id,
            display_version=display_version)
        return {
            "revision_id": revision.id,
            "revision_no": revision.revision_no,
            "display_version": revision.display_version,
        }


@router.patch("/skills/{skill_id}")
async def update_skill(
    skill_id: str,
    body: dict,
    user: models.User = Depends(require_user_session),
) -> dict:
    """改名 / 启停（P07-07 我的技能页面）：与对话 manage_workflows 工具
    同一 crud 服务。name（1~200 字符，同一所有者内唯一）与 status
    （enabled/disabled，幂等，只影响新运行）二选一或都传；启停/删除
    均不触碰历史运行（运行自带内容快照）。"""
    name = body.get("name")
    status = body.get("status")
    if name is not None and not isinstance(name, str):
        raise ValidationAppError("name 必须是字符串")
    if status is not None and status not in ("enabled", "disabled"):
        raise ValidationAppError("status 只允许 enabled/disabled")
    if name is None and status is None:
        raise ValidationAppError("name 与 status 至少提供一项")
    with session_scope() as session:
        if name is not None:
            crud.rename_skill(session, actor_user_id=user.id,
                              skill_id=skill_id, name=name)
        if status is not None:
            crud.set_skill_status(session, actor_user_id=user.id,
                                  skill_id=skill_id, status=status)
        skill = storage.get_owned_skill(
            session, actor_user_id=user.id, skill_id=skill_id)
        return {"skill_id": skill.id, "name": skill.name, "status": skill.status}


@router.delete("/skills/{skill_id}", status_code=200)
async def delete_skill(
    skill_id: str,
    user: models.User = Depends(require_user_session),
) -> dict:
    """删除本人技能（P07-07）：级联修订/文件/草稿；历史运行使用自身内容
    快照不受影响。与工具同一 crud.delete_skill 服务。"""
    with session_scope() as session:
        storage.get_owned_skill(session, actor_user_id=user.id,
                                skill_id=skill_id)
        crud.delete_skill(session, actor_user_id=user.id, skill_id=skill_id)
        return {"deleted": True}


@router.post("/skills/{skill_id}/copy")
async def copy_skill(
    skill_id: str,
    body: dict,
    user: models.User = Depends(require_user_session),
) -> dict:
    """复制修改（P07-07）：把该技能当前修订的文件集复制为本人新技能（从
    草稿起步——P07-08 仓库安装同语义；复制后在新技能上对话修改/试运行/
    保存修订）。新名缺省「原名 副本」，空白拒绝；同名冲突 409。"""
    name = body.get("name")
    if name is not None and not isinstance(name, str):
        raise ValidationAppError("name 必须是字符串")
    name = name.strip() if isinstance(name, str) else None
    with session_scope() as session:
        source = storage.get_owned_skill(
            session, actor_user_id=user.id, skill_id=skill_id)
        if not name:
            name = f"{source.name} 副本"
        rev = session.get(models_skill.SkillRevision,
                          source.current_revision_id) \
            if source.current_revision_id else None
        files = inspection.revision_files_for_copy(session, revision=rev)
        new_skill, _ = storage.create_skill(
            session, owner_user_id=user.id, name=name, files=files)
        # 复制目标从草稿起步：修订 1 = 复制内容，草稿 = 同内容——对话修改/
        # 试运行/保存修订都走已有通路（草稿上改，保存产生修订 2）
        crud.save_draft(session, actor_user_id=user.id,
                        skill_id=new_skill.id, files=files)
        return {"skill_id": new_skill.id, "name": new_skill.name,
                "revision_no": 1}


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
