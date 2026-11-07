"""P05-02 agent 工具接入测试。

- 工具 Schema 形状与目录一致性；资源说明按 ActorScope 裁剪；
- query 执行器错误路径（参数非法/目录外资源/未登记身份）不触网、错误结构化回填；
- ask_user 经 langgraph interrupt 暂停、Command(resume) 恢复后答案作为调用结果；
- 计量 chat 适配器（真实 MySQL + MockTransport）：两轮各落一行 model_calls、
  step_ref=agent-round-N、首轮固定 pinned 后续轮复用同一修订。
"""

from __future__ import annotations

import json
import uuid
from decimal import Decimal

import httpx
import pytest
from sqlalchemy import delete, select

from app.infrastructure.db import get_session_factory
from langgraph.checkpoint.memory import MemorySaver
from langgraph.types import Command

from app.modules.agent.loop import (
    STOP_COMPLETED,
    AgentLimits,
    AgentTurnResult,
    build_agent_graph,
    initial_state,
)
from app.modules.agent.tools import (
    ASK_TOOL,
    QUERY_TOOL,
    RUN_WORKFLOW_TOOL,
    TOOL_NAMES,
    build_system_prompt,
    build_tool_schemas,
    make_ask_user_executor,
    make_metered_chat,
    make_query_executor,
)
from app.modules.identity import models as identity_models
from app.modules.identity import service as identity_service
from app.modules.models import provider_models as pmodels
from app.modules.models import provider_service as svc
from app.modules.models.model_entry import CallContext, ToolCallAggregated
from app.modules.tools.authorization import ActorScope

TEMPLATE_IDS = (
    "00000000-0000-0000-0000-ds0000000001",
    "00000000-0000-0000-0000-ds00000000c1",
    "00000000-0000-0000-0000-ds00000000p1",
)


# ---------------------------------------------------------------- Schema 与提示


def test_tool_schemas_match_catalog():
    schemas = {t["function"]["name"]: t for t in build_tool_schemas()}
    # P07-01 技能管理 + P08-10 仓库三工具：首版八个工具全部注册
    # （专项断言分别见 test_agent_skill_tools / test_agent_repository_tools）
    assert set(schemas) == set(TOOL_NAMES) and len(TOOL_NAMES) == 8

    query_params = schemas[QUERY_TOOL]["function"]["parameters"]
    assert query_params["required"] == ["resource"]
    assert query_params["additionalProperties"] is False
    enum = query_params["properties"]["resource"]["enum"]
    assert {"orders", "order_details", "customers", "products"} <= set(enum)
    assert "table" not in query_params["properties"]  # 表名不暴露给模型
    ops = query_params["properties"]["filters"]["items"]["properties"]["op"]["enum"]
    assert {"eq", "in", "like", "is_null"} <= set(ops)

    ask_params = schemas[ASK_TOOL]["function"]["parameters"]
    assert ask_params["required"] == ["question"]
    assert ask_params["additionalProperties"] is False

    # run_workflow（P06-10）：技能 ID + 输入必选；mode 限 formal/trial
    workflow_params = schemas[RUN_WORKFLOW_TOOL]["function"]["parameters"]
    assert workflow_params["required"] == ["skill_id", "inputs"]
    assert workflow_params["additionalProperties"] is False
    assert workflow_params["properties"]["mode"]["enum"] == ["formal", "trial"]


def test_resource_prompt_clipped_by_scope():
    scoped = ActorScope(user="u1", customer_ids=frozenset({1, 3}), registered=True)
    scoped_prompt = build_system_prompt(scoped)
    assert "按授权范围裁剪" in scoped_prompt
    assert "order_details 仅限名下订单" in scoped_prompt
    assert "orders" in scoped_prompt and "order_details" in scoped_prompt
    # 字段与可筛选运算符来自目录
    assert "id(integer:" in scoped_prompt

    admin = ActorScope(user="adm", customer_ids=frozenset(), unrestricted=True,
                       registered=True)
    admin_prompt = build_system_prompt(admin)
    assert "不受范围限制" in admin_prompt
    assert "按授权范围裁剪" not in admin_prompt


# ---------------------------------------------------------------- query 执行器错误路径


