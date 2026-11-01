"""P00 技术预检：验证修复后的 MySQL checkpoint saver 支持真实中断恢复。

该用例使用 LangGraph StateGraph + interrupt，在真实 MySQL 上完成
“写入 checkpoint → 恢复 → 继续执行”的完整往返，为 P02 打基础。
"""
from __future__ import annotations

import sys
from pathlib import Path
from typing import Annotated, TypedDict

import pytest


def _load_env() -> dict[str, str]:
    env: dict[str, str] = {}
    root = Path(__file__).resolve().parents[2]
    for line in (root / ".env").read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if line and not line.startswith("#") and "=" in line:
            key, _, value = line.partition("=")
            env[key.strip()] = value.strip()
    return env


class State(TypedDict, total=False):
    messages: Annotated[list, lambda a, b: a + b]
    step: str


def test_checkpoint_roundtrip_with_interrupt():
    pytest.importorskip("langgraph")
    env = _load_env()
    if not env.get("MYSQL_PASSWORD"):
        pytest.skip("本地 .env 缺少 MYSQL_PASSWORD，跳过真实 MySQL 检查")

    sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "backend"))

    from langgraph.checkpoint.base import empty_checkpoint
    from langgraph.graph import END, START, StateGraph
    from langgraph.types import interrupt, Command

    from app.infrastructure.checkpointer import FixedCollationPyMySQLSaver

    import pymysql

    conn = pymysql.connect(
        host="127.0.0.1",
        port=int(env.get("MYSQL_PORT", "3306")),
        user=env["MYSQL_USER"],
        password=env["MYSQL_PASSWORD"],
        database=env["MYSQL_DATABASE"],
        charset="utf8mb4",
        collation="utf8mb4_unicode_ci",
        autocommit=True,
    )
    saver = FixedCollationPyMySQLSaver(conn)
    saver.setup()

    # 构建一个 ask_user 风格的图：中间节点 interrupt 等待用户
    graph = StateGraph(State)

    def begin(state: State) -> State:
        return {"step": "begin"}

    def ask(state: State) -> State:
        answer = interrupt({"question_id": "q-test-001", "question": "选择明细或摘要"})
        return {"step": f"answered:{answer}"}

    graph.add_node("begin", begin)
    graph.add_node("ask", ask)
    graph.add_edge(START, "begin")
    graph.add_edge("begin", "ask")
    graph.add_edge("ask", END)
    app = graph.compile(checkpointer=saver)

    thread = {"configurable": {"thread_id": "p00-verify-001"}}
    # 首次执行：停在 ask 的 interrupt
    result = app.invoke({"messages": [{"role": "user", "content": "查询 30 号订单"}]}, thread)
    assert result["step"] == "begin"
    state = app.get_state(thread)
    assert state.next == ("ask",), f"期望停在 ask 节点，实际 next={state.next}"
    assert state.tasks

    # 模拟“重启后恢复”：新的图实例（同一 saver、同一 thread），提交答案
    graph2 = StateGraph(State)
    graph2.add_node("begin", begin)
    graph2.add_node("ask", ask)
    graph2.add_edge(START, "begin")
    graph2.add_edge("begin", "ask")
    graph2.add_edge("ask", END)
    app2 = graph2.compile(checkpointer=saver)

    resumed = app2.invoke(Command(resume="details"), thread)
    assert resumed["step"] == "answered:details", f"恢复后状态错误: {resumed}"
    conn.close()
