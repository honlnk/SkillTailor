"""技能运行器（P06-08/09）：合法配置 → LangGraph 执行图；正式与试运行。

- 编译：workflow.json 的 tool/condition/ask_user/output 节点分别编译为图节点，
  参数绑定与条件运算复用校验器的 resolve_value/evaluate_condition（绑定失败
  是运行错误，不产生空结果）；工具执行复用 P01-04 唯一入口 run_query_database
  （actor 授权在每次执行与恢复前复查）；
- 锁定：运行自带内容快照（skill_snapshot：文件集 + 流程定义 + 协议/执行器/
  工具契约版本 + 内容哈希），不依赖技能表存活；加载时与当前注册表对账，
  契约或执行器版本不兼容即 fail-closed；
- 问题与恢复：复用 P02 的 interrupt/问题幂等/答案接受语义——ask_user 前先落
  问题行（run+node+序号幂等）再 interrupt；答案只经 accept_skill_answer 生效，
  恢复任务幂等；取消复用 answers.cancel_run；
- 试运行（trial）：与正式运行同一执行逻辑与权限，仅来源可以是草稿快照
  （不改已保存修订）；正式（formal）只跑当前修订。

对外状态机与事件名与 docs/contracts/runtime.md 一致：queued→running→
waiting_user→running→succeeded；事件 run_started/run_step_updated（经 run_steps
表）/user_question/user_question_resolved/run_finished/error。
"""

from __future__ import annotations

import asyncio
import datetime as dt
import hashlib
import json
import uuid
from dataclasses import dataclass
from typing import Any, Mapping, TypedDict

from sqlalchemy import func, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session
from jsonschema import Draft202012Validator
from langgraph.graph import END, START, StateGraph
from langgraph.types import Command, interrupt

from app.infrastructure.db import get_session_factory
from app.infrastructure.errors import AppError, PermissionDeniedError
from app.modules.answers import AnswerConflict, AnswerRejected, answer_value_equal
from app.modules.minimal_flow import record_step
from app.modules.ownership import ensure_owned
from app.modules.runtime.records import (
    emit_event,
    event_exists,
    fail_run_with_error,
    question_action_summary,
    set_run,
)
from app.modules.runtime.workflow_validation.validation import (
    BindingError,
    ToolContract,
    evaluate_condition,
    resolve_value,
    validate_inputs,
    validate_tool_arguments,
)
from app.modules.runtime_models import Run, RunStep, UserQuestion
from app.modules.scheduler import enqueue_job_in_tx
from app.modules.skills import contracts as skill_contracts
from app.modules.skills import models, storage
from app.modules.tools.authorization import get_actor_scope
from app.modules.tools.query_database import QueryDatabaseInput, run_query_database

EXECUTOR_VERSION = "skill-executor/1"
"""执行器兼容版本：快照由此版本编译的图执行；不匹配的旧运行 fail-closed。"""

RUN_KIND = "skill_run"
START_JOB = "skill_run"
RESUME_JOB = "skill_resume"

# 确认动作只允许注册表内的查询工具：确认元数据不是任意动作的派发通道
_ALLOWED_ACTION_TOOLS = ("query_database",)

_QUESTION_KINDS = {"selection": "choice", "confirmation": "confirmation",
                   "information": "information"}


class SkillRunRejected(AppError):
    """运行创建被拒绝（技能状态/输入/快照校验失败）。"""
    status_code = 422


class SkillRunError(RuntimeError):
    """图执行中的终态运行错误（诚实失败：带错误码收敛，不伪造输出）。"""

    def __init__(self, code: str, *, detail: str | None = None,
                 node_id: str | None = None):
        super().__init__(f"{code}@{node_id or '$'}: {detail or ''}")
        self.code = code
        self.detail = detail
        self.node_id = node_id

    def as_error(self) -> dict:
        body: dict[str, Any] = {"code": self.code}
        if self.node_id:
            body["node"] = self.node_id
        if self.detail:
            body["detail"] = self.detail[:180]
        return body


class SkillRunCancelled(RuntimeError):
    """节点边界发现取消请求：收敛 cancelled（不是失败）。"""


#: 快照版本对账失败码（R2.5）：确定性不可恢复，恢复入口立即升级中止，
#: 不交 Worker 重试（重试只会重复失败并让运行永远停在 waiting_user）。
INCOMPATIBLE_CODES = frozenset({
    "executor_incompatible", "protocol_incompatible", "contract_incompatible",
})


def _new_session() -> Session:
    return get_session_factory()()


def _tool_error_code(exc: AppError) -> str:
    """工具 AppError → 稳定错误码（运行与步骤共用，诚实回传）。"""
    from app.modules.tools import query_database as qdb

    return {
        qdb.QueryValidationError: "query_invalid",
        qdb.QueryPermissionDenied: "query_permission_denied",
        qdb.QueryGatewayUnavailable: "query_gateway_unavailable",
        qdb.QueryTimeoutError: "query_timeout",
        qdb.QueryGatewayError: "query_gateway_error",
    }.get(type(exc), "query_failed")


# ---------------------------------------------------------------- 运行创建


@dataclass(frozen=True)
class RunSnapshot:
    """运行锁定的全部内容与版本（存 Run.skill_snapshot）。"""

    skill_id: str
    skill_name: str
    source: str  # current_revision | draft
    revision_id: str | None
    revision_no: int | None
    display_version: str | None
    files: dict[str, str]
    workflow: dict
    protocol_version: str
    workflow_id: str
    executor_version: str
    tool_contracts: dict[str, str]
    content_hash: str

    def as_json(self) -> dict:
        return {
            "skill_id": self.skill_id, "skill_name": self.skill_name,
            "source": self.source, "revision_id": self.revision_id,
            "revision_no": self.revision_no,
            "display_version": self.display_version,
            "files": self.files, "workflow": self.workflow,
            "protocol_version": self.protocol_version,
            "workflow_id": self.workflow_id,
            "executor_version": self.executor_version,
            "tool_contracts": self.tool_contracts,
            "content_hash": self.content_hash,
        }


