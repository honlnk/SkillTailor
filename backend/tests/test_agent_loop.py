"""P05-01 agent→tools→agent 循环测试。

脚本化假模型（同步 AgentChat 闭包）驱动真实 StateGraph：
- 无工具调用时单轮结束；
- 有工具调用时 tools 节点按 tool_call_id 逐条回填 ToolMessage 后回到 agent；
- 失败/未知工具不终止循环；轮数/工具次数/取消等边界在各节点生效。
"""

from __future__ import annotations

import json

import pytest

from app.modules.agent.loop import (
    STOP_CANCELLED,
    STOP_COMPLETED,
    STOP_MODEL_ERROR,
    STOP_ROUND_LIMIT,
    STOP_TOOL_LIMIT,
    AgentLimits,
    AgentTurnResult,
    build_agent_graph,
    initial_state,
)
from app.modules.models.model_entry import ToolCallAggregated


class ScriptedChat:
    """按脚本逐轮返回结果的假模型，记录每轮收到的完整消息。"""

    def __init__(self, turns: list[AgentTurnResult]) -> None:
        self.turns = list(turns)
        self.seen_batches: list[list[dict]] = []

    def __call__(self, messages: list[dict]) -> AgentTurnResult:
        self.seen_batches.append(list(messages))
        if not self.turns:
            raise AssertionError("脚本轮次耗尽：模型被调用了多余的一轮")
        return self.turns.pop(0)


def tool_call(call_id: str, name: str, arguments: dict | str = "{}") -> ToolCallAggregated:
    args = arguments if isinstance(arguments, str) else json.dumps(arguments)
    return ToolCallAggregated(id=call_id, name=name, arguments=args)


def run_loop(chat, *, executors=None, limits=None, cancel=None, user_text="查询 30 号订单"):
    app = build_agent_graph(
        chat=chat, tool_executors=executors, limits=limits, cancel_check=cancel)
    final_state = app.invoke(initial_state(user_text))
    return final_state


def roles(messages: list[dict]) -> list[str]:
    return [m["role"] for m in messages]


def test_no_tool_calls_ends_in_one_round():
    chat = ScriptedChat([AgentTurnResult(ok=True, content="30 号订单共 3 行明细。")])
    state = run_loop(chat)

    assert state["stop_reason"] == STOP_COMPLETED
    assert state["final_answer"] == "30 号订单共 3 行明细。"
    assert state["model_rounds"] == 1
    assert state["tool_calls_made"] == 0
    assert roles(state["messages"]) == ["user", "assistant"]
    assert state["messages"][-1]["content"] == "30 号订单共 3 行明细。"
    assert "tool_calls" not in state["messages"][-1]


def test_tool_round_backfills_tool_message_with_matching_id():
    chat = ScriptedChat([
        AgentTurnResult(ok=True, content="", tool_calls=[
            tool_call("call_a", "query_database", {"resource": "orders", "filters": []}),
        ]),
        AgentTurnResult(ok=True, content="订单 30 属于 Vins et alcools Chevalier。"),
    ])
    seen_args: list[str] = []

    def executor(name: str, arguments: str, call_id: str = "") -> str:
        seen_args.append(arguments)
        return json.dumps({"rows": [{"id": 30}]})

    state = run_loop(chat, executors={"query_database": executor})

    assert state["stop_reason"] == STOP_COMPLETED
    assert state["final_answer"] == "订单 30 属于 Vins et alcools Chevalier。"
    assert state["model_rounds"] == 2
    assert state["tool_calls_made"] == 1
    assert roles(state["messages"]) == ["user", "assistant", "tool", "assistant"]

    assistant = state["messages"][1]
    assert assistant["tool_calls"][0]["id"] == "call_a"
    tool_message = state["messages"][2]
    assert tool_message == {
        "role": "tool", "tool_call_id": "call_a",
        "content": json.dumps({"rows": [{"id": 30}]}),
    }
    # 第二轮模型收到了含 ToolMessage 的完整历史
    assert roles(chat.seen_batches[1]) == ["user", "assistant", "tool"]
    assert chat.seen_batches[1][2]["tool_call_id"] == "call_a"
    assert seen_args == [json.dumps({"resource": "orders", "filters": []})]


def test_parallel_tool_calls_each_get_paired_tool_message():
    chat = ScriptedChat([
        AgentTurnResult(ok=True, content="", tool_calls=[
            tool_call("c1", "query_database", {"resource": "orders"}),
            tool_call("c2", "query_database", {"resource": "customers"}),
        ]),
        AgentTurnResult(ok=True, content="查询完成。"),
    ])

    def executor(name: str, arguments: str, call_id: str = "") -> str:
        resource = json.loads(arguments)["resource"]
        return json.dumps({"resource": resource})

    state = run_loop(chat, executors={"query_database": executor})

    assert state["stop_reason"] == STOP_COMPLETED
    assert state["tool_calls_made"] == 2
    assert roles(state["messages"]) == ["user", "assistant", "tool", "tool", "assistant"]
    tool_ids = [m["tool_call_id"] for m in state["messages"][2:4]]
    assert tool_ids == ["c1", "c2"]
    assert json.loads(state["messages"][2]["content"]) == {"resource": "orders"}
    assert json.loads(state["messages"][3]["content"]) == {"resource": "customers"}


