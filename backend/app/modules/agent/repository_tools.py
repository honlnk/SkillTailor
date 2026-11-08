"""P08-10 仓库三工具：browse_skill_repository / install_skill / upload_skill。

页面操作与对话工具共用同一 repository 服务（与 skill_tools 同模式）：
- browse_skill_repository：只读——搜索/技能详情/版本详情/兼容检查/下载，
  可见性闸门与页面同源（已发布或本人上传，他人未发布 permission_denied
  结构化回填）；
- install_skill：安装/升级已发布版本（install_version/upgrade_version 同一
  实现——副本即个人技能、升级=同一副本追加修订）；冲突与守卫错误结构化
  回填给模型，据此指引用户，不臆造成功；
- upload_skill（F4/问题 19 重设计）：模型布尔授权（confirm_share）已移除。
  工具只能发起共享——先按与页面同一规则预检（归属/修订/续传目标仅本人/
  名称唯一/内容筛查/内容哈希），合法请求才 interrupt 产生绑定完整共享
  快照的确认问题（kind=confirmation）；用户经答案接口同意（布尔 true）后
  才执行上传，执行期再次复查身份、修订归属与内容哈希。拒绝（false）
  返回「用户未共享」真实结果，零版本；取消运行同理。确认后的写动作经
  F3 调用结果记录防重放。

场景限制（计划 2.3 节）：三工具仅对话 Agent 可用，固定流程 tool 节点不可
声明——skills.contracts.tool_contracts 只注册 query_database/ask_user，
校验器对其余工具名一律拒绝；因此 run_workflow 也不可能在子技能流程里
递归调用安装/上传。

执行器每调用独立短事务（成功 commit / AppError rollback）。upload 的
interrupt 沿 ask_user 同一机制穿透；同批 interrupt 会整节点重放批内工具：
record_run_id 传入时安装/升级/上传经调用结果记录按（运行, 调用 ID）收敛
重放（F3/问题 13），不传时与页面共用路径等价。AppError（归属/不存在/
冲突/校验拒绝）统一转结构化错误结果回填，循环继续。
"""

from __future__ import annotations

import json

from langgraph.types import interrupt
from sqlalchemy import select

from app.infrastructure.db import get_session_factory
from app.infrastructure.errors import (
    AppError,
    ConflictError,
    NotFoundError,
    PermissionDeniedError,
)
from app.modules.agent.loop import ToolExecutor
from app.modules.agent.tools import await_question_answer
from app.modules.ownership import ensure_owned
from app.modules.tools.authorization import ActorScope

BROWSE_TOOL = "browse_skill_repository"
INSTALL_TOOL = "install_skill"
UPLOAD_TOOL = "upload_skill"

INVALID_ARGUMENTS = "invalid_arguments"
USER_DECLINED = "user_declined"
MISSING_VERSION_ID = "missing_version_id"

BROWSE_ACTIONS = (
    "search",          # 仓库搜索（名称/简介，可空关键词列全部可见技能）
    "skill_detail",    # 共享技能详情：作者/简介/推荐指针 + 可见版本清单
    "version_detail",  # 版本详情：输入 Schema/依赖/示例/节点/文件清单
    "compatibility",   # 安装前兼容检查（以当前工具契约重校验）
    "download",        # 允许文件全集 + 内容哈希
)

INSTALL_ACTIONS = (
    "install",         # 安装已发布版本为个人副本
    "upgrade",         # 升级已有安装到目标已发布版本（同一副本追加修订）
)


# ---------------------------------------------------------------- 工具 Schema


def _browse_tool_schema() -> dict:
    return {
        "type": "function",
        "function": {
            "name": BROWSE_TOOL,
            "description": (
                "浏览共享技能仓库（只读）：搜索技能、查看技能与版本详情、"
                "安装前兼容检查、下载指定版本文件。只返回对当前用户可见的"
                "版本（已发布或本人上传）；安装/升级用 install_skill 工具。"
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "action": {
                        "type": "string",
                        "enum": list(BROWSE_ACTIONS),
                        "description": "要执行的操作",
                    },
                    "q": {
                        "type": "string",
                        "description": "search 的关键词（匹配名称/简介；缺省列出全部）",
                    },
                    "repository_skill_id": {
                        "type": "string",
                        "description": "skill_detail 的共享技能 ID",
                    },
                    "version_id": {
                        "type": "string",
                        "description": "version_detail/compatibility/download 的版本 ID",
                    },
                },
                "required": ["action"],
                "additionalProperties": False,
            },
        },
    }