def _build_snapshot(skill: models.Skill, *, files: dict[str, str],
                    revision: models.SkillRevision | None,
                    source: str) -> RunSnapshot:
    """统一入口：完整文件集校验（含全图校验）+ 哈希 + 版本锁定。"""
    info = storage.validate_file_set(files)  # 不合法直接抛 SkillFileRejected
    workflow = json.loads(files["workflow.json"])
    contracts = skill_contracts.tool_contracts()
    declared = {dep["tool"]: dep["contract_version"]
                for dep in workflow.get("dependencies", [])}
    for name, version in declared.items():
        current = contracts.get(name)
        if current is None or current.contract_version != version:
            raise SkillRunRejected(f"工具 {name} 不在注册表或契约版本不兼容")
    return RunSnapshot(
        skill_id=skill.id, skill_name=skill.name, source=source,
        revision_id=revision.id if revision else None,
        revision_no=revision.revision_no if revision else None,
        display_version=revision.display_version if revision else None,
        files=files, workflow=workflow,
        protocol_version=workflow["schema_version"],
        workflow_id=workflow["id"],
        executor_version=EXECUTOR_VERSION,
        tool_contracts=declared,
        content_hash=info.content_hash,
    )


def create_skill_run(session: Session, *, actor_user_id: str, skill_id: str,
                     inputs: Any, mode: str = "formal",
                     parent_task_id: str | None = None,
                     parent_call_key: str | None = None,
                     conversation_id: str | None = None) -> Run:
    """创建技能运行并入队执行任务（同事务；提交由调用方负责）。

    - formal：锁定当前修订（快照文件集与修订哈希一致）；
    - trial：有草稿跑草稿快照（不改已保存修订），无草稿跑当前修订；
    - 新运行（含试运行）要求技能处于 enabled；
    - 输入按流程 inputs_schema 校验，不合法拒绝创建；
    - parent_task_id/parent_call_key/conversation_id：对话任务经 run_workflow
      工具发起时记录父子关联（调用幂等键由 (父任务, 调用 ID) 唯一约束兜底）。
    """
    if mode not in ("formal", "trial"):
        raise SkillRunRejected("mode 只允许 formal/trial")
    skill = storage._get_skill(session, skill_id, for_update=True)
    ensure_owned(owner_user_id=skill.owner_user_id, actor_user_id=actor_user_id,
                 what="技能", exc_factory=PermissionDeniedError)
    if skill.status != "enabled":
        raise SkillRunRejected("技能已停用，不能发起新运行")
    revision = (session.get(models.SkillRevision, skill.current_revision_id)
                if skill.current_revision_id else None)
    if mode == "trial" and skill.draft_files:
        files, source, rev = dict(skill.draft_files), "draft", None
    else:
        if revision is None:
            raise SkillRunRejected("技能还没有已保存的修订")
        files = {f.path: f.content for f in revision.files}
        source, rev = "current_revision", revision
    snapshot = _build_snapshot(skill, files=files, revision=rev, source=source)
    if rev is not None and snapshot.content_hash != rev.content_hash:
        raise SkillRunRejected("修订文件与内容哈希不一致，拒绝运行")

    issues = validate_inputs(snapshot.workflow, inputs)
    if issues:
        raise SkillRunRejected(
            "输入不符合流程定义：" + "; ".join(
                f"{i.code}@{i.config_path or '$'}" for i in issues[:5]))
    if not isinstance(inputs, dict):
        raise SkillRunRejected("inputs 必须是对象")

    run = Run(
        id=uuid.uuid4().hex, kind=RUN_KIND, status="queued", mode=mode,
        owner_user_id=actor_user_id,
        parent_task_id=parent_task_id, parent_call_key=parent_call_key,
        conversation_id=conversation_id,
        skill_revision_id=rev.id if rev else None,
        content_hash=snapshot.content_hash,
        inputs=inputs, skill_snapshot=snapshot.as_json(), executed_path=[])
    session.add(run)
    session.flush()
    enqueue_job_in_tx(
        session, kind=START_JOB,
        payload=json.dumps({"run_id": run.id}, ensure_ascii=False),
        run_id=run.id, idempotency_key=f"skill-run:{run.id}")
    return run


# ---------------------------------------------------------------- 父子关联（P06-10/11）


def find_or_create_child_run(session: Session | None = None, *,
                              actor_user_id: str, parent_run_id: str,
                              conversation_id: str | None,
                              parent_call_key: str, skill_id: str,
                              inputs: Any, mode: str = "formal") -> tuple[Run | None, dict | None]:
    """按 (父任务, 工具调用 ID) 查回或创建子运行。

    同一工具调用重放（Worker 崩溃/任务重试/图节点重放）查回原子运行，不创建
    第二个子运行。创建被拒返回 (None, 错误信封)；成功返回 (子运行, None)。
    """
    from app.infrastructure.db import get_session_factory

    own = session is None
    session = session or get_session_factory()()
    try:
        existing = session.execute(
            select(Run).where(
                Run.parent_task_id == parent_run_id,
                Run.parent_call_key == parent_call_key)
        ).scalar_one_or_none()
        if existing is not None:
            if own:
                session.commit()
            return existing, None
        try:
            child = create_skill_run(
                session, actor_user_id=actor_user_id, skill_id=skill_id,
                inputs=inputs, mode=mode, parent_task_id=parent_run_id,
                parent_call_key=parent_call_key, conversation_id=conversation_id)
            if own:
                session.commit()
            return child, None
        except IntegrityError:
            # 并发重放：唯一约束兜底，查回已存在的原子运行
            session.rollback()
            existing = session.execute(
                select(Run).where(
                    Run.parent_task_id == parent_run_id,
                    Run.parent_call_key == parent_call_key)
            ).scalar_one_or_none()
            if existing is not None:
                return existing, None
            raise
    except AppError as exc:
        session.rollback()
        return None, {"error": exc.code, "message": exc.message}
    finally:
        if own:
            session.close()