def test_empty_tool_call_id_is_normalized_consistently():
    chat = ScriptedChat([
        AgentTurnResult(ok=True, content="", tool_calls=[
            ToolCallAggregated(id="", name="query_database", arguments="{}"),
        ]),
        AgentTurnResult(ok=True, content="done"),
    ])
    state = run_loop(chat, executors={"query_database": lambda n, a, c="": '{"ok": true}'})

    assistant_call = state["messages"][1]["tool_calls"][0]
    tool_message = state["messages"][2]
    assert assistant_call["id"]
    assert tool_message["tool_call_id"] == assistant_call["id"]


def test_tool_exception_becomes_result_and_loop_continues():
    chat = ScriptedChat([
        AgentTurnResult(ok=True, content="", tool_calls=[tool_call("c1", "boom")]),
        AgentTurnResult(ok=True, content="工具失败，但我可以回答。"),
    ])

    def executor(name: str, arguments: str, call_id: str = "") -> str:
        raise RuntimeError("数据库不可用")

    state = run_loop(chat, executors={"boom": executor})

    assert state["stop_reason"] == STOP_COMPLETED
    assert state["final_answer"] == "工具失败，但我可以回答。"
    payload = json.loads(state["messages"][2]["content"])
    assert payload["error"] == "tool_failed"
    assert "数据库不可用" in payload["detail"]


def test_unknown_tool_returns_error_result_and_loop_continues():
    chat = ScriptedChat([
        AgentTurnResult(ok=True, content="", tool_calls=[tool_call("c1", "nope_tool")]),
        AgentTurnResult(ok=True, content="没有该工具。"),
    ])
    state = run_loop(chat, executors={"query_database": lambda n, a, c="": "{}"})

    assert state["stop_reason"] == STOP_COMPLETED
    payload = json.loads(state["messages"][2]["content"])
    assert payload == {"error": "unknown_tool", "tool": "nope_tool"}


def test_model_error_stops_loop_without_tool_message():
    chat = ScriptedChat([
        AgentTurnResult(ok=False, error_code="timeout", error_message="请求超时"),
    ])
    state = run_loop(chat)

    assert state["stop_reason"] == STOP_MODEL_ERROR
    assert state["last_error"] == {"code": "timeout", "message": "请求超时"}
    assert roles(state["messages"]) == ["user"]  # 失败轮不追加 assistant 消息
    assert state["model_rounds"] == 1


def test_model_round_limit_stops_before_extra_call():
    always_tools = AgentTurnResult(ok=True, content="", tool_calls=[
        tool_call("c", "query_database")])
    chat = ScriptedChat([always_tools, always_tools, always_tools])
    state = run_loop(
        chat,
        executors={"query_database": lambda n, a, c="": "{}"},
        limits=AgentLimits(max_model_rounds=2, max_tool_calls=10, total_budget_seconds=60),
    )

    assert state["stop_reason"] == STOP_ROUND_LIMIT
    assert state["model_rounds"] == 2
    assert len(chat.seen_batches) == 2  # 第 3 轮被预算拦截，模型未再被调用
    # 两轮各产出 assistant(tool_calls)+tool；预算拦截后不再追加第三条 assistant
    assert roles(state["messages"]) == ["user", "assistant", "tool", "assistant", "tool"]


def test_tool_call_limit_backfills_paired_error_messages():
    chat = ScriptedChat([
        AgentTurnResult(ok=True, content="", tool_calls=[
            tool_call("c1", "query_database"), tool_call("c2", "query_database"),
        ]),
    ])
    calls: list[str] = []

    def executor(name: str, arguments: str, call_id: str = "") -> str:
        calls.append(name)
        return "{}"

    state = run_loop(
        chat,
        executors={"query_database": executor},
        limits=AgentLimits(max_model_rounds=5, max_tool_calls=1, total_budget_seconds=60),
    )

    assert state["stop_reason"] == STOP_TOOL_LIMIT
    assert calls == []  # 预算不足：一个都不执行
    tail = state["messages"][2:4]
    assert [m["role"] for m in tail] == ["tool", "tool"]
    assert [m["tool_call_id"] for m in tail] == ["c1", "c2"]
    assert all(json.loads(m["content"])["error"] == "tool_limit_exceeded" for m in tail)


def test_cancel_check_stops_at_node_boundary():
    chat = ScriptedChat([
        AgentTurnResult(ok=True, content="", tool_calls=[tool_call("c1", "query_database")]),
        AgentTurnResult(ok=True, content="不应到达"),
    ])
    cancelled = {"flag": False}

    def cancel_check() -> bool:
        return cancelled["flag"]

    def executor(name: str, arguments: str, call_id: str = "") -> str:
        cancelled["flag"] = True  # 工具执行后用户点击停止
        return "{}"

    state = run_loop(
        chat, executors={"query_database": executor},
        limits=AgentLimits(max_model_rounds=5, max_tool_calls=5, total_budget_seconds=60),
        cancel=cancel_check,
    )

    assert state["stop_reason"] == STOP_CANCELLED
    assert len(chat.seen_batches) == 1  # tools 节点边界检测到取消，agent 不再被调用
    assert state["messages"][-1]["role"] == "tool"


def test_state_not_mutated_between_nodes():
    chat = ScriptedChat([
        AgentTurnResult(ok=True, content="", tool_calls=[tool_call("c1", "query_database")]),
        AgentTurnResult(ok=True, content="ok"),
    ])
    original_user = {"role": "user", "content": "hi"}
    app = build_agent_graph(
        chat=chat, tool_executors={"query_database": lambda n, a, c="": "{}"})
    state = app.invoke({"messages": [original_user]})

    assert original_user == {"role": "user", "content": "hi"}  # 输入消息未被原地修改
    assert state["messages"][0] is not original_user or state["messages"][0] == original_user