def _install_tool_schema() -> dict:
    return {
        "type": "function",
        "function": {
            "name": INSTALL_TOOL,
            "description": (
                "安装或升级共享技能：install 把已发布版本装为个人副本"
                "（来源与内容哈希可追踪，不增加业务权限）；upgrade 把已有"
                "安装切换到目标已发布版本（同一副本追加修订，旧运行继续用"
                "原快照，新运行用新版本）。安装前可先用 browse_skill_repository"
                "的 compatibility 检查兼容性；只能安装已发布版本。"
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "action": {
                        "type": "string",
                        "enum": list(INSTALL_ACTIONS),
                        "description": (
                            "install=首次安装；upgrade=切换到其它已发布版本"
                        ),
                    },
                    "version_id": {
                        "type": "string",
                        "description": "目标共享版本 ID（见 browse 的版本清单）",
                    },
                },
                "required": ["action", "version_id"],
                "additionalProperties": False,
            },
        },
    }


def _upload_tool_schema() -> dict:
    return {
        "type": "function",
        "function": {
            "name": UPLOAD_TOOL,
            "description": (
                "把本人的一个技能修订上传到共享仓库（用户明确提出共享时才"
                "调用）。本工具只发起共享确认：调用后会生成一个用户确认问题"
                "（含共享目标、选定修订、内容哈希），必须等用户在界面上明确"
                "同意后才执行上传——模型不能代替用户决定共享。保存/试运行/"
                "修改技能都不会触发上传。必须绑定明确选定的修订（revision_id，"
                "来自 manage_workflows 的 list_revisions/summary）与共享版本号；"
                "新建共享技能传 name（全局唯一），向本人已有的共享技能续传传 "
                "repository_skill_id。用户拒绝时返回「用户未共享」，不产生版本；"
                "版本插入即待验证，发布由管理员完成。"
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "skill_id": {"type": "string", "description": "本人技能 ID"},
                    "revision_id": {
                        "type": "string",
                        "description": "明确选定的个人修订 ID（不默认当前修订）",
                    },
                    "display_version": {
                        "type": "string",
                        "description": "共享版本号（≤32 字符，如 1.0.0）",
                    },
                    "name": {
                        "type": "string",
                        "description": "新建共享技能的名称（全局唯一）",
                    },
                    "repository_skill_id": {
                        "type": "string",
                        "description": "续传目标共享技能 ID（仅本人创建的）",
                    },
                    "summary": {
                        "type": "string",
                        "description": "共享技能简介（新建可选，缺省取 SKILL.md 首行）",
                    },
                },
                "required": ["skill_id", "revision_id", "display_version"],
                "additionalProperties": False,
            },
        },
    }


def build_repository_tool_schemas() -> list[dict]:
    """仓库类工具 Schema（由 build_tool_schemas 汇总进模型入口）。"""
    return [_browse_tool_schema(), _install_tool_schema(), _upload_tool_schema()]


# ---------------------------------------------------------------- 执行器


def _out(payload: dict) -> str:
    return json.dumps(payload, ensure_ascii=False)


def _parse_args(arguments: str) -> tuple[dict, str | None]:
    try:
        args = json.loads(arguments or "{}")
    except json.JSONDecodeError:
        return {}, INVALID_ARGUMENTS
    if not isinstance(args, dict):
        return {}, INVALID_ARGUMENTS
    return args, None


def _require_str(args: dict, key: str) -> str:
    return str(args.get(key) or "").strip()


def _run_service(actor: ActorScope, dispatch) -> str:
    """独立短事务执行服务调用；AppError 回滚并结构化回填（三工具共用）。"""
    session = get_session_factory()()
    try:
        result = dispatch(session)
        session.commit()
    except AppError as exc:
        session.rollback()
        return _out({"error": exc.code, "message": exc.message})
    finally:
        session.close()
    return _out(result)


def _run_recorded(actor: ActorScope, record_run_id: str | None,
                  name: str, arguments: str, call_id: str, dispatch) -> str:
    """带调用结果记录的写服务执行（F3/问题 13）；未接运行时退化为短事务直执行。"""
    if record_run_id is None or not call_id:
        return _run_service(actor, dispatch)
    from app.modules.agent.tool_idempotency import (
        ToolCallConflict,
        execute_recorded_write,
    )

    try:
        outcome = execute_recorded_write(record_run_id, name, arguments, call_id,
                                         dispatch)
    except ToolCallConflict as exc:
        return _out({"error": "tool_call_conflict", "message": str(exc)})
    except AppError as exc:
        return _out({"error": exc.code, "message": exc.message})
    return _out(outcome.result)


