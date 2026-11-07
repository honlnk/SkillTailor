"""P05-02 agent 工具接入：query_database / ask_user 与当前用户裁剪的资源说明。

- query_database：模型只控制结构化参数（资源/字段/过滤/排序/分页），datasource
  服务端固定；执行走 P01-04 唯一入口（授权条件在入口内编译，越权即压空）。
  校验/越权/网关错误转成结构化 JSON 结果回给模型——错误也是该调用的结果，
  模型据此如实告知用户，不臆造数据。
- ask_user：缺参/需要用户选择时经 langgraph interrupt 暂停图，等待用户回答；
  on_question 钩子在 interrupt 前调用（重要状态先持久化再通知，P05-03 接入）。
- 资源说明按 ActorScope 裁剪：受限用户明确哪些资源/字段可查、范围外查询返回
  空结果；说明只含目录登记内容，不含表名/连接串。
- 计量 chat 适配器把统一执行入口包成 agent 循环的同步 chat 闭包：首轮固定
  配置修订，后续轮复用同一 pinned（子运行继承，不受指针切换影响）；每轮
  step_ref=agent-round-N，全部 attempt 照常落 model_calls。
- 节点均为同步函数，在 Worker 线程（无事件循环）中执行；适配器内部用
  asyncio.run 驱动异步入口——不要在已运行的事件循环线程里调用本模块图。
"""

from __future__ import annotations

import asyncio
import json
from typing import Callable

from langgraph.types import interrupt
from pydantic import ValidationError

from app.infrastructure.errors import AppError
from app.modules.agent.loop import AgentTurnResult, ToolExecutor
from app.modules.models.chat_runner import execute_metered_call
from app.modules.models.model_entry import CallContext, PinnedModelConfig
from app.modules.runtime.records import NO_ANSWER, question_row_answer
from app.modules.tools.authorization import ActorScope
from app.modules.tools.data_catalog import FilterOp, get_datasource
from app.modules.tools.query_database import (
    QueryDatabaseInput,
    run_query_database,
)

QUERY_TOOL = "query_database"
ASK_TOOL = "ask_user"
RUN_WORKFLOW_TOOL = "run_workflow"
DEFAULT_DATASOURCE = "demo-business"

#: 首版八个 Agent 工具名（计划 2.3 节；P08-10 全部注册）。与 api-client
#: contracts.ts 的 TOOL_NAMES 保持一致，不额外增加同义业务查询/通用文件/
#: 后台管理工具——有回归测试锁定两侧集合相等。
TOOL_NAMES = (
    QUERY_TOOL,
    ASK_TOOL,
    "manage_workflows",
    "validate_workflow",
    RUN_WORKFLOW_TOOL,
    "browse_skill_repository",
    "install_skill",
    "upload_skill",
)

INVALID_ARGUMENTS = "invalid_arguments"
MISSING_QUESTION = "missing_question"
INVALID_CHOICES = "invalid_choices"
MISSING_SKILL_ID = "missing_skill_id"


def _out(payload: dict) -> str:
    return json.dumps(payload, ensure_ascii=False)


# ---------------------------------------------------------------- 工具 Schema


def _query_tool_schema() -> dict:
    datasource = get_datasource(DEFAULT_DATASOURCE)
    available = [r for r in datasource.resources if r.available]
    return {
        "type": "function",
        "function": {
            "name": QUERY_TOOL,
            "description": (
                "查询业务数据库并返回行数据。资源、字段、过滤条件必须来自系统说明"
                "列出的目录；超出授权范围的行不会返回（可能得到空结果）。"
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "resource": {
                        "type": "string",
                        "enum": [r.name for r in available],
                        "description": "要查询的资源名（见系统说明）",
                    },
                    "filters": {
                        "type": "array",
                        "description": "过滤条件，字段与运算符以系统说明为准",
                        "items": {
                            "type": "object",
                            "properties": {
                                "field": {"type": "string"},
                                "op": {
                                    "type": "string",
                                    "enum": [op.value for op in FilterOp],
                                },
                                "value": {
                                    "description": "op 的比较值；is_null/is_not_null 可省略"
                                },
                            },
                            "required": ["field", "op"],
                            "additionalProperties": False,
                        },
                    },
                    "fields": {
                        "type": "array",
                        "items": {"type": "string"},
                        "description": "返回的字段，省略则返回全部",
                    },
                    "order_by": {"type": "string"},
                    "order_dir": {"type": "string", "enum": ["asc", "desc"]},
                    "limit": {"type": "integer", "minimum": 1, "maximum": 200},
                    "offset": {"type": "integer", "minimum": 0},
                },
                "required": ["resource"],
                "additionalProperties": False,
            },
        },
    }