def child_result_envelope(child_run_id: str) -> dict:
    """子运行终态信封：回填原工具调用的最终结果（成功输出/失败错误/取消）。

    运行 ID 与调度成功不是业务执行成功——信封始终携带明确的 status。
    """
    session = _new_session()
    try:
        run = session.get(Run, child_run_id)
        if run is None:
            return {"child_run_id": child_run_id, "status": "failed",
                    "error": {"code": "child_run_missing"}}
        envelope: dict[str, Any] = {"child_run_id": run.id, "status": run.status}
        if run.status == "succeeded":
            envelope["output"] = run.output
        elif run.status == "failed":
            envelope["error"] = run.error or {"code": "unknown"}
        return envelope
    finally:
        session.close()


def wake_parent(parent_run_id: str, child_envelope: dict) -> None:
    """子运行终态后幂等唤醒父任务（conversation_resume 子运行载荷）。

    父任务已终态时恢复任务自然空转（already_done）；幂等键保证重复终态
    收敛（如崩溃重放）不重复入队。
    """
    session = _new_session()
    try:
        enqueue_job_in_tx(
            session, kind="conversation_resume",
            payload=json.dumps({"run_id": parent_run_id, "child": child_envelope},
                               ensure_ascii=False),
            run_id=parent_run_id,
            idempotency_key=f"child-wake:{child_envelope['child_run_id']}")
        session.commit()
    except IntegrityError:
        session.rollback()  # 唤醒任务已在队列：幂等
    finally:
        session.close()


def _wake_parent_if_any(run_id: str) -> None:
    """运行收敛终态后，若为子运行则唤醒父任务。"""
    session = _new_session()
    try:
        run = session.get(Run, run_id)
        if run is not None and run.parent_task_id:
            parent_id = run.parent_task_id
        else:
            return
    finally:
        session.close()
    wake_parent(parent_id, child_result_envelope(run_id))


# ---------------------------------------------------------------- 图编译


class SkillRunState(TypedDict, total=False):
    run_id: str
    actor_user: str
    inputs: dict
    steps: dict
    path: list[str]
    final: Any
    done: bool


@dataclass(frozen=True)
class RunContext:
    """从运行快照重建的执行上下文（版本已对账）。"""

    run_id: str
    actor_user: str
    definition: dict
    contracts: Mapping[str, ToolContract]
    snapshot: RunSnapshot


def load_context(run: Run) -> RunContext:
    """加载运行上下文：快照解析 + 执行器/协议/契约版本对账（不兼容即失败）。"""
    raw = run.skill_snapshot or {}
    if raw.get("executor_version") != EXECUTOR_VERSION:
        raise SkillRunError("executor_incompatible",
                            detail=f"快照执行器 {raw.get('executor_version')!r}")
    # R2.5：快照记录的流程协议必须与随附流程定义一致——不一致说明快照
    # 残缺或被改写，按定义执行的语义无从保证，恢复前即拒绝
    workflow_protocol = (raw.get("workflow") or {}).get("schema_version")
    if raw.get("protocol_version") != workflow_protocol:
        raise SkillRunError(
            "protocol_incompatible",
            detail=(f"快照协议 {raw.get('protocol_version')!r} 与流程定义 "
                    f"{workflow_protocol!r} 不一致"))
    registry = skill_contracts.tool_contracts()
    contracts: dict[str, ToolContract] = {}
    for name, version in (raw.get("tool_contracts") or {}).items():
        current = registry.get(name)
        if current is None or current.contract_version != version:
            raise SkillRunError("contract_incompatible",
                                detail=f"{name} 需要 {version!r}")
        contracts[name] = current
    snapshot = RunSnapshot(
        skill_id=raw.get("skill_id", ""), skill_name=raw.get("skill_name", ""),
        source=raw.get("source", ""), revision_id=raw.get("revision_id"),
        revision_no=raw.get("revision_no"),
        display_version=raw.get("display_version"),
        files=raw.get("files", {}), workflow=raw.get("workflow", {}),
        protocol_version=raw.get("protocol_version", ""),
        workflow_id=raw.get("workflow_id", ""),
        executor_version=raw.get("executor_version", ""),
        tool_contracts=dict(raw.get("tool_contracts") or {}),
        content_hash=raw.get("content_hash", run.content_hash or ""))
    return RunContext(run_id=run.id, actor_user=run.owner_user_id,
                      definition=snapshot.workflow, contracts=contracts,
                      snapshot=snapshot)


def _bind(ctx: RunContext, value: Any, state: SkillRunState, *,
          node_id: str) -> Any:
    """模板绑定；失败是运行错误（不产生空结果）。"""
    try:
        return resolve_value(value, inputs=state["inputs"],
                             steps=state.get("steps", {}))
    except BindingError as exc:
        raise SkillRunError("binding_failed",
                            detail=f"{exc.code}@{exc.config_path}",
                            node_id=node_id) from exc


def _execute_query(ctx: RunContext, state: SkillRunState, *, node_id: str,
                   tool: str, arguments: dict) -> dict:
    """工具唯一执行通道：契约复验 → 授权复查 → P01-04 入口；错误即终态失败。"""
    issues = validate_tool_arguments(tool, arguments, tool_contracts=ctx.contracts)
    if issues:
        raise SkillRunError(
            "contract_mismatch", node_id=node_id,
            detail=";".join(f"{i.code}@{i.config_path or '$'}" for i in issues[:3]))
    scope = get_actor_scope(state["actor_user"])
    if scope is None:
        raise SkillRunError("actor_unavailable", node_id=node_id)
    try:
        result = asyncio.run(run_query_database(
            QueryDatabaseInput(**arguments), actor=scope))
    except AppError as exc:
        raise SkillRunError(_tool_error_code(exc), node_id=node_id,
                            detail=str(exc)) from exc
    except Exception as exc:  # pydantic 入参不一致等：契约已复验仍失败 → 诚实失败
        raise SkillRunError("query_failed", node_id=node_id,
                            detail=type(exc).__name__) from exc
    return {"status": result.status, "data": result.data,
            "page": result.page.model_dump()}


