"""P07-01/02 技能管理工具：manage_workflows / validate_workflow 接入 Agent。

页面操作与对话工具共用同一 skills 服务（storage/crud），行为一致：
- validate_workflow：纯校验、零状态变更。把保存路径（validate_file_set）的
  文件集检查改为非快速失败，逐项收集为与统一校验器相同结构的 issue 列表
  （错误码/节点 ID/配置路径/原因/修正提示），模型据此修正；
- manage_workflows：本人技能的 列表/查看/读文件/读流程/新建/草稿/存修订/
  修订历史/改名/启停/删除。草稿只做文件限制，save_revision 必过全图校验
  （与页面保存同一入口）；已保存修订不可变，修改=存新修订。
  AppError 统一转为结构化错误结果回填给模型，循环继续。

P07-02 制作循环（描述需求 → 生成草稿 → 程序校验 → 对话修正）的次数上限由
SkillAuthoringGuard 执行（校验与修正分别计数，超限结构化拒绝并指示模型停止
修改、如实汇报）；循环纪律与文件规范在系统提示（skills.prompt.authoring_prompt）。

P07-03 成果事件：对话路径（emit_run_id 传入）下 create/save_draft/save_revision
成功发 skill_updated、validate_workflow 出结果发 skill_validated（经
records.emit_event 独立短事务，在执行器事务提交之后）——前端据此展示技能
成果入口与右侧工作区的修改/校验标签。页面/测试路径不传 emit_run_id，零事件。

执行器每调用独立短事务（成功 commit / AppError rollback）。无 interrupt，
但同批 ask_user/子运行 interrupt 会整节点重放批内工具：record_run_id 传入
时写操作经调用结果记录按（运行, 调用 ID）收敛重放（F3/问题 13），不传时
与页面共用路径等价（无重放保护）。技能循环的次数上限由
AgentLimits.max_tool_calls 兜底。
"""

from __future__ import annotations

import json

from app.infrastructure.db import get_session_factory
from app.infrastructure.errors import AppError
from app.infrastructure.limits import load_limits
from app.modules.agent.loop import ToolExecutor
from app.modules.tools.authorization import ActorScope

MANAGE_TOOL = "manage_workflows"
VALIDATE_TOOL = "validate_workflow"

INVALID_ARGUMENTS = "invalid_arguments"
VALIDATION_LIMIT_CODE = "validation_limit_reached"
CORRECTION_LIMIT_CODE = "correction_limit_reached"

MAX_ISSUES = 20  # 单次校验返回的 issue 上限，超出截断并标记

# P07-02 制作循环次数上限：校验与修正（create/save_draft 文件集提交）分别计数。
# 作用域 = 一次图执行段（与 P05-07 预算按段重置一致；每次重置都需用户交互驱动，
# 模型无法自行刷新预算）。全局兜底仍是 AgentLimits.max_tool_calls。
# P10-08：默认值统一声明在 infrastructure/limits，可用环境变量覆盖。
_AUTHORING_LIMITS = load_limits()[0].agent
MAX_VALIDATIONS_PER_RUN = _AUTHORING_LIMITS.max_validations_per_run
MAX_SUBMISSIONS_PER_RUN = _AUTHORING_LIMITS.max_submissions_per_run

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

# 写操作集合（F3/问题 13）：经调用结果记录收敛重放；只读操作可重复执行
WRITE_ACTIONS = frozenset({
    "create", "save_draft", "discard_draft", "save_revision",
    "rename", "set_status", "delete",
})


