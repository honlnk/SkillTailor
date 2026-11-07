"""P05-01 对话 Agent 循环：单个 StateGraph 的 agent → tools → agent。

- agent 节点调用一次模型（经注入的 chat 闭包，生产侧绑定 ModelEntry 与计量，
  测试侧注入脚本化假模型）；产生工具调用则路由到 tools 节点，否则本轮结束。
- tools 节点对上一条 assistant 消息里的每个 tool_call 各回填一条 ToolMessage，
  按 tool_call_id 一一配对（含失败/未知工具——失败也是该调用的结果，不终止
  循环），随后回到 agent。
- 节点边界检查取消与预算：模型轮数、工具调用次数、总耗时；触达限制时带
  stop_reason 结束，不继续调用模型或工具。
- 节点为同步函数（与 P02 Worker 线程模型一致）；生产侧异步模型入口由适配
  闭包用 asyncio.run 驱动。状态为 OpenAI 消息格式的 list[dict]，节点返回
  全量 messages（图内无并行分支，last-value 合并即可）。
"""

from __future__ import annotations

import json
import time
from dataclasses import dataclass, field
from typing import Callable, TypedDict

from langgraph.errors import GraphInterrupt
from langgraph.graph import END, START, StateGraph

from app.infrastructure.limits import load_limits
from app.modules.models.model_entry import ToolCallAggregated

AGENT_NODE = "agent"
TOOLS_NODE = "tools"

# P10-08：轮次/工具次数/总预算的默认值统一从 infrastructure/limits 读取
_AGENT_LIMITS = load_limits()[0].agent

# 结束原因
STOP_COMPLETED = "completed"
STOP_ROUND_LIMIT = "round_limit"
STOP_TOOL_LIMIT = "tool_limit"
STOP_TIME_LIMIT = "time_limit"
STOP_CANCELLED = "cancelled"
STOP_MODEL_ERROR = "model_error"
STOP_ACTOR_UNAVAILABLE = "actor_unavailable"  # P27/F1：身份不可解析的关闭式失败

TOOL_LIMIT_CONTENT = json.dumps({"error": "tool_limit_exceeded"}, ensure_ascii=False)
UNKNOWN_TOOL_CODE = "unknown_tool"
TOOL_FAILED_CODE = "tool_failed"


@dataclass(frozen=True)
class AgentLimits:
    """循环预算：模型轮数 / 工具调用次数 / 总耗时。

    默认值取自 infrastructure/limits（P10-08 六类上限一处可查，支持环境变量
    覆盖）；测试与调用方仍可显式传值。
    """

    max_model_rounds: int = _AGENT_LIMITS.max_model_rounds
    max_tool_calls: int = _AGENT_LIMITS.max_tool_calls
    total_budget_seconds: float = _AGENT_LIMITS.total_budget_seconds


@dataclass
class AgentTurnResult:
    """agent 节点一次模型调用的结果视图。

    生产侧由 ModelEntry.chat 的 ModelCallResult 适配（ok=最终 attempt 成功）；
    测试侧直接构造。tool_calls 复用 model_entry 的聚合结构。
    """

    ok: bool
    content: str = ""
    tool_calls: list[ToolCallAggregated] = field(default_factory=list)
    error_code: str | None = None
    error_message: str | None = None


# 注入边界：chat(messages) 同步返回一轮结果；executor(工具名, 参数 JSON 文本,
# 工具调用 ID) 返回结果 JSON 文本——调用 ID 供 run_workflow 等按调用幂等
# （P06-10：同一调用重放查回原子运行）
AgentChat = Callable[[list[dict]], AgentTurnResult]
ToolExecutor = Callable[[str, str, str], str]
CancelCheck = Callable[[], bool]
# 身份复查（P27/F1）：True=身份仍可解析；False=关闭式失败。复查点：每轮模型
# 请求前、模型返回进入工具前、每个工具调用前——图构建时冻结的 ActorScope
# 不再是执行期事实源，停用/收回授权的延迟最长为一个节点边界。
IdentityGuard = Callable[[], bool]


class AgentState(TypedDict, total=False):
    messages: list[dict]
    model_rounds: int
    tool_calls_made: int
    started_monotonic: float
    final_answer: str
    stop_reason: str
    last_error: dict | None


def _agent_node(
    chat: AgentChat,
    limits: AgentLimits,
    cancel_check: CancelCheck | None,
    identity_guard: IdentityGuard | None = None,
) -> Callable[[AgentState], AgentState]:
    def node(state: AgentState) -> AgentState:
        updates: AgentState = {}
        rounds = state.get("model_rounds", 0)
        started = state.get("started_monotonic")
        if started is None:
            started = time.monotonic()
            updates["started_monotonic"] = started
        if cancel_check is not None and cancel_check():
            updates["stop_reason"] = STOP_CANCELLED
            return updates
        if time.monotonic() - started > limits.total_budget_seconds:
            updates["stop_reason"] = STOP_TIME_LIMIT
            return updates
        if rounds >= limits.max_model_rounds:
            updates["stop_reason"] = STOP_ROUND_LIMIT
            return updates
        if identity_guard is not None and not identity_guard():  # P27/F1
            updates["stop_reason"] = STOP_ACTOR_UNAVAILABLE
            return updates

        result = chat(list(state.get("messages") or []))
        updates["model_rounds"] = rounds + 1
        if not result.ok:
            updates["stop_reason"] = STOP_MODEL_ERROR
            updates["last_error"] = {
                "code": result.error_code,
                "message": result.error_message,
            }
            return updates

        # 空 id 规范化：assistant 消息与 ToolMessage 必须共用同一 id
        tool_items = []
        for idx, tc in enumerate(result.tool_calls):
            tool_items.append({
                "id": tc.id or f"call_{rounds + 1}_{idx}",
                "type": tc.type or "function",
                "function": {"name": tc.name, "arguments": tc.arguments},
            })
        messages = [*state.get("messages", []),
                    {"role": "assistant", "content": result.content or "",
                     **({"tool_calls": tool_items} if tool_items else {})}]
        updates["messages"] = messages
        if not tool_items:
            updates["final_answer"] = result.content or ""
            updates["stop_reason"] = STOP_COMPLETED
        return updates

    return node