def _summary(value: Any, limit: int = 400) -> str:
    text = json.dumps(value, ensure_ascii=False, default=str)
    return text[:limit]


def _tool_input_summary(tool: str, arguments: Any) -> str:
    """工具入参安全摘要（R3.5）：只记工具名与参数键名。

    绑定后的参数原文（业务值、他人标识、潜在凭据）不落运行步骤行、
    不出现在本人运行详情；执行内容本身以问题行/输出等既有事实源为准。
    """
    keys = ",".join(sorted(arguments)) if isinstance(arguments, Mapping) else ""
    return f"tool={tool} args={keys}"


def _guard_step(ctx: RunContext, nid: str, node_type: str, fn):
    """节点守卫：running 先落行；取消收敛 cancelled（不是失败）；
    SkillRunError 收敛为 failed 步骤（错误码随行）。"""
    def wrapper(state: SkillRunState) -> SkillRunState:
        if _cancel_requested(ctx.run_id):
            raise SkillRunCancelled()
        record_step(ctx.run_id, nid, node_type, "running")
        try:
            return fn(state)
        except SkillRunError as exc:
            record_step(ctx.run_id, nid, node_type, "failed",
                        error=exc.as_error())
            raise
    return wrapper


def _tool_node_fn(ctx: RunContext, node: dict):
    nid, tool = node["id"], node["tool"]

    def fn(state: SkillRunState) -> SkillRunState:
        arguments = _bind(ctx, node["arguments"], state, node_id=nid)
        record_step(ctx.run_id, nid, "tool", "running",
                    input_summary=_tool_input_summary(tool, arguments))
        envelope = _execute_query(ctx, state, node_id=nid, tool=tool,
                                  arguments=arguments)
        record_step(ctx.run_id, nid, "tool", "succeeded",
                    output_summary=f"status={envelope['status']} "
                                   f"rows={len(envelope['data'])}")
        return {"steps": {**state.get("steps", {}), nid: envelope},
                "path": [*state.get("path", []), nid]}

    return fn


def _condition_node_fn(ctx: RunContext, node: dict):
    nid = node["id"]

    def fn(state: SkillRunState) -> SkillRunState:
        taken = _evaluate(ctx, node["test"], state, node_id=nid)
        record_step(ctx.run_id, nid, "condition", "succeeded",
                    output_summary=f"branch={'true' if taken else 'false'}")
        return {"path": [*state.get("path", []), nid]}

    return fn


def _evaluate(ctx: RunContext, test: dict, state: SkillRunState, *,
              node_id: str) -> bool:
    try:
        return evaluate_condition(test, inputs=state["inputs"],
                                  steps=state.get("steps", {}))
    except BindingError as exc:
        raise SkillRunError("binding_failed",
                            detail=f"{exc.code}@{exc.config_path}",
                            node_id=node_id) from exc


def _output_node_fn(ctx: RunContext, node: dict):
    nid = node["id"]

    def fn(state: SkillRunState) -> SkillRunState:
        value = _bind(ctx, node["value"], state, node_id=nid)
        record_step(ctx.run_id, nid, "output", "succeeded",
                    output_summary=_summary(value))
        return {"final": value, "done": True,
                "path": [*state.get("path", []), nid]}

    return fn


# ---------------------------------------------------------------- ask_user


def _question_id(run_id: str, node_id: str, sequence_no: int) -> str:
    digest = hashlib.sha256(f"{node_id}#{sequence_no}".encode()).hexdigest()[:16]
    return f"{run_id}:{digest}"


def _ask_sequence(state: SkillRunState, node_id: str) -> int:
    """问题序号 = 检查点中该执行点的确定位置（path 内该节点完成次数 + 1）。

    F2/问题 11：不再按数据库最大序号自增——恢复重放会重算序号产生幻影
    问题行（原问题未解决、新问题被回答）。path 随检查点持久化：首次执行
    与任何重放/接管都取同一序号（节点未完成不入 path）；循环保留同一节点
    的多次提问按完成次数递增。
    """
    return 1 + sum(1 for visited in (state.get("path") or [])
                   if visited == node_id)


def _question_options(node: dict) -> dict | None:
    if node["kind"] == "selection":
        return {"choices": [o["value"] for o in node["options"]],
                "items": [{"value": o["value"], "label": o["label"]}
                          for o in node["options"]]}
    return None


def _ensure_question(ctx: RunContext, node: dict, sequence_no: int, *,
                     action: dict | None) -> tuple[str, bool]:
    """幂等建问题行；返回 (question_id, 新建?)。重放查回同一问题。"""
    qid = _question_id(ctx.run_id, node["id"], sequence_no)
    session = _new_session()
    try:
        try:
            session.add(UserQuestion(
                id=qid, run_id=ctx.run_id, node_id=node["id"],
                sequence_no=sequence_no, owner_user_id=ctx.actor_user,
                kind=_QUESTION_KINDS[node["kind"]],
                question_text=node["question"],
                options=_question_options(node),
                response_schema=node["response_schema"],
                action=action, snapshot_hash=ctx.snapshot.content_hash,
                interrupt_id=f"{node['id']}:{sequence_no}", status="open"))
            session.commit()
            return qid, True
        except IntegrityError:
            session.rollback()
            existing = session.execute(
                select(UserQuestion).where(UserQuestion.id == qid)
            ).scalar_one_or_none()
            if existing is None:
                raise
            return qid, False
    finally:
        session.close()


def _mark_question_answered(question_id: str, answer: Any) -> None:
    session = _new_session()
    try:
        session.execute(
            update(UserQuestion)
            .where(UserQuestion.id == question_id, UserQuestion.status == "open")
            .values(status="answered", answer={"value": answer},
                    answered_at=dt.datetime.utcnow())
        )
        session.commit()
    finally:
        session.close()