class SkillAuthoringGuard:
    """制作循环次数上限（P07-02）：校验与模型修正分别计数，超限结构化拒绝。

    校验=validate_workflow 调用；修正=create/save_draft 的文件集提交（被服务
    拒绝也算一次尝试）。超限不是异常：作为该调用的结果回填，并指示模型停止
    修改、向用户如实说明——系统提示与之配套。
    """

    def __init__(self, *, max_validations: int = MAX_VALIDATIONS_PER_RUN,
                 max_submissions: int = MAX_SUBMISSIONS_PER_RUN) -> None:
        self.max_validations = max_validations
        self.max_submissions = max_submissions
        self.validations = 0
        self.submissions = 0

    def try_validate(self) -> dict | None:
        """占用一次校验额度；超限返回结构化错误（否则 None 放行）。"""
        if self.validations >= self.max_validations:
            return {
                "error": VALIDATION_LIMIT_CODE,
                "message": (f"已达到本轮校验次数上限（{self.max_validations}）。"
                            "停止修改文件，向用户如实说明当前未通过的校验问题"
                            "与已尝试的修正。"),
            }
        self.validations += 1
        return None

    def try_submit(self) -> dict | None:
        """占用一次修正额度（create/save_draft）；超限返回结构化错误。"""
        if self.submissions >= self.max_submissions:
            return {
                "error": CORRECTION_LIMIT_CODE,
                "message": (f"已达到本轮修改次数上限（{self.max_submissions}）。"
                            "停止修改文件，向用户如实说明当前状态与未解决的问题。"),
            }
        self.submissions += 1
        return None


class AuthoringLimitExceeded(Exception):
    """制作额度超限（R2.2）：以结构化载荷作为该调用结果，不落调用记录。

    额度消耗随真实业务执行发生（business 内），复用已提交结果的重放不会
    调用 business，因此重放不消耗额度；执行失败（含被服务拒绝）按 P07-02
    口径同样计为一次尝试。
    """

    def __init__(self, payload: dict) -> None:
        super().__init__(str(payload.get("error") or "authoring_limit"))
        self.payload = payload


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


def _emit(run_id: str | None, event_type: str, payload: dict) -> None:
    """对话路径发成果事件（P07-03）；run_id 为 None 时零事件。"""
    if run_id is None:
        return
    from app.modules.runtime.records import emit_event

    emit_event(run_id, event_type, run_id=run_id, payload=payload)