def make_browse_repository_executor(actor: ActorScope) -> ToolExecutor:
    """browse_skill_repository 执行器：只读，与页面共用 repository 服务。"""

    def executor(name: str, arguments: str, call_id: str = "") -> str:
        from app.modules.repository import service

        args, error = _parse_args(arguments)
        if error is not None:
            return _out({"error": error, "detail": "参数必须是对象"})
        action = args.get("action")
        if action not in BROWSE_ACTIONS:
            return _out({"error": "invalid_action",
                         "detail": "action 必须是 browse_skill_repository 支持的操作"})
        if action == "search":
            q = args.get("q")
            if q is not None and not isinstance(q, str):
                return _out({"error": INVALID_ARGUMENTS, "detail": "q 必须是字符串"})
            return _run_service(actor, lambda s: {"skills": service.browse_skills(
                s, actor_user_id=actor.user, q=q or None)})
        if action == "skill_detail":
            skill_id = _require_str(args, "repository_skill_id")
            if not skill_id:
                return _out({"error": INVALID_ARGUMENTS,
                             "detail": "缺少 repository_skill_id"})
            return _run_service(actor, lambda s: service.skill_detail(
                s, actor_user_id=actor.user, skill_id=skill_id))
        version_id = _require_str(args, "version_id")
        if not version_id:
            return _out({"error": INVALID_ARGUMENTS, "detail": "缺少 version_id"})
        if action == "version_detail":
            return _run_service(actor, lambda s: service.version_detail(
                s, actor_user_id=actor.user, version_id=version_id))
        if action == "compatibility":
            return _run_service(actor, lambda s: service.compatibility_report(
                s, actor_user_id=actor.user, version_id=version_id))
        return _run_service(actor, lambda s: service.download_version(
            s, actor_user_id=actor.user, version_id=version_id))

    return executor


def make_install_skill_executor(
    actor: ActorScope, *, record_run_id: str | None = None,
) -> ToolExecutor:
    """install_skill 执行器：安装/升级与页面共用同一实现。

    冲突（同版本/其它版本/未安装/pending/废弃）与归属错误都作为该调用的
    结构化结果回填——模型据 message 指引用户，不臆造成功。
    record_run_id 传入时经调用结果记录收敛重放（F3/问题 13）：同批
    interrupt 后的节点重放复用首次安装/升级结果，不把「已安装该版本」
    之类的第二次错误冒充首次结果。
    """

    def executor(name: str, arguments: str, call_id: str = "") -> str:
        from app.modules.repository import service

        args, error = _parse_args(arguments)
        if error is not None:
            return _out({"error": INVALID_ARGUMENTS, "detail": "参数必须是对象"})
        action = args.get("action")
        if action not in INSTALL_ACTIONS:
            return _out({"error": "invalid_action",
                         "detail": "action 必须是 install 或 upgrade"})
        version_id = _require_str(args, "version_id")
        if not version_id:
            return _out({"error": MISSING_VERSION_ID, "detail": "缺少 version_id"})
        if action == "install":
            dispatch = lambda s: service.install_version(  # noqa: E731
                s, actor_user_id=actor.user, version_id=version_id)
        else:
            dispatch = lambda s: service.upgrade_version(  # noqa: E731
                s, actor_user_id=actor.user, version_id=version_id)
        return _run_recorded(actor, record_run_id, name, arguments, call_id, dispatch)

    return executor