def test_query_executor_structured_errors_without_network():
    scoped = ActorScope(user="u1", customer_ids=frozenset({1}), registered=True)
    executor = make_query_executor(scoped)

    payload = json.loads(executor(QUERY_TOOL, "不是json"))
    assert payload["error"] == "invalid_arguments"

    payload = json.loads(executor(QUERY_TOOL, json.dumps({"resource": "no_such_table"})))
    assert payload["error"] == "query_validation_failed"

    payload = json.loads(executor(
        QUERY_TOOL, json.dumps({"resource": "orders", "filters": [
            {"field": "no_such_column", "op": "eq", "value": 1}]})))
    assert payload["error"] == "query_validation_failed"

    payload = json.loads(executor(QUERY_TOOL, json.dumps({"resource": "orders", "limit": 99999})))
    assert payload["error"] == "query_validation_failed"


def test_query_executor_unregistered_actor_denied_before_network():
    mallory = ActorScope(user="mallory", customer_ids=frozenset({1}))  # 未登记
    executor = make_query_executor(mallory)
    payload = json.loads(executor(QUERY_TOOL, json.dumps({"resource": "orders"})))
    assert payload["error"] == "query_permission_denied"


# ---------------------------------------------------------------- ask_user 中断/恢复


class _AskChat:
    """轮次脚本：第 1 轮问用户，第 2 轮总结。"""

    def __init__(self) -> None:
        self.seen: list[list[dict]] = []

    def __call__(self, messages: list[dict]) -> AgentTurnResult:
        self.seen.append(list(messages))
        if len(self.seen) == 1:
            return AgentTurnResult(ok=True, content="", tool_calls=[
                ToolCallAggregated(id="ask1", name=ASK_TOOL, arguments=json.dumps({
                    "question": "要订单明细还是摘要？", "choices": ["明细", "摘要"]})),
            ])
        return AgentTurnResult(ok=True, content="已按你的选择处理。")


def test_ask_user_interrupts_and_resumes_through_loop():
    chat = _AskChat()
    questions: list[dict] = []
    saver = MemorySaver()
    app = build_agent_graph(
        chat=chat,
        tool_executors={ASK_TOOL: make_ask_user_executor(
            on_question=questions.append)},
        limits=AgentLimits(max_model_rounds=4, max_tool_calls=4, total_budget_seconds=60),
        saver=saver,
    )
    config = {"configurable": {"thread_id": "conv-1"}}

    result = app.invoke(initial_state("看一下 30 号订单"), config)
    # 停在 interrupt：还没有 assistant 总结轮
    assert [m["role"] for m in result["messages"]] == ["user", "assistant"]
    assert questions == [{"question": "要订单明细还是摘要？", "choices": ["明细", "摘要"]}]

    snapshot = app.get_state(config)
    assert snapshot.next  # 图未结束，等待用户
    interrupt_payload = snapshot.tasks[0].interrupts[0].value
    assert interrupt_payload["question"] == "要订单明细还是摘要？"
    assert interrupt_payload["choices"] == ["明细", "摘要"]

    result = app.invoke(Command(resume="明细"), config)
    assert result["stop_reason"] == STOP_COMPLETED
    assert result["final_answer"] == "已按你的选择处理。"
    # ask_user 的答案以 ToolMessage 回填，第 2 轮模型看到了它
    tool_message = result["messages"][2]
    assert tool_message == {"role": "tool", "tool_call_id": "ask1",
                            "content": json.dumps({"answer": "明细"}, ensure_ascii=False)}
    assert chat.seen[1][2]["tool_call_id"] == "ask1"


def test_ask_user_validates_arguments_without_interrupt():
    executor = make_ask_user_executor()
    assert json.loads(executor(ASK_TOOL, json.dumps({"choices": ["a"]})))[
        "error"] == "missing_question"
    assert json.loads(executor(ASK_TOOL, json.dumps({"question": "q", "choices": []})))[
        "error"] == "invalid_choices"
    assert json.loads(executor(ASK_TOOL, json.dumps({"question": "q", "choices": "明细"})))[
        "error"] == "invalid_choices"


# ---------------------------------------------------------------- 计量 chat 适配器


def _sse_body(content: str = "好的。") -> bytes:
    chunks = [
        {"id": "chatcmpl-agent", "model": "deepseek-v4.1-flash",
         "choices": [{"delta": {"role": "assistant"}, "index": 0}],
         "usage": {"prompt_tokens": 10, "completion_tokens": 3, "total_tokens": 13,
                   "prompt_cache_hit_tokens": 0, "prompt_cache_miss_tokens": 10}},
        {"id": "chatcmpl-agent", "choices": [{"delta": {"content": content}, "index": 0}]},
        {"id": "chatcmpl-agent", "choices": [{"delta": {}, "finish_reason": "stop", "index": 0}]},
    ]
    parts = [f"data: {json.dumps(c, ensure_ascii=False)}\n\n".encode() for c in chunks]
    parts.append(b"data: [DONE]\n\n")
    return b"".join(parts)