def _load_question(question_id: str) -> UserQuestion | None:
    session = _new_session()
    try:
        return session.execute(
            select(UserQuestion).where(UserQuestion.id == question_id)
        ).scalar_one_or_none()
    finally:
        session.close()


def _validate_answer(node: dict, answer: Any) -> bool:
    """答案与节点声明一致才算有效（accept 侧与节点重放双重校验）。"""
    kind = node["kind"]
    if kind == "selection":
        return isinstance(answer, str) and answer in {
            o["value"] for o in node["options"]}
    if kind == "confirmation":
        return isinstance(answer, bool)
    try:
        return Draft202012Validator(node["response_schema"]).is_valid(answer)
    except Exception:
        return False


def _ask_node_fn(ctx: RunContext, node: dict):
    nid, kind = node["id"], node["kind"]

    def fn(state: SkillRunState) -> SkillRunState:
        # 确认动作先绑定成快照（问的是什么就确认什么），只允许注册的查询工具
        action_snapshot: dict | None = None
        if kind == "confirmation":
            name = node["action"]["name"]
            if name not in _ALLOWED_ACTION_TOOLS or name not in ctx.contracts:
                raise SkillRunError("unknown_action", node_id=nid,
                                    detail=f"action={name!r}")
            action_snapshot = {
                "name": name,
                "params": _bind(ctx, node["action"]["params"], state, node_id=nid)}
        sequence_no = _ask_sequence(state, nid)
        qid, created = _ensure_question(ctx, node, sequence_no,
                                        action=action_snapshot)
        options = _question_options(node)
        if created or not event_exists(ctx.run_id, "user_question",
                                       question_id=qid):
            emit_event(ctx.run_id, "user_question", run_id=ctx.run_id, payload={
                "question_id": qid, "node_id": nid, "kind": kind,
                "question": node["question"], "options": options,
                # R2.4：事件与问题行/运行详情同构，携带答案结构
                "response_schema": node["response_schema"],
                "action": question_action_summary(action_snapshot)})  # F4/R-01
        answer = interrupt({"question_id": qid, "node_id": nid, "kind": kind})
        if not _validate_answer(node, answer):
            raise SkillRunError("invalid_answer", node_id=nid,
                                detail=_summary(answer, 80))
        _mark_question_answered(qid, answer)
        if not event_exists(ctx.run_id, "user_question_resolved",
                            question_id=qid):
            emit_event(ctx.run_id, "user_question_resolved", run_id=ctx.run_id,
                       payload={"question_id": qid, "answer": {"value": answer}})
        summary = f"answer={_summary(answer, 80)}"
        if kind == "confirmation" and answer is True:
            # 执行确认的动作：以问题行内的确认快照为准（不是当前配置），
            # 复用同一执行通道（契约复验 + 授权复查）
            question = _load_question(qid)
            confirmed = (question.action if question else None) or action_snapshot
            if confirmed is None:
                raise SkillRunError("confirm_snapshot_missing", node_id=nid)
            result = _execute_query(ctx, state, node_id=nid,
                                    tool=confirmed["name"],
                                    arguments=confirmed["params"])
            summary += (f"; action status={result['status']} "
                        f"rows={len(result['data'])}")
        if kind == "confirmation" and answer is False and "on_reject" not in node:
            # R-03/F2：契约允许省略拒绝分支——拒绝是明确的取消（不执行待
            # 确认动作、不伪造输出），复用统一取消收敛；不是失败。
            raise SkillRunCancelled()
        record_step(ctx.run_id, nid, "ask_user", "succeeded",
                    output_summary=summary)
        return {"steps": {**state.get("steps", {}), nid: answer},
                "path": [*state.get("path", []), nid]}

    return fn


def build_app(saver, ctx: RunContext):
    """把快照中的流程定义编译为 LangGraph 执行图（节点工厂闭包持上下文）。"""
    graph = StateGraph(SkillRunState)
    nodes = {node["id"]: node for node in ctx.definition["nodes"]}
    for nid, node in nodes.items():
        if node["type"] == "tool":
            fn = _tool_node_fn(ctx, node)
        elif node["type"] == "condition":
            fn = _condition_node_fn(ctx, node)
        elif node["type"] == "ask_user":
            fn = _ask_node_fn(ctx, node)
        elif node["type"] == "output":
            fn = _output_node_fn(ctx, node)
        else:  # 校验器已保证类型合法；此处防御
            raise SkillRunError("unknown_node_type", node_id=nid,
                                detail=node.get("type", ""))
        graph.add_node(nid, _guard_step(ctx, nid, node["type"], fn))
    graph.add_edge(START, ctx.definition["entry"])
    for nid, node in nodes.items():
        kind = node["type"]
        if kind == "tool":
            graph.add_edge(nid, node["next"])
        elif kind == "condition":
            def condition_route(state, _node=node):
                return _node["true"] if _evaluate(
                    ctx, _node["test"], state, node_id=_node["id"]) else _node["false"]
            graph.add_conditional_edges(nid, condition_route,
                                        {node["true"]: node["true"],
                                         node["false"]: node["false"]})
        elif kind == "ask_user":
            if node["kind"] == "information":
                graph.add_edge(nid, node["next"])
            elif node["kind"] == "selection":
                def selection_route(state, _nid=nid):
                    return state["steps"][_nid]
                graph.add_conditional_edges(
                    nid, selection_route,
                    {value: target for value, target in node["routes"].items()})
            else:  # confirmation
                if "on_reject" in node:
                    def confirm_route(state, _node=node, _nid=nid):
                        return (_node["on_accept"] if state["steps"][_nid]
                                else _node["on_reject"])
                    graph.add_conditional_edges(
                        nid, confirm_route,
                        {node["on_accept"]: node["on_accept"],
                         node["on_reject"]: node["on_reject"]})
                else:
                    # 契约允许省略拒绝分支（问题 10/R-03）：拒绝在节点内收敛
                    # 取消（SkillRunCancelled），图只需同意侧的固定边。
                    graph.add_edge(nid, node["on_accept"])
        elif kind == "output":
            graph.add_edge(nid, END)
    return graph.compile(checkpointer=saver)


