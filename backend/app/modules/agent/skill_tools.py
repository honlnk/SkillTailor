"""P07-01 技能管理工具：manage_workflows / validate_workflow 接入 Agent。

页面操作与对话工具共用同一 skills 服务（storage/crud），行为一致：
- validate_workflow：纯校验、零状态变更。把保存路径（validate_file_set）的
  文件集检查改为非快速失败，逐项收集为与统一校验器相同结构的 issue 列表
  （错误码/节点 ID/配置路径/原因/修正提示），模型据此修正；
- manage_workflows：本人技能的 列表/查看/读文件/读流程/新建/草稿/存修订/
  修订历史/改名/启停/删除。草稿只做文件限制，save_revision 必过全图校验
  （与页面保存同一入口）；已保存修订不可变，修改=存新修订。
  AppError 统一转为结构化错误结果回填给模型，循环继续。

执行器每调用独立短事务（成功 commit / AppError rollback）；无 interrupt，
不需要幂等键。技能循环的次数上限由 AgentLimits.max_tool_calls 兜底。
"""

from __future__ import annotations

import json

from app.infrastructure.db import get_session_factory
from app.infrastructure.errors import AppError
from app.modules.agent.loop import ToolExecutor
from app.modules.tools.authorization import ActorScope

MANAGE_TOOL = "manage_workflows"
VALIDATE_TOOL = "validate_workflow"

INVALID_ARGUMENTS = "invalid_arguments"

MAX_ISSUES = 20  # 单次校验返回的 issue 上限，超出截断并标记

MANAGE_ACTIONS = (
    "list",            # 本人技能清单（含当前修订摘要与草稿标记）
    "summary",         # 技能与修订元数据 + 文件清单（路径与大小）
    "read_file",       # 读取包内单个文件（SKILL.md / examples / references）
    "read_workflow",   # 读取并解析 workflow.json
    "create",          # 新建技能（必选文件 + 全图校验，返回首个修订 ID）
    "save_draft",      # 保存草稿（可变工作副本，仅文件限制，不产生修订）
    "discard_draft",   # 清空草稿（幂等）
    "save_revision",   # 草稿过全图校验后保存为新修订，返回修订 ID
    "list_revisions",  # 修订历史（不含文件内容）
    "rename",          # 修改展示名
    "set_status",      # 启停（enabled/disabled），只影响新运行
    "delete",          # 删除本人技能（级联修订/文件/草稿；历史运行用自身快照）
)


# ---------------------------------------------------------------- 工具 Schema


def _manage_tool_schema() -> dict:
    return {
        "type": "function",
        "function": {
            "name": MANAGE_TOOL,
            "description": (
                "管理当前用户自己的技能（固定流程）：列表、查看、新建、修改、"
                "删除、启停。修改已有技能的流程是 save_draft（草稿不校验流程图）"
                "→ validate_workflow 校验 → save_revision 正式保存（必过校验，"
                "返回新修订 ID）；已保存修订不可变。启停只影响新运行，历史运行"
                "可查看。所有操作仅限本人的技能。"
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "action": {
                        "type": "string",
                        "enum": list(MANAGE_ACTIONS),
                        "description": "要执行的操作",
                    },
                    "skill_id": {"type": "string", "description": "目标技能 ID"},
                    "name": {
                        "type": "string",
                        "description": "create 时的技能名 / rename 时的新名称（1~200 字符）",
                    },
                    "files": {
                        "type": "object",
                        "additionalProperties": {"type": "string"},
                        "description": (
                            "create/save_draft 的文件集：路径 -> 内容。必选 "
                            "SKILL.md 与 workflow.json，可选 examples.json 与 "
                            "references/ 下文本文件"
                        ),
                    },
                    "path": {"type": "string", "description": "read_file 的文件路径"},
                    "revision_id": {
                        "type": "string",
                        "description": "summary/read_file/read_workflow 的修订 ID，缺省为当前修订",
                    },
                    "display_version": {
                        "type": "string",
                        "description": "create/save_revision 的展示版本号（可选）",
                    },
                    "status": {
                        "type": "string",
                        "enum": ["enabled", "disabled"],
                        "description": "set_status 的目标状态",
                    },
                },
                "required": ["action"],
                "additionalProperties": False,
            },
        },
    }


def _validate_tool_schema() -> dict:
    return {
        "type": "function",
        "function": {
            "name": VALIDATE_TOOL,
            "description": (
                "纯校验一个技能文件集（不落库、不改任何状态）：按保存时的同一"
                "规则检查路径白名单、必选文件、数量/大小、workflow.json 结构，"
                "并以真实工具契约执行统一流程校验，返回结构化 issue 列表"
                "（code/node_id/config_path/reason/fix_hint）。保存前先校验，"
                "有问题按 fix_hint 修正后重试。"
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "files": {
                        "type": "object",
                        "additionalProperties": {"type": "string"},
                        "description": "待校验的文件集：路径 -> 内容（SKILL.md + workflow.json，可选其他）",
                    },
                },
                "required": ["files"],
                "additionalProperties": False,
            },
        },
    }