def _build_share_snapshot(user_id: str, *, skill_id: str, revision_id: str,
                          display_version: str, name: str | None,
                          repository_skill_id: str | None,
                          summary: str | None) -> tuple[dict | None, tuple | None]:
    """共享确认快照预检（F4/问题 19）：与页面同一规则，合法请求才生成确认。

    只读预检（独立短事务）：归属（本人技能 + 修订属该技能）、续传目标仅
    本人创建、新建名称全局唯一、文件集校验与内容筛查（凭据阻断在确认
    之前）。返回 ({"question", "params"}, None) 或 (None, (code, message))。
    params 绑定完整共享快照：执行期逐项复查，确认的内容 = 上传的内容。
    """
    from app.modules.repository import models as repo_models, screening
    from app.modules.repository import storage as repo_storage
    from app.modules.skills import inspection as skill_inspection
    from app.modules.skills import models as skill_models
    from app.modules.skills import storage as skill_storage

    # 与 upload_from_revision 同一参数规则（缺省不能是共享，P08-02）
    if not isinstance(revision_id, str) or not revision_id:
        return None, (INVALID_ARGUMENTS, "必须明确选定的个人修订（revision_id）")
    if not isinstance(display_version, str) or not display_version.strip():
        return None, (INVALID_ARGUMENTS, "必须提供共享版本号（display_version）")
    if len(display_version.strip()) > 32:
        return None, (INVALID_ARGUMENTS, "共享版本号超过 32 字符上限")
    if repository_skill_id is None and not (
            isinstance(name, str) and name.strip()):
        return None, (INVALID_ARGUMENTS,
                      "必须提供共享技能名（新建）或已有共享技能 ID（续传）")
    session = get_session_factory()()
    try:
        skill = skill_storage.get_owned_skill(
            session, actor_user_id=user_id, skill_id=skill_id)
        revision = session.execute(
            select(skill_models.SkillRevision).where(
                skill_models.SkillRevision.id == revision_id,
                skill_models.SkillRevision.skill_id == skill.id)
        ).scalar_one_or_none()
        if revision is None:
            raise NotFoundError("技能修订不存在")
        if repository_skill_id is not None:
            target = repo_storage.get_skill(session, repository_skill_id)
            ensure_owned(owner_user_id=target.created_by, actor_user_id=user_id,
                         what="共享技能", exc_factory=PermissionDeniedError)
            target_desc = f"续传到已有共享技能「{target.name}」"
        else:
            dup = session.execute(
                select(repo_models.RepositorySkill.id).where(
                    repo_models.RepositorySkill.name == name)
            ).scalar_one_or_none()
            if dup is not None:
                raise ConflictError(f"共享技能名已存在：{name}")
            target_desc = f"新建共享技能「{name}」"
        files = skill_inspection.revision_files_for_copy(session, revision=revision)
        info = skill_storage.validate_file_set(files)  # 内容哈希单一事实来源
        screening.screen_upload_files(files)  # 凭据阻断在确认之前（同页面规则）
        params = {
            "skill_id": skill.id, "skill_name": skill.name,
            "revision_id": revision.id, "revision_no": revision.revision_no,
            "display_version": display_version.strip(),
            "repository_skill_id": repository_skill_id,
            "repository_skill_name": (
                target.name if repository_skill_id is not None else None),
            "shared_name": name,
            "summary": summary,
            "content_hash": info.content_hash,
            "file_count": len(info.files), "total_bytes": info.total_bytes,
        }
        question = (
            f"确认把技能「{skill.name}」修订 {revision.revision_no}（"
            f"{len(info.files)} 个文件，内容指纹 {info.content_hash[:12]}…）"
            f"共享为版本 {display_version.strip()}？目标：{target_desc}。"
            "同意后将创建待验证共享版本，由管理员审核发布。")
        return {"question": question, "params": params}, None
    except AppError as exc:
        return None, (exc.code, exc.message)
    finally:
        session.close()


def _execute_confirmed_share(session, user_id: str, params: dict) -> dict:
    """确认后的上传执行（F4）：执行期复查身份、归属与内容哈希，再上传。

    复查项：当前身份可解析（停用/收回即拒）、技能归属本人、修订属该技能、
    重算内容哈希与确认快照一致（内容变化关闭式拒绝）。上传经
    upload_from_revision（confirm_share=True 来自用户确认，不是模型参数）。
    """
    from app.modules.repository import service
    from app.modules.skills import inspection as skill_inspection
    from app.modules.skills import models as skill_models
    from app.modules.skills import storage as skill_storage
    from app.modules.tools.authorization import get_actor_scope

    if get_actor_scope(user_id) is None:
        raise PermissionDeniedError("账号已停用或授权已收回，不能执行共享")
    skill = skill_storage.get_owned_skill(
        session, actor_user_id=user_id, skill_id=params["skill_id"])
    revision = session.execute(
        select(skill_models.SkillRevision).where(
            skill_models.SkillRevision.id == params["revision_id"],
            skill_models.SkillRevision.skill_id == skill.id)
    ).scalar_one_or_none()
    if revision is None:
        raise NotFoundError("技能修订不存在")
    files = skill_inspection.revision_files_for_copy(session, revision=revision)
    info = skill_storage.validate_file_set(files)
    if info.content_hash != params["content_hash"]:
        raise ConflictError("修订内容与确认时不一致，拒绝共享（请重新发起）")
    version = service.upload_from_revision(
        session, actor_user_id=user_id, skill_id=params["skill_id"],
        revision_id=params["revision_id"],
        display_version=params["display_version"], confirm_share=True,
        name=params.get("shared_name"),
        repository_skill_id=params.get("repository_skill_id"),
        summary=params.get("summary"))
    flags = json.loads(version.scan_flags) if version.scan_flags else []
    return {
        "shared": True,
        "repository_skill_id": version.repository_skill_id,
        "repository_skill_name": version.repository_skill.name,
        "version_id": version.id,
        "version_no": version.version_no,
        "display_version": version.display_version,
        "status": version.status,
        "content_hash": version.content_hash,
        "source_revision_id": version.source_revision_id,
        "scan_flags": flags,
    }