def _mock_transport():
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, content=_stream(_sse_body()))
    return httpx.MockTransport(handler)


def _stream(*parts: bytes):
    async def gen():
        for p in parts:
            yield p
    return gen()


@pytest.fixture()
def env():
    session = get_session_factory()()
    prefix = f"t-p502-{uuid.uuid4().hex[:8]}"
    user, _ = identity_service.create_user(
        session, actor_role="admin", username=f"{prefix}-user",
        password="t-P502-pw-abcdef-123456", display_name="P05-02 计量用户")
    provider = svc.create_provider(session, name=f"{prefix}-prov", kind="deepseek")
    secret = f"sk-synthetic-{uuid.uuid4().hex}"
    revision = svc.add_config_revision(
        session, provider_id=provider.id, base_url="https://model.invalid.example",
        model="deepseek-v4.1-flash", timeout_ms=15_000, max_retries=0, api_key=secret)
    price = svc.add_price_revision(
        session, provider_id=provider.id, model="deepseek-v4.1-flash", currency="USD",
        unit_tokens=1_000_000, input_mode="cache_split",
        cache_hit_price=Decimal("0.006"), cache_miss_price=Decimal("0.30"),
        output_price=Decimal("1.20"))
    svc.set_selection(session, provider_revision_id=revision.id, price_revision_id=price.id)
    session.commit()
    yield session, provider, revision, user
    session.flush()
    session.execute(delete(pmodels.ModelCall).where(pmodels.ModelCall.provider_id == provider.id))
    pointer = session.get(pmodels.ProviderSelection, svc.SELECTION_ROW_ID)
    if pointer is not None and pointer.provider_id == provider.id:
        session.execute(delete(pmodels.ProviderSelection).where(pmodels.ProviderSelection.id == 1))
        session.execute(pmodels.ProviderSelection.__table__.insert().values(
            id=1, provider_id=TEMPLATE_IDS[0],
            provider_revision_id=TEMPLATE_IDS[1], price_revision_id=TEMPLATE_IDS[2]))
    session.execute(delete(pmodels.PriceRevision).where(pmodels.PriceRevision.provider_id == provider.id))
    session.execute(delete(pmodels.ProviderRevision).where(pmodels.ProviderRevision.provider_id == provider.id))
    session.execute(delete(pmodels.Provider).where(pmodels.Provider.id == provider.id))
    session.execute(delete(identity_models.AuthSession).where(identity_models.AuthSession.user_id == user.id))
    session.execute(delete(identity_models.UserCustomerScope).where(identity_models.UserCustomerScope.user_id == user.id))
    session.execute(delete(identity_models.User).where(identity_models.User.id == user.id))
    session.commit()
    session.close()


def test_metered_chat_adapter_rounds_are_metered_and_pinned(env):
    session, provider, revision, user = env
    chunks_seen: list[dict] = []
    chat = make_metered_chat(
        get_session_factory(),
        context=CallContext(purpose="chat", user_id=user.id, task_ref="conv-test"),
        tools=build_tool_schemas(),
        on_chunk=chunks_seen.append,
        transport=_mock_transport(),
    )

    first = chat([{"role": "user", "content": "你好"}])
    second = chat([{"role": "user", "content": "你好"},
                   {"role": "assistant", "content": "好的。"},
                   {"role": "user", "content": "继续"}])

    assert first.ok and first.content == "好的。"
    assert second.ok and second.content == "好的。"
    assert any(c["type"] == "content_delta" for c in chunks_seen)

    rows = session.execute(
        select(pmodels.ModelCall).where(pmodels.ModelCall.provider_id == provider.id)
        .order_by(pmodels.ModelCall.step_ref)
    ).scalars().all()
    assert len(rows) == 2
    assert [r.step_ref for r in rows] == ["agent-round-1", "agent-round-2"]
    assert all(r.user_id == user.id for r in rows)
    # 两轮都固定在同一修订（首轮 pin，后续继承）
    assert {r.provider_revision_id for r in rows} == {revision.id}