def build_skill_tool_schemas() -> list[dict]:
    """技能管理类工具 Schema（由 build_tool_schemas 汇总进模型入口）。"""
    return [_manage_tool_schema(), _validate_tool_schema()]


# ---------------------------------------------------------------- 纯校验


def _issue(code: str, config_path: str, reason: str, fix_hint: str = "",
           node_id: str | None = None) -> dict:
    return {"code": code, "node_id": node_id, "config_path": config_path,
            "reason": reason, "fix_hint": fix_hint}


def validate_files_structured(files: object) -> list[dict]:
    """逐项收集文件集与流程图校验问题（与保存路径同一规则，非快速失败）。

    返回 issue 列表（结构与统一校验器 ValidationIssue.as_dict 一致）；
    空列表 = 可通过保存校验。纯函数，不触库。
    """
    from app.modules.skills import storage
    from app.modules.skills import contracts as skill_contracts
    from app.modules.runtime.workflow_validation import validate_workflow

    issues: list[dict] = []
    if not isinstance(files, dict):
        return [_issue("file_set_invalid", "$files", "文件集必须是 路径 -> 内容 的映射",
                       "传入 JSON 对象：键为文件路径，值为文件内容字符串")]

    normalized: dict[str, str] = {}
    for raw_path, raw_content in files.items():
        try:
            path = storage.check_path(raw_path)
            if path in normalized:
                raise storage.SkillFileRejected(f"文件路径重复：{path}")
            normalized[path] = storage._check_content(path, raw_content)
        except storage.SkillFileRejected as exc:
            issues.append(_issue(
                "file_rejected", str(raw_path), str(exc),
                "路径必须在文件白名单内（SKILL.md/workflow.json/examples.json/"
                "references/ 下文本文件）且内容为文本、不超单文件大小上限"))

    for required in ("SKILL.md", "workflow.json"):
        if required not in normalized:
            issues.append(_issue("missing_required_file", required,
                                 f"缺少必选文件 {required}",
                                 "技能包必须包含 SKILL.md 与 workflow.json"))
    if "SKILL.md" in normalized and not normalized["SKILL.md"].strip():
        issues.append(_issue("blank_skill_md", "SKILL.md", "SKILL.md 不能是空白内容",
                             "写入技能用途、输入与输出说明"))

    references = [p for p in normalized if p.startswith("references/")]
    if len(references) > storage.MAX_REFERENCE_FILES:
        issues.append(_issue(
            "reference_limit", "references/",
            f"references 文件数量超过上限（{storage.MAX_REFERENCE_FILES}）",
            "删除多余参考文件"))
    if len(normalized) > storage.MAX_TOTAL_FILES:
        issues.append(_issue(
            "file_count_limit", "$files",
            f"文件总数超过上限（{storage.MAX_TOTAL_FILES}）", "删除多余文件"))
    total = sum(len(c.encode("utf-8")) for c in normalized.values())
    if total > storage.MAX_TOTAL_BYTES:
        issues.append(_issue(
            "total_size_limit", "$files",
            f"包总大小超过上限（{storage.MAX_TOTAL_BYTES} 字节）", "缩减文件内容"))

    if "examples.json" in normalized:
        try:
            storage._check_examples(normalized["examples.json"])
        except storage.SkillFileRejected as exc:
            issues.append(_issue("invalid_examples", "examples.json", str(exc),
                                 "examples.json 必须是合法 JSON"))

    if "workflow.json" in normalized:
        content = normalized["workflow.json"]
        try:
            workflow = json.loads(content)
            storage._parse_workflow(content)
        except (json.JSONDecodeError, storage.SkillFileRejected) as exc:
            issues.append(_issue(
                "invalid_workflow_json", "workflow.json", str(exc),
                "workflow.json 必须是含字符串 schema_version 与合法 id 的 JSON 对象"))
        else:
            for i in validate_workflow(
                    workflow, tool_contracts=skill_contracts.tool_contracts()):
                issues.append(i.as_dict())
    return issues


# ---------------------------------------------------------------- 执行器


