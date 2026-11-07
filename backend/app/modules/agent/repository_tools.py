"""P08-10 仓库三工具：browse_skill_repository / install_skill / upload_skill。

页面操作与对话工具共用同一 repository 服务（与 skill_tools 同模式）：
- browse_skill_repository：只读——搜索/技能详情/版本详情/兼容检查/下载，
  可见性闸门与页面同源（已发布或本人上传，他人未发布 permission_denied
  结构化回填）；
- install_skill：安装/升级已发布版本（install_version/upgrade_version 同一
  实现——副本即个人技能、升级=同一副本追加修订）；冲突与守卫错误结构化
  回填给模型，据此指引用户，不臆造成功；
- upload_skill：把本人明确选定的个人修订单独上传为共享版本。confirm_share
  必须显式 true（缺省拒绝——缺省不能是共享，P08-02）；绑定 skill_id +
  revision_id + display_version 与「新建共享技能名或已有共享技能 ID」二选一；
  技能说明文本不授予共享意图，版本插入即 pending，发布由管理员流转。

场景限制（计划 2.3 节）：三工具仅对话 Agent 可用，固定流程 tool 节点不可
声明——skills.contracts.tool_contracts 只注册 query_database/ask_user，
校验器对其余工具名一律拒绝；因此 run_workflow 也不可能在子技能流程里
递归调用安装/上传。

执行器每调用独立短事务（成功 commit / AppError rollback）。无 interrupt，
但同批 ask_user/子运行 interrupt 会整节点重放批内工具：record_run_id 传入
时安装/升级/上传经调用结果记录按（运行, 调用 ID）收敛重放（F3/问题 13），
不传时与页面共用路径等价。AppError（归属/不存在/冲突/校验拒绝）统一转
结构化错误结果回填，循环继续。
"""

from __future__ import annotations

import json

from app.infrastructure.db import get_session_factory
from app.infrastructure.errors import AppError
from app.modules.agent.loop import ToolExecutor
from app.modules.tools.authorization import ActorScope

BROWSE_TOOL = "browse_skill_repository"
INSTALL_TOOL = "install_skill"
UPLOAD_TOOL = "upload_skill"

INVALID_ARGUMENTS = "invalid_arguments"
MISSING_SHARE_INTENT = "missing_share_intent"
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
                "调用）。必须显式传 confirm_share=true——没有用户的明确共享"
                "意图就调用会被拒绝；保存/试运行/修改技能都不会触发上传。"
                "必须绑定明确选定的修订（revision_id，来自 manage_workflows "
                "的 list_revisions/summary）与共享版本号；新建共享技能传 "
                "name（全局唯一），向本人已有的共享技能续传传 "
                "repository_skill_id。版本插入即待验证，发布由管理员完成。"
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
                    "confirm_share": {
                        "type": "boolean",
                        "description": "必须为 true：用户明确要求共享时才设置",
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
                "required": [
                    "skill_id", "revision_id", "display_version", "confirm_share"],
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
        result = execute_recorded_write(record_run_id, name, arguments, call_id,
                                        dispatch)
    except ToolCallConflict as exc:
        return _out({"error": "tool_call_conflict", "message": str(exc)})
    except AppError as exc:
        return _out({"error": exc.code, "message": exc.message})
    return _out(result)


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


def make_upload_skill_executor(
    actor: ActorScope, *, record_run_id: str | None = None,
) -> ToolExecutor:
    """upload_skill 执行器：明确共享意图闸门在服务之前先行拒绝。

    confirm_share 非 true 直接 missing_share_intent（不进服务层）——
    模型不能在用户没有明确共享意图时凭技能说明文本发起上传（P08-02）。
    record_run_id 传入时经调用结果记录收敛重放（F3/问题 13）：续传重放
    绝不产生第二个共享版本，参数不一致关闭式冲突。
    """

    def executor(name: str, arguments: str, call_id: str = "") -> str:
        from app.modules.repository import service

        args, error = _parse_args(arguments)
        if error is not None:
            return _out({"error": INVALID_ARGUMENTS, "detail": "参数必须是对象"})
        if args.get("confirm_share") is not True:
            return _out({
                "error": MISSING_SHARE_INTENT,
                "message": ("缺少明确的共享意图：只有用户明确提出共享时才调用"
                            "本工具，并显式传 confirm_share=true。保存、试运行"
                            "与修改技能都不会触发上传。"),
            })
        skill_id = _require_str(args, "skill_id")
        revision_id = _require_str(args, "revision_id")
        display_version = _require_str(args, "display_version")
        if not (skill_id and revision_id and display_version):
            return _out({"error": INVALID_ARGUMENTS,
                         "detail": "缺少 skill_id/revision_id/display_version"})

        def dispatch(session):
            version = service.upload_from_revision(
                session, actor_user_id=actor.user, skill_id=skill_id,
                revision_id=revision_id, display_version=display_version,
                confirm_share=True,
                name=_require_str(args, "name") or None,
                repository_skill_id=_require_str(args, "repository_skill_id") or None,
                summary=_require_str(args, "summary") or None)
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
                "scan_flags": flags,
            }

        return _run_recorded(actor, record_run_id, name, arguments, call_id, dispatch)

    return executor