# ---------------------------------------------------------------- 执行收敛


def _thread_config(run_id: str) -> dict:
    return {"configurable": {"thread_id": f"skill-run-{run_id}"}}


def _pending_payloads(app, run_id: str) -> list[dict]:
    """checkpoint 当前待恢复的 interrupt 载荷（问题）。"""
    snapshot = app.get_state(_thread_config(run_id))
    if not snapshot.next:
        return []
    return [i.value for task in snapshot.tasks for i in (task.interrupts or [])
            if isinstance(i.value, dict) and "question_id" in i.value]


def _graph_values(app, run_id: str) -> dict:
    return app.get_state(_thread_config(run_id)).values or {}


def _persist_path(run_id: str, values: dict) -> None:
    path = values.get("path") or []
    session = _new_session()
    try:
        session.execute(
            update(Run).where(Run.id == run_id).values(executed_path=list(path)))
        session.commit()
    finally:
        session.close()


def _finalize(run_id: str, values: dict) -> dict:
    """收敛 succeeded（幂等：run_finished 只发一次；路径随终态落库）。"""
    final = values.get("final")
    set_run(run_id, status="succeeded", output=final, finished=True)
    _persist_path(run_id, values)
    if not event_exists(run_id, "run_finished", status="succeeded"):
        # F3/问题 6：终态完成事件按（运行, 终态）去重，唯一约束兜底并发补写
        emit_event(run_id, "run_finished", run_id=run_id,
                   payload={"status": "succeeded"}, dedup_key="succeeded")
    _wake_parent_if_any(run_id)
    return {"run_id": run_id, "status": "succeeded", "output": final}


def _cancel_requested(run_id: str) -> bool:
    session = _new_session()
    try:
        return session.execute(
            select(Run.cancel_requested_at).where(Run.id == run_id)
        ).scalar_one_or_none() is not None
    finally:
        session.close()


def _finalize_cancelled(run_id: str, app=None) -> dict:
    """收敛 cancelled（节点边界发现取消请求）：不是失败，不伪造输出。

    F2/问题 12：执行路径更新与运行状态更新同一事务——先读图（不持锁），
    拿到行锁后在同一会话内写 executed_path、作废开放问题、置终态并一次
    提交；不再持锁期间另开会话更新同一行（同步自等待到锁超时）。
    终态事件按存在性守卫发布：崩溃窗口（终态已落库、事件未发布）重试时
    补发，其余路径不重复。子运行唤醒入队带幂等键，重复调用安全。
    """
    path: list[str] | None = None
    if app is not None:  # 先读图：持锁期间不再有第二会话/第二事务
        path = list((_graph_values(app, run_id) or {}).get("path") or [])
    event_pending = False
    session = _new_session()
    try:
        run = session.execute(
            select(Run).where(Run.id == run_id).with_for_update()).scalar_one()
        if run.status not in ("succeeded", "failed", "cancelled"):
            if path is not None:
                run.executed_path = path  # 同一行、同一事务
            for question in session.execute(
                    select(UserQuestion).where(
                        UserQuestion.run_id == run_id,
                        UserQuestion.status == "open")).scalars():
                question.status = "cancelled"
            run.status, run.finished_at = "cancelled", func.now()
            event_pending = True
        elif run.status == "cancelled":
            event_pending = True  # 崩溃窗口重试：补发缺失的终态事件
        session.commit()
    finally:
        session.close()
    if event_pending and not event_exists(
            run_id, "run_finished", status="cancelled"):
        emit_event(run_id, "run_finished", run_id=run_id,
                   payload={"status": "cancelled"}, dedup_key="cancelled")
    _wake_parent_if_any(run_id)
    return {"run_id": run_id, "status": "cancelled"}


def _fail(run_id: str, app, exc: SkillRunError) -> dict:
    """终态失败：错误码 + 节点 + 已执行路径落库，不伪造输出。"""
    _persist_path(run_id, _graph_values(app, run_id))
    session = _new_session()
    try:
        fail_run_with_error(session, run_id, code=exc.code,
                            payload=exc.as_error())
        session.commit()
    finally:
        session.close()
    _wake_parent_if_any(run_id)
    return {"run_id": run_id, "status": "failed", "error": exc.as_error()}


def _after_invoke(run_id: str, app) -> dict:
    """invoke 之后：停在 interrupt → waiting_user；否则按终态收敛。"""
    payloads = _pending_payloads(app, run_id)
    if payloads:
        for payload in payloads:  # 节点先落库再 interrupt；问题行必须存在
            if _load_question(payload["question_id"]) is None:
                raise RuntimeError("停在 interrupt 但问题行缺失")
        set_run(run_id, status="waiting_user")
        _persist_path(run_id, _graph_values(app, run_id))
        return {"run_id": run_id, "status": "waiting_user",
                "questions": payloads, "interrupt_count": len(payloads)}
    values = _graph_values(app, run_id)
    if not values.get("done"):
        raise RuntimeError("图执行结束但没有产出 output")
    return _finalize(run_id, values)


def _invoke_and_settle(app, run_id: str, *, resume: Any = None,
                       fresh: SkillRunState | None = None) -> dict:
    """一次图推进并收敛；SkillRunError → failed、取消 → cancelled
    （都不向 Worker 逃逸为崩溃任务）。"""
    try:
        if resume is not None:
            app.invoke(Command(resume=resume), _thread_config(run_id))
        elif fresh is not None:
            app.invoke(fresh, _thread_config(run_id))
        else:
            app.invoke(None, _thread_config(run_id))  # 中途崩溃后的续跑
    except SkillRunError as exc:
        return _fail(run_id, app, exc)
    except SkillRunCancelled:
        return _finalize_cancelled(run_id, app)
    return _after_invoke(run_id, app)