def make_validate_workflow_executor(actor: ActorScope) -> ToolExecutor:
    """validate_workflow 执行器：纯校验，返回 valid/issues，零状态变更。"""

    def executor(name: str, arguments: str, call_id: str = "") -> str:
        try:
            args = json.loads(arguments or "{}")
        except json.JSONDecodeError:
            return _out({"error": INVALID_ARGUMENTS, "detail": "参数不是合法 JSON"})
        if not isinstance(args, dict):
            return _out({"error": INVALID_ARGUMENTS, "detail": "参数必须是对象"})
        files = args.get("files")
        if not isinstance(files, dict):
            return _out({"error": INVALID_ARGUMENTS, "detail": "files 必须是对象"})
        issues = validate_files_structured(files)
        truncated = len(issues) > MAX_ISSUES
        return _out({
            "valid": not issues,
            "issues": issues[:MAX_ISSUES],
            **({"truncated": True} if truncated else {}),
        })

    return executor


def _parse_args(arguments: str) -> tuple[dict, str | None]:
    """解析并做 action 基本校验；返回 (args, error_code|None)。"""
    try:
        args = json.loads(arguments or "{}")
    except json.JSONDecodeError:
        return {}, INVALID_ARGUMENTS
    if not isinstance(args, dict):
        return {}, INVALID_ARGUMENTS
    action = args.get("action")
    if action not in MANAGE_ACTIONS:
        return {}, "invalid_action"
    return args, None


def _require_str(args: dict, key: str) -> str:
    value = str(args.get(key) or "").strip()
    return value


def _dispatch(session, actor_user_id: str, args: dict) -> dict:
    """按 action 分发到 skills 服务（与页面共用）；返回结果字典。"""
    from app.modules.skills import crud, storage

    action = args["action"]
    skill_id = _require_str(args, "skill_id")
    revision_id = _require_str(args, "revision_id") or None

    if action == "list":
        return {"skills": crud.list_skills(session, actor_user_id=actor_user_id)}
    if action == "summary":
        return storage.skill_summary(
            session, actor_user_id=actor_user_id, skill_id=skill_id,
            revision_id=revision_id)
    if action == "read_file":
        path = _require_str(args, "path")
        content = storage.read_file(
            session, actor_user_id=actor_user_id, skill_id=skill_id,
            path=path, revision_id=revision_id)
        return {"path": path, "content": content}
    if action == "read_workflow":
        return {"workflow": storage.read_workflow(
            session, actor_user_id=actor_user_id, skill_id=skill_id,
            revision_id=revision_id)}
    if action == "create":
        files = args.get("files")
        skill, revision = storage.create_skill(
            session, owner_user_id=actor_user_id,
            name=_require_str(args, "name"), files=files,
            display_version=_require_str(args, "display_version") or None)
        return {"skill_id": skill.id, "name": skill.name,
                "revision_id": revision.id, "revision_no": revision.revision_no}
    if action == "save_draft":
        files = args.get("files")
        crud.save_draft(session, actor_user_id=actor_user_id,
                        skill_id=skill_id, files=files)
        return {"saved": True, "file_count": len(files)}
    if action == "discard_draft":
        crud.discard_draft(session, actor_user_id=actor_user_id, skill_id=skill_id)
        return {"discarded": True}
    if action == "save_revision":
        revision = crud.save_revision_from_draft(
            session, actor_user_id=actor_user_id, skill_id=skill_id,
            display_version=_require_str(args, "display_version") or None)
        return {"revision_id": revision.id, "revision_no": revision.revision_no,
                "display_version": revision.display_version}
    if action == "list_revisions":
        return {"revisions": crud.list_revisions(
            session, actor_user_id=actor_user_id, skill_id=skill_id)}
    if action == "rename":
        crud.rename_skill(session, actor_user_id=actor_user_id,
                          skill_id=skill_id, name=_require_str(args, "name"))
        return {"renamed": True}
    if action == "set_status":
        status = crud.set_skill_status(
            session, actor_user_id=actor_user_id, skill_id=skill_id,
            status=_require_str(args, "status"))
        return {"status": status}
    # delete（MANAGE_ACTIONS 已收敛，此处必为 delete）
    crud.delete_skill(session, actor_user_id=actor_user_id, skill_id=skill_id)
    return {"deleted": True}


def make_manage_workflows_executor(actor: ActorScope) -> ToolExecutor:
    """manage_workflows 执行器：与页面共用 skills 服务，本人技能范围。

    每调用独立短事务：成功 commit；AppError（归属/不存在/冲突/校验拒绝）
    rollback 并以结构化错误作为该调用的结果回填，循环继续。
    """

    def executor(name: str, arguments: str, call_id: str = "") -> str:
        args, error = _parse_args(arguments)
        if error is not None:
            return _out({"error": error, "detail": "action 必须是 manage_workflows 支持的操作"})
        session = get_session_factory()()
        try:
            result = _dispatch(session, actor.user, args)
            session.commit()
            return _out(result)
        except AppError as exc:
            session.rollback()
            return _out({"error": exc.code, "message": exc.message})
        finally:
            session.close()

    return executor


def _out(payload: dict) -> str:
    return json.dumps(payload, ensure_ascii=False)