def _ask_user_tool_schema() -> dict:
    return {
        "type": "function",
        "function": {
            "name": ASK_TOOL,
            "description": (
                "向用户提问以补齐缺失参数或在方案间做选择。问题必须具体、一次只问"
                "一件事；提供 choices 时用户只能从中选择。"
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "question": {"type": "string", "description": "要问用户的问题"},
                    "choices": {
                        "type": "array",
                        "items": {"type": "string"},
                        "description": "可选答案列表；开放性问题省略",
                    },
                },
                "required": ["question"],
                "additionalProperties": False,
            },
        },
    }


def _run_workflow_tool_schema() -> dict:
    return {
        "type": "function",
        "function": {
            "name": RUN_WORKFLOW_TOOL,
            "description": (
                "运行一个已保存的个人技能（固定流程）：按技能定义执行查询、分支"
                "与提问，返回该技能运行的最终输出或错误。技能内容在启动时锁定，"
                "返回的运行状态是业务执行结果；等待期间该调用会暂停，直到子运行"
                "成功、失败或取消后回填结果。"
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "skill_id": {
                        "type": "string",
                        "description": "技能 ID（见系统说明的可用技能列表）",
                    },
                    "inputs": {
                        "type": "object",
                        "description": "技能输入，须符合该技能声明的输入结构",
                    },
                    "mode": {
                        "type": "string",
                        "enum": ["formal", "trial"],
                        "description": "formal=正式运行（默认）；trial=试运行（草稿快照）",
                    },
                },
                "required": ["skill_id", "inputs"],
                "additionalProperties": False,
            },
        },
    }


def build_tool_schemas() -> list[dict]:
    """agent 可用的工具 Schema（OpenAI function 格式，传给模型入口）。

    P07-01 起包含技能管理工具（manage_workflows/validate_workflow），
    P08-10 起补齐仓库三工具（browse_skill_repository/install_skill/
    upload_skill）——首版八个工具全部注册（计划 2.3 节）。延迟导入：
    skill_tools/repository_tools 依赖服务层，skills 契约注册表又导入本模块。
    """
    from app.modules.agent.repository_tools import build_repository_tool_schemas
    from app.modules.agent.skill_tools import build_skill_tool_schemas

    return ([_query_tool_schema(), _ask_user_tool_schema(),
             _run_workflow_tool_schema()]
            + build_skill_tool_schemas() + build_repository_tool_schemas())


# ---------------------------------------------------------------- 资源说明


def build_resource_prompt(actor: ActorScope) -> str:
    """当前用户裁剪后的资源说明（进系统提示；只含目录登记内容）。"""
    datasource = get_datasource(DEFAULT_DATASOURCE)
    lines = [f"数据源 {datasource.title}（{datasource.description}）可用资源："]
    for resource in datasource.resources:
        if not resource.available:
            continue
        fields = ", ".join(
            f"{f.name}({f.type.value}:"
            + (",".join(op.value for op in f.allowed_ops()) if f.filterable else "不可筛选")
            + ")"
            for f in resource.fields
        )
        lines.append(f"- {resource.name}：{resource.title}。{resource.description}")
        lines.append(f"  字段：{fields}")
    if actor.unrestricted:
        lines.append("你的数据访问不受范围限制（管理员）。")
    else:
        lines.append(
            "你的查询按授权范围裁剪：orders/customers/tickets 仅限授权客户，"
            "order_details 仅限名下订单；范围外的行不会返回（查询可能为空结果，"
            "这是正常现象，如实告知即可）。products/inventory_snapshot 为全局只读。"
        )
    return "\n".join(lines)


def build_system_prompt(actor: ActorScope, skills_prompt: str = "") -> str:
    return (
        "你是业务数据助手。回答必须基于 query_database 的真实查询结果："
        "查不到就说查不到，绝不编造数据或字段值。用户请求缺少必要参数（如订单号）、"
        "或在多种做法之间需要用户选择时，用 ask_user 提问，不要假设。"
        "查询结果为空时如实说明可能是无数据或超出授权范围。\n\n"
        + build_resource_prompt(actor)
        + ("\n\n" + skills_prompt if skills_prompt else "")
    )


# ---------------------------------------------------------------- 执行器