def make_upload_skill_executor(
    actor: ActorScope, *, record_run_id: str | None = None,
    question_id_for=None,
) -> ToolExecutor:
    """upload_skill 执行器（F4/问题 19）：模型只能发起，用户确认才执行。

    - 预检失败（归属/目标/版本规则/筛查）→ 结构化错误，不产生确认问题；
    - 合法请求 → interrupt 产生 kind=confirmation 确认问题（动作快照绑定
      完整共享参数与内容哈希；question_id_for 沿 F2/问题 11 标识机制）；
      确认答案以问题行为准（F4：同批多 interrupt 恢复值会错位，传输值
      不信任，见 agent.tools.await_question_answer）；
    - 用户同意（布尔 true）→ _execute_confirmed_share 复查后上传，经
      _run_recorded 调用结果记录防重放（F3/问题 13）；
    - 用户拒绝（false）→ {"shared": false, "reason": "user_declined"}
      零版本；取消运行时恢复永不发生，同理零版本。
    """

    def executor(name: str, arguments: str, call_id: str = "") -> str:
        args, error = _parse_args(arguments)
        if error is not None:
            return _out({"error": INVALID_ARGUMENTS, "detail": "参数必须是对象"})
        if "confirm_share" in args:
            # F4/问题 19 关闭式拒绝：模型布尔授权已移除——共享只能由用户
            # 经确认问题完成，带该参数的调用本身就是越权尝试
            return _out({
                "error": "model_cannot_confirm_share",
                "message": ("共享确认必须由用户完成：confirm_share 参数已移除，"
                            "本工具只发起用户确认，不能代替用户决定共享。"),
            })
        skill_id = _require_str(args, "skill_id")
        revision_id = _require_str(args, "revision_id")
        display_version = _require_str(args, "display_version")
        if not (skill_id and revision_id and display_version):
            return _out({"error": INVALID_ARGUMENTS,
                         "detail": "缺少 skill_id/revision_id/display_version"})
        if record_run_id is not None and call_id:
            # R2.1 重放先复用已提交结果：首次「新建共享」成功后崩溃，接管
            # 重放若先跑快照预检，会被同名共享的唯一冲突挡住，首次成功结果
            # 永远回不去。真正执行的身份/归属/内容哈希复查在确认后的
            # _execute_confirmed_share 内，不受快路径影响；并发首次执行的
            # 最终收敛仍由 execute_recorded_write 的唯一约束兜底。
            from app.modules.agent.tool_idempotency import (
                ToolCallConflict,
                reuse_recorded_result,
            )

            try:
                recorded = reuse_recorded_result(
                    record_run_id, name, arguments, call_id)
            except ToolCallConflict as exc:
                return _out({"error": "tool_call_conflict", "message": str(exc)})
            if recorded is not None:
                return _out(recorded)
        snapshot, err = _build_share_snapshot(
            actor.user, skill_id=skill_id, revision_id=revision_id,
            display_version=display_version,
            name=_require_str(args, "name") or None,
            repository_skill_id=_require_str(args, "repository_skill_id") or None,
            summary=_require_str(args, "summary") or None)
        if err is not None:
            return _out({"error": err[0], "message": err[1]})

        payload = {
            "question": snapshot["question"],
            "kind": "confirmation",
            "action": {"name": "share_skill", "params": snapshot["params"]},
            "response_schema": {"type": "boolean"},
            "choices": None,
        }
        if question_id_for is not None and call_id:
            payload["question_id"] = question_id_for(call_id)
        if payload.get("question_id"):
            # F4：确认答案以问题行为准——同批后跟其他 interrupt（提问等）
            # 时，恢复值会错位送到批内第一个 interrupt，传输值不可信
            answer = await_question_answer(payload, payload["question_id"])
        else:
            answer = interrupt(payload)  # 无标识（直连调用）：传输语义
        if answer is not True:
            return _out({"shared": False, "reason": USER_DECLINED,
                         "message": "用户未共享：用户拒绝了本次共享确认"})

        def dispatch(session):
            return _execute_confirmed_share(session, actor.user, snapshot["params"])

        return _run_recorded(actor, record_run_id, name, arguments, call_id, dispatch)

    return executor