# ---------------------------------------------------------------- Worker 入口


def execute_skill_run_job(saver, session: Session, job) -> dict:
    """执行 skill_run 任务：对账 → 全新执行（幂等可崩溃恢复）。

    对账顺序（同 P02 最小运行器）：终态回放 → 已停 interrupt 收敛 waiting_user
    → 图已完成收敛 succeeded → 问题已回答（推进权在恢复任务）→ 授权复查 → 执行。
    """
    run_id = json.loads(job.payload)["run_id"]
    run = session.execute(
        select(Run).where(Run.id == run_id).with_for_update()).scalar_one()
    if run.status in ("succeeded", "cancelled", "failed"):
        session.commit()
        return {"run_id": run_id, "status": run.status, "output": run.output,
                "error": run.error, "replayed": True}
    try:
        ctx = load_context(run)
        app = build_app(saver, ctx)
    except SkillRunError as exc:
        fail_run_with_error(session, run_id, code=exc.code, payload=exc.as_error())
        session.commit()
        return {"run_id": run_id, "status": "failed", "error": exc.as_error()}

    if run.cancel_requested_at is not None:
        # 崩溃窗口补偿：取消请求已落但节点边界还没收敛（先释放行锁再收敛）
        session.commit()
        return _finalize_cancelled(run_id, app)

    payloads = _pending_payloads(app, run_id)
    if payloads:
        if run.status != "waiting_user":
            session.execute(update(Run).where(Run.id == run_id)
                            .values(status="waiting_user"))
            session.commit()
            _persist_path(run_id, _graph_values(app, run_id))
        else:
            session.commit()
        return {"run_id": run_id, "status": "waiting_user",
                "questions": payloads, "recovered": True}
    values = _graph_values(app, run_id)
    if values.get("done"):
        session.commit()
        return {**_finalize(run_id, values), "recovered": True}
    answered = session.execute(
        select(func.count()).select_from(UserQuestion).where(
            UserQuestion.run_id == run_id,
            UserQuestion.status.in_(("answered", "cancelled")))
    ).scalar_one()
    if answered:
        session.commit()  # 推进权在恢复任务
        return {"run_id": run_id, "status": run.status, "noop": True}
    if get_actor_scope(run.owner_user_id) is None:
        fail_run_with_error(session, run_id, code="actor_unavailable")
        session.commit()
        return {"run_id": run_id, "status": "failed",
                "error": {"code": "actor_unavailable"}}
    session.execute(update(Run).where(Run.id == run_id).values(status="running"))
    session.commit()

    if not event_exists(run_id, "run_started"):
        emit_event(run_id, "run_started", run_id=run_id, payload={
            "kind": RUN_KIND, "mode": run.mode,
            "skill_id": ctx.snapshot.skill_id,
            "workflow_id": ctx.snapshot.workflow_id,
            "protocol_version": ctx.snapshot.protocol_version,
            "executor_version": EXECUTOR_VERSION,
            "content_hash": ctx.snapshot.content_hash})
    return _invoke_and_settle(
        app, run_id,
        fresh=SkillRunState(run_id=run_id, actor_user=run.owner_user_id,
                            inputs=run.inputs or {}, steps={}, path=[]))


def _finalize_upgrade_aborted(run_id: str, exc: SkillRunError) -> None:
    """不兼容技能快照恢复的升级中止收敛（R2.5）。

    收敛口径：运行终态取消（error 携带 reason=具体不兼容码）、开放问题
    失效、run_finished 事件一次、父任务唤醒一次；不伪造输出、不回滚已
    发生步骤，历史已完成运行不动。与 _finalize_cancelled 同构：行锁内
    同一事务写状态与问题失效，事件按存在性守卫补发（崩溃窗口重试安全）。
    """
    session = _new_session()
    try:
        run = session.execute(
            select(Run).where(Run.id == run_id).with_for_update()).scalar_one()
        if run.status not in ("succeeded", "failed", "cancelled"):
            for question in session.execute(
                    select(UserQuestion).where(
                        UserQuestion.run_id == run_id,
                        UserQuestion.status == "open")).scalars():
                question.status = "cancelled"
            run.status, run.finished_at = "cancelled", func.now()
            run.error = {"code": "upgrade_aborted", "reason": exc.code,
                         "detail": (exc.detail or exc.node_id or "")[:180]}
        session.commit()
    finally:
        session.close()
    if not event_exists(run_id, "run_finished", status="cancelled"):
        emit_event(run_id, "run_finished", run_id=run_id,
                   payload={"status": "cancelled", "reason": "upgrade_aborted"},
                   dedup_key="cancelled")
    _wake_parent_if_any(run_id)