def _tools_node(
    executors: dict[str, ToolExecutor],
    limits: AgentLimits,
    cancel_check: CancelCheck | None,
    identity_guard: IdentityGuard | None = None,
) -> Callable[[AgentState], AgentState]:
    def node(state: AgentState) -> AgentState:
        updates: AgentState = {}
        if cancel_check is not None and cancel_check():
            updates["stop_reason"] = STOP_CANCELLED
            return updates
        # P27/F1：模型返回后、进入任何工具前重解析——在途请求期间的停用/收回
        # 在此收敛：在途轮的用量已由计量 chat 如实记录，工具一律不再执行。
        if identity_guard is not None and not identity_guard():
            updates["stop_reason"] = STOP_ACTOR_UNAVAILABLE
            return updates
        messages = list(state.get("messages") or [])
        last = messages[-1] if messages else {}
        calls = last.get("tool_calls") or []
        made = state.get("tool_calls_made", 0)
        if made + len(calls) > limits.max_tool_calls:
            # 预算耗尽：不执行，但逐条回填配对的 ToolMessage 保持消息序列合法
            updates["stop_reason"] = STOP_TOOL_LIMIT
            updates["messages"] = [
                *messages,
                *[{"role": "tool", "tool_call_id": c["id"], "content": TOOL_LIMIT_CONTENT}
                  for c in calls],
            ]
            return updates

        executed_here = 0
        for call in calls:
            if identity_guard is not None and not identity_guard():  # 每个工具调用前（P27/F1）
                # 已提交动作保留记录；未执行的调用一律跳过（不伪造回滚/结果）
                updates["messages"] = messages
                updates["tool_calls_made"] = made + executed_here
                updates["stop_reason"] = STOP_ACTOR_UNAVAILABLE
                return updates
            fn = call.get("function") or {}
            name = fn.get("name") or ""
            arguments = fn.get("arguments") or ""
            executor = executors.get(name)
            if executor is None:
                content = json.dumps(
                    {"error": UNKNOWN_TOOL_CODE, "tool": name}, ensure_ascii=False)
            else:
                try:
                    content = executor(name, arguments, call["id"])
                except GraphInterrupt:
                    raise  # ask_user/run_workflow 等控制流中断必须穿透，不能记为工具失败
                except Exception as exc:  # 工具失败成为该调用的结果，循环继续
                    content = json.dumps(
                        {"error": TOOL_FAILED_CODE, "detail": str(exc)}, ensure_ascii=False)
            messages.append({"role": "tool", "tool_call_id": call["id"],
                             "content": content})
            executed_here += 1
        updates["messages"] = messages
        updates["tool_calls_made"] = made + len(calls)
        return updates

    return node


def _route_after_agent(state: AgentState) -> str:
    if state.get("stop_reason"):
        return "end"
    messages = state.get("messages") or []
    last = messages[-1] if messages else {}
    return "tools" if last.get("tool_calls") else "end"


def _route_after_tools(state: AgentState) -> str:
    return "end" if state.get("stop_reason") else "agent"


def build_agent_graph(
    *,
    chat: AgentChat,
    tool_executors: dict[str, ToolExecutor] | None = None,
    limits: AgentLimits | None = None,
    cancel_check: CancelCheck | None = None,
    identity_guard: IdentityGuard | None = None,
    saver=None,
):
    """构建并编译 agent 循环图。saver 传入 checkpoint 时支持中断/恢复（P05-03）。

    identity_guard（P27/F1）不传时无身份复查（兼容直连构建与既有测试）；
    生产路径由 agent_runner 注入 get_actor_scope 复查。
    """
    effective_limits = limits or AgentLimits()
    graph = StateGraph(AgentState)
    graph.add_node(AGENT_NODE, _agent_node(
        chat, effective_limits, cancel_check, identity_guard))
    graph.add_node(
        TOOLS_NODE, _tools_node(
            tool_executors or {}, effective_limits, cancel_check, identity_guard))
    graph.add_edge(START, AGENT_NODE)
    graph.add_conditional_edges(
        AGENT_NODE, _route_after_agent, {"tools": TOOLS_NODE, "end": END})
    graph.add_conditional_edges(
        TOOLS_NODE, _route_after_tools, {"agent": AGENT_NODE, "end": END})
    return graph.compile(checkpointer=saver)


def initial_messages(user_text: str, system_prompt: str | None = None) -> list[dict]:
    messages: list[dict] = []
    if system_prompt:
        messages.append({"role": "system", "content": system_prompt})
    messages.append({"role": "user", "content": user_text})
    return messages


def initial_state(user_text: str, system_prompt: str | None = None) -> AgentState:
    """图执行的初始状态：消息 + 计数器清零（未写过的键不会出现在最终状态里）。"""
    return AgentState(
        messages=initial_messages(user_text, system_prompt),
        model_rounds=0,
        tool_calls_made=0,
    )