def make_validate_workflow_executor(
    actor: ActorScope, guard: SkillAuthoringGuard | None = None,
    *, emit_run_id: str | None = None,
) -> ToolExecutor:
    """validate_workflow 执行器：纯校验，返回 valid/issues，零状态变更。

    guard 传入时占用校验额度（P07-02 上限）；超限结果携带停止指示。
    emit_run_id 传入时结果同步发 skill_validated 事件（P07-03 校验标签）。
    """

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
        if guard is not None:
            limited = guard.try_validate()
            if limited is not None:
                return _out(limited)
        issues = validate_files_structured(files)
        truncated = len(issues) > MAX_ISSUES
        result = {
            "valid": not issues,
            "issues": issues[:MAX_ISSUES],
            **({"truncated": True} if truncated else {}),
        }
        _emit(emit_run_id, "skill_validated", result)
        return _out(result)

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
        skill = storage.get_owned_skill(session, actor_user_id=actor_user_id,
                                        skill_id=skill_id)
        # F5/问题 14：结果带同一技能标识——成果事件与前端回灌定位工作区依赖它
        return {"saved": True, "skill_id": skill.id,
                "file_count": len(files), "name": skill.name}
    if action == "discard_draft":
        crud.discard_draft(session, actor_user_id=actor_user_id, skill_id=skill_id)
        return {"discarded": True}
    if action == "save_revision":
        revision = crud.save_revision_from_draft(
            session, actor_user_id=actor_user_id, skill_id=skill_id,
            display_version=_require_str(args, "display_version") or None)
        skill = storage.get_owned_skill(session, actor_user_id=actor_user_id,
                                        skill_id=skill_id)
        return {"skill_id": skill.id, "name": skill.name,
                "revision_id": revision.id, "revision_no": revision.revision_no,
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


def make_manage_workflows_executor(
    actor: ActorScope, guard: SkillAuthoringGuard | None = None,
    *, emit_run_id: str | None = None, record_run_id: str | None = None,
) -> ToolExecutor:
    """manage_workflows 执行器：与页面共用 skills 服务，本人技能范围。

    每调用独立短事务：成功 commit；AppError（归属/不存在/冲突/校验拒绝）
    rollback 并以结构化错误作为该调用的结果回填，循环继续。
    guard 传入时 create/save_draft 占用修正额度（P07-02 上限）。
    emit_run_id 传入时 create/save_draft/save_revision 成功发 skill_updated
    事件（P07-03 成果入口；提交之后独立短事务发，失败不影响已提交结果）。
    record_run_id 传入时写操作经调用结果记录收敛（F3/问题 13 + R2.2）：同批
    interrupt 触发的节点重放按（运行, 调用 ID）复用首次结果，参数不一致
    关闭式冲突；额度守卫随真实业务执行消耗（复用记录的重放不消耗），
    skill_updated 事件只在首次执行时发布——首次/复用状态由同一幂等结果
    传回，不做独立预查（并发双 Worker 下预查与提交之间有竞态）。
    """

    def executor(name: str, arguments: str, call_id: str = "") -> str:
        args, error = _parse_args(arguments)
        if error is not None:
            return _out({"error": error, "detail": "action 必须是 manage_workflows 支持的操作"})
        action = args["action"]
        if record_run_id is not None and call_id and action in WRITE_ACTIONS:
            from app.modules.agent.tool_idempotency import (
                ToolCallConflict,
                execute_recorded_write,
            )

            def business(session):
                # 额度守卫随真实执行消耗：重放不调用 business；被服务拒绝
                # 也按 P07-02 口径计一次尝试。并发双 Worker 各自进程内守卫
                # 各计一次，提交收敛后仅胜者产生已提交副作用。
                if guard is not None and action in ("create", "save_draft"):
                    limited = guard.try_submit()
                    if limited is not None:
                        raise AuthoringLimitExceeded(limited)
                return _dispatch(session, actor.user, args)

            try:
                outcome = execute_recorded_write(
                    record_run_id, name, arguments, call_id, business)
            except AuthoringLimitExceeded as exc:
                return _out(exc.payload)
            except ToolCallConflict as exc:
                return _out({"error": "tool_call_conflict", "message": str(exc)})
            except AppError as exc:
                return _out(_error_result(exc))
            if not outcome.replayed and action in ("create", "save_draft", "save_revision"):
                _emit(emit_run_id, "skill_updated", {
                    k: v for k, v in {
                        "action": action,
                        "skill_id": outcome.result.get("skill_id"),
                        "name": outcome.result.get("name"),
                        "revision_id": outcome.result.get("revision_id"),
                        "revision_no": outcome.result.get("revision_no"),
                    }.items() if v is not None
                })
            return _out(outcome.result)
        if guard is not None and action in ("create", "save_draft"):
            limited = guard.try_submit()
            if limited is not None:
                return _out(limited)
        session = get_session_factory()()
        try:
            result = _dispatch(session, actor.user, args)
            session.commit()
        except AppError as exc:
            session.rollback()
            return _out(_error_result(exc))
        finally:
            session.close()
        if action in ("create", "save_draft", "save_revision"):
            _emit(emit_run_id, "skill_updated", {
                k: v for k, v in {
                    "action": action,
                    "skill_id": result.get("skill_id"),
                    "name": result.get("name"),
                    "revision_id": result.get("revision_id"),
                    "revision_no": result.get("revision_no"),
                }.items() if v is not None
            })
        return _out(result)

    return executor


def _out(payload: dict) -> str:
    return json.dumps(payload, ensure_ascii=False)


def _error_result(exc: AppError) -> dict:
    """AppError → 结构化错误回填；携带结构化问题数组时一并回传
    （F5/问题 8：模型保存失败拿到与独立校验等价的原因及修正提示）。"""
    issues = getattr(exc, "issues", None)
    return {"error": exc.code, "message": exc.message,
            **({"issues": issues} if issues else {})}