def execute_skill_resume_job(saver, session: Session, job) -> str:
    """执行 skill_resume 任务：只有"有效 interrupt"才恢复（同 P02-05 语义）。

    返回 executed / already_done / cancelled / failed_noop / actor_unavailable /
    upgrade_aborted / invalid_interrupt。running 是上次恢复被中断的窗口：
    答案未消费幂等重放、图已完成收敛 succeeded、停在中途从 checkpoint 续跑。
    """
    payload = json.loads(job.payload)
    run_id: str = payload["run_id"]
    question_id: str = payload["question_id"]
    answer = payload["answer"]

    run = session.execute(select(Run).where(Run.id == run_id)).scalar_one()
    if run.status == "succeeded":
        return "already_done"
    if run.status == "cancelled":
        return "cancelled"
    if run.status == "failed":
        return "failed_noop"
    if run.cancel_requested_at is not None:
        # 取消请求已落：不消费答案，收敛 cancelled（崩溃窗口补偿）
        session.commit()
        _finalize_cancelled(run_id)
        return "cancelled"
    if get_actor_scope(run.owner_user_id) is None:
        fail_run_with_error(session, run_id, code="actor_unavailable",
                            payload={"question_id": question_id})
        session.commit()
        return "actor_unavailable"

    try:
        ctx = load_context(run)
        app = build_app(saver, ctx)
    except SkillRunError as exc:
        if exc.code not in INCOMPATIBLE_CODES:
            raise  # 瞬时/执行期错误：维持 Worker 重试语义，不在此收敛
        # R2.5：快照与执行器/协议/契约不兼容是确定性不可恢复——立即升级
        # 中止（终态取消 + 问题失效 + 父唤醒一次），不反复重试、不残留等待
        _finalize_upgrade_aborted(run_id, exc)
        return "upgrade_aborted"
    pending = [p for p in _pending_payloads(app, run_id)
               if p.get("question_id") == question_id]

    if run.status == "waiting_user":
        if not pending:
            fail_run_with_error(session, run_id, code="invalid_interrupt",
                                payload={"question_id": question_id})
            session.commit()
            return "invalid_interrupt"
        set_run(run_id, status="running")
        _invoke_and_settle(app, run_id, resume=answer)
        return "executed"

    if run.status != "running":
        raise AnswerRejected(f"运行状态 {run.status} 不可恢复")
    if pending:
        _invoke_and_settle(app, run_id, resume=answer)
        return "executed"
    values = _graph_values(app, run_id)
    if values.get("done"):
        _finalize(run_id, values)
        return "executed"
    _invoke_and_settle(app, run_id)  # 中途崩溃：从 checkpoint 续跑
    return "executed"


# ---------------------------------------------------------------- 答案与取消


def accept_skill_answer(session: Session, *, run_id: str, question_id: str,
                        owner_user_id: str, answer: Any) -> dict:
    """接受技能运行的问题答案：校验 → 问题 answered + 恢复任务入队（同一事务）。

    答案规范：selection 须为选项之一；confirmation 须为布尔；information 须
    符合 response_schema。同答案重复提交幂等；不同答案冲突拒绝。
    """
    question = session.execute(
        select(UserQuestion).where(UserQuestion.id == question_id).with_for_update()
    ).scalar_one_or_none()
    if question is None:
        raise AnswerRejected("问题不存在")
    if question.run_id != run_id:
        raise AnswerRejected("问题不属于该运行")
    ensure_owned(owner_user_id=question.owner_user_id, actor_user_id=owner_user_id,
                 what="问题", exc_factory=AnswerRejected)
    if get_actor_scope(owner_user_id) is None:
        raise AnswerRejected("账号已停用或授权已收回，不能提交答案")
    _check_answer_value(question, answer)
    # F4/决策 8：历史确认问题缺动作快照——同意没有可执行依据（执行侧
    # confirm_snapshot_missing 会 fail-closed），入口即拒绝，只读口径。
    if (question.kind == "confirmation" and answer is True
            and not question.action):
        raise AnswerRejected(
            "该确认问题缺少动作快照（历史数据），无法执行确认；可拒绝或停止运行")

    if question.status == "answered":
        current = (question.answer or {}).get("value")
        if answer_value_equal(current, answer):  # F4/决策 6：布尔≠数字
            return {"status": "duplicate", "question_id": question_id}
        raise AnswerConflict("该问题已用不同答案回答")
    if question.status != "open":
        raise AnswerRejected(f"问题状态 {question.status} 不可接受答案")

    run = session.execute(
        select(Run).where(Run.id == run_id).with_for_update()).scalar_one()
    ensure_owned(owner_user_id=run.owner_user_id, actor_user_id=owner_user_id,
                 what="运行", exc_factory=AnswerRejected)
    if run.status != "waiting_user":
        raise AnswerRejected(f"运行状态 {run.status} 不可接受答案")

    session.execute(
        UserQuestion.__table__.update()
        .where(UserQuestion.id == question_id)
        .values(status="answered", answer={"value": answer},
                answered_at=dt.datetime.utcnow())
    )
    try:
        job = enqueue_job_in_tx(
            session, kind=RESUME_JOB,
            payload=json.dumps({"run_id": run_id, "question_id": question_id,
                                "answer": answer}, ensure_ascii=False),
            run_id=run_id, idempotency_key=f"skill-resume:{question_id}")
        session.commit()
    except IntegrityError:
        # 并发双提交：恢复任务幂等键兜底拒绝 → 按问题行收敛为 duplicate/冲突
        session.rollback()
        fresh = session.execute(
            select(UserQuestion).where(UserQuestion.id == question_id)
        ).scalar_one()
        if fresh.status == "answered":
            if fresh.answer == {"value": answer}:
                return {"status": "duplicate", "question_id": question_id}
            raise AnswerConflict("该问题已用不同答案回答")
        raise
    return {"status": "accepted", "question_id": question_id, "job_id": job.id}


def _check_answer_value(question: UserQuestion, answer: Any) -> None:
    try:
        json.dumps(answer, ensure_ascii=True, allow_nan=False)
    except (TypeError, ValueError) as exc:
        raise AnswerRejected("答案必须是有限、无循环的 JSON 数据") from exc
    if question.kind == "choice":
        choices = (question.options or {}).get("choices", [])
        if not isinstance(answer, str) or answer not in choices:
            raise AnswerRejected(f"答案必须是 {choices} 之一")
    elif question.kind == "confirmation":
        if not isinstance(answer, bool):
            raise AnswerRejected("确认答案必须是 true/false")
    else:  # information：按流程声明的受限 response_schema 校验
        try:
            valid = Draft202012Validator(
                question.response_schema or {}).is_valid(answer)
        except Exception:
            valid = False
        if not valid:
            raise AnswerRejected("答案不符合问题声明的响应结构")


def list_run_steps(session: Session, *, run_id: str) -> list[RunStep]:
    return session.execute(
        select(RunStep).where(RunStep.run_id == run_id)
        .order_by(RunStep.order_index)).scalars().all()