def await_question_answer(payload: dict, question_id: str | None):
    """等用户回答；答案以问题行为准，interrupt 只是暂停信号（F4）。

    同批多个 interrupt（如共享确认后跟提问）跨轮恢复时，恢复入口先
    update_state 重置段时钟会连带重置任务 scratchpad——恢复值会错位送到
    批内第一个 interrupt 调用点（详见 runtime.records.question_row_answer）。
    因此不信任 interrupt 返回值：问题行已答直接取值返回；未答先挂起；
    interrupt 意外返回（错位值被本调用点消费）且问题行仍未答时，再挂起
    一次等待本题自己的答案（此时无更多恢复值，第二次必抛 GraphInterrupt）。
    """
    answer = question_row_answer(question_id)
    if answer is not NO_ANSWER:
        return answer
    interrupt(payload)  # 无恢复值时抛 GraphInterrupt 挂起
    answer = question_row_answer(question_id)
    if answer is not NO_ANSWER:
        return answer  # 正常恢复：答案先落问题行，恢复值只是触发信号
    interrupt(payload)  # 错位值已被上一调用消费：再次挂起等本题答案
    raise AssertionError("第二次 interrupt 应当挂起本任务")  # pragma: no cover


def make_query_executor(actor: ActorScope) -> ToolExecutor:
    """query_database 执行器：结构化错误回填为该调用的结果，不抛出终止循环。"""

    def executor(name: str, arguments: str, call_id: str = "") -> str:
        try:
            args = json.loads(arguments or "{}")
        except json.JSONDecodeError:
            return _out({"error": INVALID_ARGUMENTS, "detail": "参数不是合法 JSON"})
        if not isinstance(args, dict):
            return _out({"error": INVALID_ARGUMENTS, "detail": "参数必须是对象"})
        args.setdefault("datasource", DEFAULT_DATASOURCE)
        try:
            inp = QueryDatabaseInput(**args)
        except ValidationError as exc:
            issues = [
                f"{'.'.join(str(p) for p in e.get('loc', ()))}: {e.get('msg')}"
                for e in exc.errors()[:5]
            ]
            return _out({"error": "query_validation_failed", "issues": issues})
        try:
            result = asyncio.run(run_query_database(inp, actor=actor))
        except AppError as exc:
            return _out({"error": exc.code, "message": exc.message})
        return result.model_dump_json()

    return executor


def make_ask_user_executor(
    *,
    on_question: Callable[[dict], None] | None = None,
    question_id_for: Callable[[str], str] | None = None,
) -> ToolExecutor:
    """ask_user 执行器：interrupt 暂停等待回答，恢复后答案作为调用结果。

    on_question(payload) 在暂停前同步调用（持久化钩子：重要状态先落库再等回答，
    P05-03 的对话任务接入时传入）。恢复时 langgraph 重放本节点；答案以问题行
    为准（F4：同批多 interrupt 的恢复值会错位，interrupt 返回值不参与答案
    判定，见 await_question_answer）——on_question 在重放路径会再次被调用，
    钩子必须幂等（先查后写，同题不重复落库）。

    question_id_for(call_id)（F2/问题 11）：把问题标识写入 interrupt 载荷。
    标识由（运行，工具调用）派生——调用 ID 随消息历史进检查点，重放/接管
    取同一标识，问题行与恢复匹配按标识对账，不再依赖问题文本。
    """

    def executor(name: str, arguments: str, call_id: str = "") -> str:
        try:
            args = json.loads(arguments or "{}")
        except json.JSONDecodeError:
            return _out({"error": INVALID_ARGUMENTS, "detail": "参数不是合法 JSON"})
        if not isinstance(args, dict):
            return _out({"error": INVALID_ARGUMENTS, "detail": "参数必须是对象"})
        question = str(args.get("question") or "").strip()
        if not question:
            return _out({"error": MISSING_QUESTION, "detail": "缺少 question"})
        choices = args.get("choices")
        if choices is not None and (
            not isinstance(choices, list)
            or not choices
            or not all(isinstance(c, str) and c.strip() for c in choices)
        ):
            return _out({"error": INVALID_CHOICES, "detail": "choices 必须是非空字符串列表"})
        payload = {"question": question, "choices": choices if choices else None}
        if question_id_for is not None and call_id:
            payload["question_id"] = question_id_for(call_id)
        if on_question is not None:
            on_question(payload)
        if payload.get("question_id"):
            # F4：答案以问题行为准——同批多 interrupt 的恢复值会错位
            answer = await_question_answer(payload, payload["question_id"])
        else:
            answer = interrupt(payload)  # 无标识载荷（防御路径）：传输语义
        return _out({"answer": answer})

    return executor


def make_run_workflow_executor(
    actor: ActorScope,
    *,
    parent_run_id: str,
    conversation_id: str | None = None,
) -> ToolExecutor:
    """run_workflow 执行器（P06-10/11）：按工具调用幂等键创建或查回子运行，
    interrupt 暂停父任务等子运行终态，最终结果（成功输出/失败错误/取消）作为
    本调用的结果回填——运行 ID 与调度成功不是业务执行成功。

    - 幂等键 = (父任务, 工具调用 ID)：同一调用重放（Worker 崩溃/任务重试/图
      节点重放）查回原子运行，不创建第二个子运行；
    - 创建被拒（技能停用/不存在/输入不合法/他人技能）返回结构化错误作为该
      调用的结果，循环继续；
    - interrupt 载荷带 child_run_id（无 question 键，与 ask_user 的等待区分）；
      恢复后信封按子运行行重导出（F4：错位送达的恢复值到达时子运行未终态
      则再次挂起，等 wake 任务按终态恢复）。
    """

    def executor(name: str, arguments: str, call_id: str = "") -> str:
        from app.modules.skills import runner as skill_runner

        try:
            args = json.loads(arguments or "{}")
        except json.JSONDecodeError:
            return _out({"error": INVALID_ARGUMENTS, "detail": "参数不是合法 JSON"})
        if not isinstance(args, dict):
            return _out({"error": INVALID_ARGUMENTS, "detail": "参数必须是对象"})
        skill_id = str(args.get("skill_id") or "").strip()
        if not skill_id:
            return _out({"error": MISSING_SKILL_ID, "detail": "缺少 skill_id"})
        inputs = args.get("inputs")
        if not isinstance(inputs, dict):
            return _out({"error": INVALID_ARGUMENTS, "detail": "inputs 必须是对象"})
        mode = args.get("mode") or "formal"
        child, error = skill_runner.find_or_create_child_run(
            actor_user_id=actor.user, parent_run_id=parent_run_id,
            conversation_id=conversation_id, parent_call_key=call_id,
            skill_id=skill_id, inputs=inputs, mode=mode)
        if error is not None:
            return _out(error)  # 创建被拒：错误也是该调用的结果，不终止循环
        child_payload = {"child_run_id": child.id, "skill_id": skill_id,
                         "call_id": call_id}
        interrupt(child_payload)
        # 到这里说明恢复值已送达：wake 任务按子运行终态构造信封回填。
        # F4：恢复值可能是同批前序 interrupt（共享确认）错位送达——信封
        # 以子运行行为准；未终态则再挂起（无更多恢复值，必抛），等 wake
        # 任务按终态真正恢复，不把「运行中」当最终结果回填给模型。
        envelope = skill_runner.child_result_envelope(child.id)
        if envelope.get("status") not in ("succeeded", "failed", "cancelled"):
            interrupt(child_payload)
        return _out(envelope)

    return executor


# ---------------------------------------------------------------- 计量 chat 适配器


def make_metered_chat(
    session_factory,
    *,
    context: CallContext,
    pinned: PinnedModelConfig | None = None,
    tools: list[dict] | None = None,
    on_chunk: Callable[[dict], None] | None = None,
    cancel_event: asyncio.Event | None = None,
    transport=None,
) -> Callable[[list[dict]], AgentTurnResult]:
    """把统一执行入口包成 agent 循环的同步 chat 闭包。

    首轮 pinned=None 时从当前指针固定配置并记住；后续轮复用同一 pinned
    （子运行继承父任务配置）。每轮独立会话与 step_ref（agent-round-N），
    全部 attempt 经 execute_metered_call 落 model_calls。
    """
    state = {"pinned": pinned, "round": 0}

    def chat(messages: list[dict]) -> AgentTurnResult:
        state["round"] += 1
        round_context = CallContext(
            purpose=context.purpose,
            user_id=context.user_id,
            is_system=context.is_system,
            task_ref=context.task_ref,
            step_ref=f"agent-round-{state['round']}",
        )
        session = session_factory()
        try:
            used_pinned, result, _rows = asyncio.run(execute_metered_call(
                session,
                messages=messages,
                context=round_context,
                pinned=state["pinned"],
                tools=tools,
                on_chunk=on_chunk,
                cancel_event=cancel_event,
                transport=transport,
            ))
            session.commit()
            state["pinned"] = used_pinned
        finally:
            session.close()
        final = result.final
        if final is None:
            return AgentTurnResult(
                ok=False, error_code="no_attempt", error_message="未产生任何模型请求")
        return AgentTurnResult(
            ok=result.ok,
            content=final.content,
            tool_calls=list(final.tool_calls),
            error_code=final.error_code,
            error_message=final.error_message,
        )

    return chat
