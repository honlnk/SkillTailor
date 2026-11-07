"""F4 失败先行：用户回答、动作确认与共享意图（问题 1/19/22/R-01/R-02）。

三组回归：
- 类型化答案（问题 22）：唯一答案入口只收字符串——数值/布尔/对象答案被
  HTTP 422 挡在门外；confirmation 靠 "true"/"false" 字符串特判转布尔，
  真布尔反而被拒。修复后：受限 JSON 值直达技能侧声明校验，原始类型贯穿
  持久化/恢复/输出；字符串不再隐式转型；布尔与数字在重复判定中不同值；
  旧确认问题缺动作快照拒绝执行（只读口径）。
- 暴露面统一（问题 1/R-01）：UserQuestion.action 快照已存库但会话快照、
  运行详情与 SSE 事件都不透出——用户无法核对正在确认的具体动作。修复后
  三面同构：kind + options（含选项文案 items）+ response_schema + action
  （动作名、绑定参数、内容哈希）。
- 上传确认流（问题 19）：模型自填 confirm_share=true 即直传共享版本，
  无用户回答绑定。修复后合法上传请求只产生绑定完整共享快照的确认问题
  （interrupt），用户经答案接口同意后执行（执行期复查身份/归属/内容哈希，
  经 F3 调用结果记录防重放）；拒绝返回「用户未共享」零版本；取消同理；
  模型布尔路径关闭。

旧实现 RED 证据（2026-11-07 实测）：
- 真布尔确认被拒「确认答案必须是 true/false」；"true" 字符串被接受；
- HTTP POST answer=42 → 422 validation error；
- 快照/详情/事件的 action 字段 KeyError（不存在）；
- upload_skill(confirm_share=true) 立即创建共享版本（无等待、无问题）。
"""

from __future__ import annotations

import json
import uuid
from decimal import Decimal

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import delete, select

from app.infrastructure.checkpointer import build_checkpointer_from_settings
from app.infrastructure.db import get_session_factory
from app.main import create_app
from app.modules.agent.loop import AgentTurnResult
from app.modules.conversations import agent_runner
from app.modules.conversations.service import (
    accept_conversation_answer,
    conversation_snapshot,
    stop_conversation,
    submit_message,
)
from app.modules.identity import models as identity_models
from app.modules.identity import service as identity_service, sessions
from app.modules.jobs_models import Job
from app.modules.models import provider_models as pmodels
from app.modules.models import provider_service as svc
from app.modules.models.model_entry import ToolCallAggregated
from app.modules.repository import models as repo_models
from app.modules.runtime_models import (
    Run,
    RunEvent,
    RunStep,
    ToolCallResult,
    UserQuestion,
)
from app.modules.skills import inspection, runner, storage
from app.modules.worker import run_worker_once
from tests.fixtures import cleanup_owned_skills, cleanup_repository, settle_password

PASSWORD = "t-PF4-pw-abcdef-123456"
TEMPLATE_IDS = (
    "00000000-0000-0000-0000-ds0000000001",
    "00000000-0000-0000-0000-ds00000000c1",
    "00000000-0000-0000-0000-ds00000000p1",
)
ORDER_ANCHOR = 30
ORDER_CUSTOMER = 27


# ---------------------------------------------------------------- 工作流样本


def _wf_number_ask() -> dict:
    """information 数值问答：答案必须是 JSON 数值，输出原样回填。"""
    return {
        "schema_version": "1.0", "id": "num-ask",
        "inputs_schema": {"type": "object", "properties": {},
                          "additionalProperties": False},
        "dependencies": [], "entry": "ask",
        "nodes": [
            {"id": "ask", "type": "ask_user", "kind": "information",
             "question": "要查几个？", "response_schema": {"type": "integer",
                                                           "minimum": 1},
             "next": "done"},
            {"id": "done", "type": "output",
             "value": {"n": {"ref": "steps.ask#"}}},
        ],
    }


def _wf_confirm() -> dict:
    """confirmation：同意执行注册查询动作（真实网关只读查询）。"""
    return {
        "schema_version": "1.0", "id": "order-confirm",
        "inputs_schema": {
            "type": "object",
            "properties": {"order_id": {"type": "integer", "minimum": 1}},
            "required": ["order_id"], "additionalProperties": False},
        "dependencies": [{"tool": "query_database", "contract_version": "1"}],
        "entry": "ask",
        "nodes": [
            {"id": "ask", "type": "ask_user", "kind": "confirmation",
             "question": "确认按订单号查询订单？",
             "response_schema": {"type": "boolean"},
             "action": {"name": "query_database",
                        "params": {"datasource": "demo-business",
                                   "resource": "orders",
                                   "filters": [{"field": "id", "op": "eq",
                                                "value": {"ref": "inputs#/order_id"}}],
                                   "fields": ["id"], "limit": 1}},
             "on_accept": "accepted"},
            {"id": "accepted", "type": "output", "value": {"confirmed": True}},
        ],
    }


def _files(workflow: dict) -> dict[str, str]:
    return {"SKILL.md": "# 测试技能\n查询订单。",
            "workflow.json": json.dumps(workflow, ensure_ascii=False)}


# ---------------------------------------------------------------- fixture


@pytest.fixture()
def env(monkeypatch):
    """用户（客户范围含订单 30 锚点）+ 合成 Provider + HTTP 客户端。"""
    session = get_session_factory()()
    prefix = f"t-pf4-{uuid.uuid4().hex[:8]}"
    user, _ = identity_service.create_user(
        session, actor_role="admin", username=f"{prefix}-user",
        password=PASSWORD, display_name="F4 用户",
        customer_ids=[1, 3, 4, ORDER_CUSTOMER])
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
    settle_password(session, [user.id])
    token = sessions.login(
        session, username=f"{prefix}-user", password=PASSWORD,
        purpose=identity_models.SESSION_PURPOSE_USER).token

    def _new_conversation(title=None) -> str:
        from app.modules.conversations.service import create_conversation
        conv = create_conversation(session, owner_user_id=user.id, title=title)
        return conv.id

    yield {
        "session": session, "user": user, "provider": provider,
        "new_conversation": _new_conversation,
        "client": TestClient(create_app()),
        "headers": {"Authorization": f"Bearer {token}"},
    }

    session.rollback()
    # 仓库行（外键 created_by → users）与个人技能先于用户删除；
    # cleanup_owned_skills 自带 rollback：仓库删除必须先行提交
    cleanup_repository(session, user.id, [user.id])
    session.commit()
    cleanup_owned_skills(session, [user.id])
    session.commit()
    run_ids = [r.id for r in session.execute(
        select(Run).where(Run.owner_user_id == user.id)).scalars()]
    from app.modules.conversations.models import Conversation, ConversationMessage

    conversation_ids = [c.id for c in session.execute(
        select(Conversation).where(Conversation.owner_user_id == user.id)).scalars()]
    # conversation_messages.run_id → runs：消息必须先于运行删除
    if conversation_ids:
        session.execute(delete(ConversationMessage).where(
            ConversationMessage.conversation_id.in_(conversation_ids)))
    if run_ids:
        session.execute(delete(ToolCallResult).where(
            ToolCallResult.run_id.in_(run_ids)))
        # runs.waiting_on_run_id → runs.id（父停泊指向子）：先解除自引用
        session.execute(Run.__table__.update().where(
            Run.id.in_(run_ids)).values(waiting_on_run_id=None))
        for table, column in ((RunEvent, "task_id"), (UserQuestion, "run_id"),
                              (RunStep, "run_id"), (Job, "run_id")):
            session.execute(delete(table).where(getattr(table, column).in_(run_ids)))
        session.execute(delete(Run).where(Run.id.in_(run_ids)))
    if conversation_ids:
        session.execute(delete(Conversation).where(
            Conversation.id.in_(conversation_ids)))
    session.execute(delete(pmodels.ModelCall).where(
        pmodels.ModelCall.provider_id == provider.id))
    pointer = session.get(pmodels.ProviderSelection, svc.SELECTION_ROW_ID)
    if pointer is not None and pointer.provider_id == provider.id:
        session.execute(delete(pmodels.ProviderSelection).where(
            pmodels.ProviderSelection.id == 1))
        session.execute(pmodels.ProviderSelection.__table__.insert().values(
            id=1, provider_id=TEMPLATE_IDS[0],
            provider_revision_id=TEMPLATE_IDS[1], price_revision_id=TEMPLATE_IDS[2]))
    session.execute(delete(pmodels.PriceRevision).where(
        pmodels.PriceRevision.provider_id == provider.id))
    session.execute(delete(pmodels.ProviderRevision).where(
        pmodels.ProviderRevision.provider_id == provider.id))
    session.execute(delete(pmodels.Provider).where(pmodels.Provider.id == provider.id))
    session.execute(delete(identity_models.AuthSession).where(
        identity_models.AuthSession.user_id == user.id))
    session.execute(delete(identity_models.UserCustomerScope).where(
        identity_models.UserCustomerScope.user_id == user.id))
    session.execute(delete(identity_models.User).where(
        identity_models.User.id == user.id))
    session.commit()
    session.close()


@pytest.fixture()
def saver():
    return build_checkpointer_from_settings()


# ---------------------------------------------------------------- 辅助


def _drain(saver, session, *, limit: int = 12) -> list[dict]:
    outcomes = []
    for _ in range(limit):
        outcome = run_worker_once(saver, f"test-{uuid.uuid4().hex[:8]}",
                                  lease_seconds=60)
        if outcome["status"] == "idle":
            break
        outcomes.append(outcome)
    session.commit()
    session.expire_all()
    return outcomes


def _run(session, run_id: str) -> Run:
    session.expire_all()
    return session.get(Run, run_id)


def _child_of(session, parent_id) -> list[Run]:
    return list(session.execute(
        select(Run).where(Run.parent_task_id == parent_id)
        .order_by(Run.created_at)).scalars())


def _events(session, run_id: str) -> list[RunEvent]:
    return list(session.execute(
        select(RunEvent).where(RunEvent.task_id == run_id)
        .order_by(RunEvent.sequence)).scalars())


def _tool_messages(round_messages: list[dict]) -> list[dict]:
    return [m for m in round_messages if m.get("role") == "tool"]


def _scripted_chat(script: list[AgentTurnResult]):
    seen: list[list[dict]] = []

    def factory(*, actor, run, tools):
        def chat(messages):
            seen.append([dict(m) for m in messages])
            idx = min(len(seen) - 1, len(script) - 1)
            return script[idx]
        return chat

    factory.seen = seen
    return factory


def _skill(env, workflow: dict):
    session = env["session"]
    skill, revision = storage.create_skill(
        session, owner_user_id=env["user"].id,
        name=f"技能-{uuid.uuid4().hex[:6]}", files=_files(workflow))
    session.commit()
    return skill, revision


def _run_workflow_call(skill_id: str, inputs: dict, call_id: str,
                       ) -> ToolCallAggregated:
    return ToolCallAggregated(id=call_id, name="run_workflow", arguments=json.dumps(
        {"skill_id": skill_id, "inputs": inputs}, ensure_ascii=False))


def _upload_call(*, skill_id: str, revision_id: str, display_version: str,
                 name: str | None = None, repository_skill_id: str | None = None,
                 call_id: str = "up1", confirm_share: bool | None = None,
                 ) -> ToolCallAggregated:
    args: dict = {"skill_id": skill_id, "revision_id": revision_id,
                  "display_version": display_version}
    if name:
        args["name"] = name
    if repository_skill_id:
        args["repository_skill_id"] = repository_skill_id
    if confirm_share is not None:  # 旧布尔授权路径（修复后应被关闭）
        args["confirm_share"] = confirm_share
    return ToolCallAggregated(id=call_id, name="upload_skill", arguments=json.dumps(
        args, ensure_ascii=False))


def _versions(session) -> list:
    return list(session.execute(
        select(repo_models.RepositoryVersion).order_by(
            repo_models.RepositoryVersion.created_at)).scalars())


def _ask_question(session, run_id: str) -> UserQuestion:
    return session.execute(
        select(UserQuestion).where(UserQuestion.run_id == run_id)).scalar_one()


# ---------------------------------------------------------------- A 类型化答案


def test_confirmation_boolean_accepted_and_action_executes(env, saver, monkeypatch):
    """真布尔确认：经会话答案端点接受 → 执行绑定的只读查询 → 输出原类型。"""
    session, user = env["session"], env["user"]
    skill, _ = _skill(env, _wf_confirm())
    monkeypatch.setattr(agent_runner, "chat_factory", _scripted_chat([
        AgentTurnResult(ok=True, content="", tool_calls=[
            _run_workflow_call(skill.id, {"order_id": ORDER_ANCHOR}, "call-a")]),
        AgentTurnResult(ok=True, content="已确认执行。"),
    ]))
    cid = env["new_conversation"]()
    result = submit_message(session, conversation_id=cid,
                            owner_user_id=user.id, content="查 30 号订单")
    _drain(saver, session)
    child = _child_of(session, result["run_id"])[0]
    assert _run(session, child.id).status == "waiting_user"
    question = _ask_question(session, child.id)

    outcome = accept_conversation_answer(
        session, conversation_id=cid, question_id=question.id,
        owner_user_id=user.id, answer=True)  # JSON 布尔，不是 "true" 字符串
    assert outcome["status"] == "accepted"
    session.expire_all()  # 接受路径经 core UPDATE 写入，刷出本会话缓存
    assert session.get(UserQuestion, question.id).answer == {"value": True}
    _drain(saver, session)

    child = _run(session, child.id)
    assert child.status == "succeeded"
    assert child.output == {"confirmed": True}
    assert _run(session, result["run_id"]).status == "succeeded"


def test_confirmation_string_true_no_longer_coerced(env, saver, monkeypatch):
    """字符串 "true" 不再隐式转型为布尔（决策 6：不通过字符串猜测类型）。"""
    session, user = env["session"], env["user"]
    skill, _ = _skill(env, _wf_confirm())
    monkeypatch.setattr(agent_runner, "chat_factory", _scripted_chat([
        AgentTurnResult(ok=True, content="", tool_calls=[
            _run_workflow_call(skill.id, {"order_id": ORDER_ANCHOR}, "call-a")]),
        AgentTurnResult(ok=True, content="已确认执行。"),
    ]))
    cid = env["new_conversation"]()
    result = submit_message(session, conversation_id=cid,
                            owner_user_id=user.id, content="查 30 号订单")
    _drain(saver, session)
    child = _child_of(session, result["run_id"])[0]
    question = _ask_question(session, child.id)

    from app.modules.conversations.service import AnswerRejected

    with pytest.raises(AnswerRejected):
        accept_conversation_answer(
            session, conversation_id=cid, question_id=question.id,
            owner_user_id=user.id, answer="true")
    session.rollback()
    assert session.get(UserQuestion, question.id).status == "open"


def test_number_answer_keeps_type_end_to_end_via_http(env, saver, monkeypatch):
    """数值答案经真实 HTTP 提交：持久化/恢复/输出保持整数（不是字符串）。"""
    session, user = env["session"], env["user"]
    skill, _ = _skill(env, _wf_number_ask())
    monkeypatch.setattr(agent_runner, "chat_factory", _scripted_chat([
        AgentTurnResult(ok=True, content="", tool_calls=[
            _run_workflow_call(skill.id, {}, "call-a")]),
        AgentTurnResult(ok=True, content="已按数量查询。"),
    ]))
    cid = env["new_conversation"]()
    result = submit_message(session, conversation_id=cid,
                            owner_user_id=user.id, content="查订单")
    _drain(saver, session)
    child = _child_of(session, result["run_id"])[0]
    question = _ask_question(session, child.id)

    response = env["client"].post(
        f"/api/user/conversations/{cid}/questions/{question.id}/answers",
        json={"answer": 12}, headers=env["headers"])
    assert response.status_code == 200, response.text
    assert response.json()["status"] == "accepted"
    _drain(saver, session)

    child = _run(session, child.id)
    assert child.status == "succeeded"
    assert child.output == {"n": 12}
    assert isinstance(child.output["n"], int)


def test_http_rejects_implicit_type_mismatch(env, saver, monkeypatch):
    """字符串不隐式转换成数值：数值问题收到 "12" 必须被拒（HTTP 层）。"""
    session, user = env["session"], env["user"]
    skill, _ = _skill(env, _wf_number_ask())
    monkeypatch.setattr(agent_runner, "chat_factory", _scripted_chat([
        AgentTurnResult(ok=True, content="", tool_calls=[
            _run_workflow_call(skill.id, {}, "call-a")]),
        AgentTurnResult(ok=True, content="已按数量查询。"),
    ]))
    cid = env["new_conversation"]()
    result = submit_message(session, conversation_id=cid,
                            owner_user_id=user.id, content="查订单")
    _drain(saver, session)
    child = _child_of(session, result["run_id"])[0]
    question = _ask_question(session, child.id)

    response = env["client"].post(
        f"/api/user/conversations/{cid}/questions/{question.id}/answers",
        json={"answer": "12"}, headers=env["headers"])
    assert response.status_code == 400  # AnswerRejected：按声明校验拒绝
    assert response.json()["error"]["code"]
    assert _run(session, child.id).status == "waiting_user"


def test_conversation_text_question_rejects_non_string(env, saver, monkeypatch):
    """对话本体 text 问题只收字符串：数值/对象答案结构化拒绝（不是 500）。"""
    session, user = env["session"], env["user"]
    monkeypatch.setattr(agent_runner, "chat_factory", _scripted_chat([
        AgentTurnResult(ok=True, content="", tool_calls=[
            ToolCallAggregated(id="ask1", name="ask_user", arguments=json.dumps(
                {"question": "备注说明？"}))]),
        AgentTurnResult(ok=True, content="已记录。"),
    ]))
    cid = env["new_conversation"]()
    result = submit_message(session, conversation_id=cid,
                            owner_user_id=user.id, content="补个备注")
    _drain(saver, session)
    run_id = result["run_id"]
    assert _run(session, run_id).status == "waiting_user"
    question = _ask_question(session, run_id)

    from app.modules.conversations.service import AnswerRejected

    with pytest.raises(AnswerRejected):
        accept_conversation_answer(session, conversation_id=cid,
                                   question_id=question.id,
                                   owner_user_id=user.id, answer=42)
    session.rollback()


def test_answer_value_equality_distinguishes_bool_and_number():
    """决策 6：布尔与数字在重复答案判定中是不同值（True != 1）。"""
    from app.modules.answers import answer_value_equal

    assert answer_value_equal(True, True)
    assert answer_value_equal(1, 1)
    assert not answer_value_equal(True, 1)
    assert not answer_value_equal(1, True)
    assert not answer_value_equal(0, False)
    assert answer_value_equal("1", "1")
    assert answer_value_equal({"a": [1, 2]}, {"a": [1, 2]})


def test_legacy_confirmation_without_action_snapshot_rejected(env, saver):
    """旧确认问题缺动作快照：不能借新界面获得执行权限（拒绝同意）。"""
    from app.modules.answers import AnswerRejected

    session, user = env["session"], env["user"]
    skill, _ = _skill(env, _wf_confirm())
    run = Run(id=f"pf4-leg-{uuid.uuid4().hex[:12]}", kind="workflow_run",
              owner_user_id=user.id, status="waiting_user",
              conversation_id=None, inputs={"order_id": ORDER_ANCHOR})
    session.add(run)
    session.flush()
    question = UserQuestion(
        id=f"{run.id}:ask:1", run_id=run.id, task_id=run.id, node_id="ask",
        sequence_no=1, owner_user_id=user.id, kind="confirmation",
        question_text="确认查询？", options=None,
        response_schema={"type": "boolean"},
        action=None, interrupt_id="ask:1", status="open")
    session.add(question)
    session.commit()

    with pytest.raises(AnswerRejected):
        runner.accept_skill_answer(session, run_id=run.id,
                                   question_id=question.id,
                                   owner_user_id=user.id, answer=True)
    session.rollback()
    # 拒绝（false）不受影响：不执行动作，走取消/拒绝收敛
    session.execute(delete(UserQuestion).where(UserQuestion.id == question.id))
    session.execute(delete(Run).where(Run.id == run.id))
    session.commit()


# ---------------------------------------------------------------- B 暴露面统一


def test_question_exposure_unified_across_surfaces(env, saver, monkeypatch):
    """会话快照/运行详情/SSE 事件三面同构：action 快照 + response_schema。"""
    session, user = env["session"], env["user"]
    skill, _ = _skill(env, _wf_confirm())
    monkeypatch.setattr(agent_runner, "chat_factory", _scripted_chat([
        AgentTurnResult(ok=True, content="", tool_calls=[
            _run_workflow_call(skill.id, {"order_id": ORDER_ANCHOR}, "call-a")]),
        AgentTurnResult(ok=True, content="已确认执行。"),
    ]))
    cid = env["new_conversation"]()
    result = submit_message(session, conversation_id=cid,
                            owner_user_id=user.id, content="查 30 号订单")
    _drain(saver, session)
    child = _child_of(session, result["run_id"])[0]
    question = _ask_question(session, child.id)

    # 会话快照：用户能核对具体动作（名称/绑定参数/内容哈希）与答案结构
    snap = conversation_snapshot(session, conversation_id=cid,
                                 owner_user_id=user.id)
    exposed = snap["open_questions"][0]
    assert exposed["question_id"] == question.id
    assert exposed["kind"] == "confirmation"
    assert exposed["response_schema"] == {"type": "boolean"}
    action = exposed["action"]
    assert action["name"] == "query_database"
    assert action["params"]["resource"] == "orders"
    assert action["params"]["filters"][0]["value"] == ORDER_ANCHOR  # 绑定后参数
    assert isinstance(action["content_hash"], str) and len(action["content_hash"]) == 64

    # 运行详情（P07-08 运行记录页）：同一问题结构
    detail = inspection.owned_skill_run_detail(
        session, actor_user_id=user.id, run_id=child.id)
    dq = detail["open_question"]
    assert dq["question_id"] == question.id
    assert dq["kind"] == "confirmation"
    assert dq["response_schema"] == {"type": "boolean"}
    assert dq["action"]["name"] == "query_database"
    assert dq["action"]["content_hash"] == action["content_hash"]

    # SSE 事件载荷：同样携带动作快照
    event = next(e for e in _events(session, child.id)
                 if e.event_type == "user_question")
    payload = event.payload
    assert payload["question_id"] == question.id
    assert payload["action"]["name"] == "query_database"
    assert payload["action"]["content_hash"] == action["content_hash"]

    # 对话侧事件补 kind（R-01：事件没有完整提供问题结构）
    monkeypatch.setattr(agent_runner, "chat_factory", _scripted_chat([
        AgentTurnResult(ok=True, content="", tool_calls=[
            ToolCallAggregated(id="ask2", name="ask_user", arguments=json.dumps(
                {"question": "还要继续吗？"}))]),
        AgentTurnResult(ok=True, content="好的。"),
    ]))
    cid2 = env["new_conversation"]()
    result2 = submit_message(session, conversation_id=cid2,
                             owner_user_id=user.id, content="继续")
    _drain(saver, session)
    conv_event = next(e for e in _events(session, result2["run_id"])
                      if e.event_type == "user_question")
    assert conv_event.payload["kind"] == "text"


# ---------------------------------------------------------------- C 上传确认流


def _drive_to_share_question(env, saver, monkeypatch, *, call,
                             second_turn="共享结果已处理。"):
    """提交 → 首轮 upload_skill 产生共享确认问题（interrupt）→ 等待。

    返回 (cid, run_id, question, factory)。
    """
    session, user = env["session"], env["user"]
    factory = _scripted_chat([
        AgentTurnResult(ok=True, content="", tool_calls=[call]),
        AgentTurnResult(ok=True, content=second_turn),
    ])
    monkeypatch.setattr(agent_runner, "chat_factory", factory)
    cid = env["new_conversation"]()
    result = submit_message(session, conversation_id=cid,
                            owner_user_id=user.id, content="共享这个技能")
    _drain(saver, session)
    return cid, result["run_id"], factory


def test_upload_generates_user_confirmation_not_immediate_version(
        env, saver, monkeypatch):
    """合法上传请求只生成绑定共享快照的确认问题；版本一个都不产生。"""
    session, user = env["session"], env["user"]
    skill, revision = _skill(env, _wf_number_ask())
    cid, run_id, _ = _drive_to_share_question(
        env, saver, monkeypatch, call=_upload_call(
            skill_id=skill.id, revision_id=revision.id,
            display_version="1.0.0", name=f"共享-{uuid.uuid4().hex[:6]}"))

    run = _run(session, run_id)
    assert run.status == "waiting_user"  # 等的是用户确认，不是模型布尔
    question = _ask_question(session, run_id)
    assert question.kind == "confirmation"
    action = question.action
    assert action["name"] == "share_skill"
    params = action["params"]
    assert params["revision_id"] == revision.id
    assert params["display_version"] == "1.0.0"
    assert params["skill_name"] == skill.name
    assert isinstance(params["content_hash"], str) and len(params["content_hash"]) == 64
    # 快照浮出确认界面（用户核对共享目标与内容）
    snap = conversation_snapshot(session, conversation_id=cid,
                                 owner_user_id=user.id)
    assert snap["open_questions"][0]["action"]["name"] == "share_skill"
    # 没有任何共享版本被创建
    assert _versions(session) == []


def test_upload_declined_by_user_returns_not_shared_and_no_version(
        env, saver, monkeypatch):
    """拒绝上传返回「用户未共享」的真实结果，不产生待验证版本。"""
    session, user = env["session"], env["user"]
    skill, revision = _skill(env, _wf_number_ask())
    shared_name = f"共享-{uuid.uuid4().hex[:6]}"
    cid, run_id, factory = _drive_to_share_question(
        env, saver, monkeypatch, call=_upload_call(
            skill_id=skill.id, revision_id=revision.id,
            display_version="1.0.0", name=shared_name))
    question = _ask_question(session, run_id)

    accept_conversation_answer(session, conversation_id=cid,
                               question_id=question.id,
                               owner_user_id=user.id, answer=False)
    _drain(saver, session)

    assert _run(session, run_id).status == "succeeded"
    tool_payload = json.loads(_tool_messages(factory.seen[1])[0]["content"])
    assert tool_payload["shared"] is False
    assert tool_payload["reason"] == "user_declined"
    assert _versions(session) == []


def test_upload_confirmed_creates_single_pending_version(
        env, saver, monkeypatch):
    """用户同意 → 恰一个待验证版本，绑定选定修订与本人归属。"""
    session, user = env["session"], env["user"]
    skill, revision = _skill(env, _wf_number_ask())
    shared_name = f"共享-{uuid.uuid4().hex[:6]}"
    cid, run_id, factory = _drive_to_share_question(
        env, saver, monkeypatch, call=_upload_call(
            skill_id=skill.id, revision_id=revision.id,
            display_version="1.0.0", name=shared_name))
    question = _ask_question(session, run_id)
    snapshot_hash = question.action["params"]["content_hash"]

    accept_conversation_answer(session, conversation_id=cid,
                               question_id=question.id,
                               owner_user_id=user.id, answer=True)
    _drain(saver, session)

    assert _run(session, run_id).status == "succeeded"
    versions = _versions(session)
    assert len(versions) == 1
    version = versions[0]
    assert version.status == "pending"  # 发布仍是管理员独立闸门
    assert version.source_revision_id == revision.id
    assert version.uploaded_by == user.id
    assert version.content_hash == snapshot_hash  # 确认的内容 = 上传的内容
    tool_payload = json.loads(_tool_messages(factory.seen[1])[0]["content"])
    assert tool_payload["version_id"] == version.id
    assert tool_payload["status"] == "pending"


def test_upload_with_model_boolean_is_rejected(env, saver, monkeypatch):
    """模型布尔授权路径关闭：confirm_share 参数被拒，零版本零确认。"""
    session, user = env["session"], env["user"]
    skill, revision = _skill(env, _wf_number_ask())
    cid, run_id, factory = _drive_to_share_question(
        env, saver, monkeypatch, call=_upload_call(
            skill_id=skill.id, revision_id=revision.id,
            display_version="1.0.0", name=f"共享-{uuid.uuid4().hex[:6]}",
            confirm_share=True))

    assert _run(session, run_id).status == "succeeded"  # 工具错误不拖垮对话
    tool_payload = json.loads(_tool_messages(factory.seen[1])[0]["content"])
    assert "error" in tool_payload
    assert _versions(session) == []
    assert session.execute(
        select(UserQuestion).where(UserQuestion.run_id == run_id)).scalar_one_or_none() \
        is None


def test_upload_cancelled_while_waiting_creates_no_version(
        env, saver, monkeypatch):
    """等待确认时取消运行：不产生共享版本（取消同理拒绝）。"""
    session, user = env["session"], env["user"]
    skill, revision = _skill(env, _wf_number_ask())
    cid, run_id, _ = _drive_to_share_question(
        env, saver, monkeypatch, call=_upload_call(
            skill_id=skill.id, revision_id=revision.id,
            display_version="1.0.0", name=f"共享-{uuid.uuid4().hex[:6]}"))
    assert _run(session, run_id).status == "waiting_user"

    stop_conversation(session, conversation_id=cid, owner_user_id=user.id)
    _drain(saver, session)

    assert _run(session, run_id).status == "cancelled"
    assert _versions(session) == []


def test_upload_confirmed_replay_keeps_single_version(env, saver, monkeypatch):
    """确认后的写动作经 F3 调用结果记录防重放：同批二次中断重放仍一版。"""
    session, user = env["session"], env["user"]
    skill, revision = _skill(env, _wf_number_ask())
    shared_name = f"共享-{uuid.uuid4().hex[:6]}"
    # 同批 [upload_skill, ask_user]：确认后节点重放，上传 dispatch 再次执行
    monkeypatch.setattr(agent_runner, "chat_factory", _scripted_chat([
        AgentTurnResult(ok=True, content="", tool_calls=[
            _upload_call(skill_id=skill.id, revision_id=revision.id,
                         display_version="1.0.0", name=shared_name),
            ToolCallAggregated(id="askb", name="ask_user", arguments=json.dumps(
                {"question": "共享后还要做什么？"}))]),
        AgentTurnResult(ok=True, content="完成。"),
    ]))
    cid = env["new_conversation"]()
    result = submit_message(session, conversation_id=cid,
                            owner_user_id=user.id, content="共享并继续")
    _drain(saver, session)
    run_id = result["run_id"]
    share_question = _ask_question(session, run_id)

    # 同意共享 → 节点重放：上传执行 + ask_user 再次中断
    accept_conversation_answer(session, conversation_id=cid,
                               question_id=share_question.id,
                               owner_user_id=user.id, answer=True)
    _drain(saver, session)
    assert _run(session, run_id).status == "waiting_user"  # 等 ask 问题
    questions = list(session.execute(
        select(UserQuestion).where(UserQuestion.run_id == run_id)
        .order_by(UserQuestion.created_at)).scalars())
    ask_question = next(q for q in questions if q.kind != "confirmation")

    # 回答 ask → 整节点再次重放（上传 dispatch 第二次执行 → F3 记录复用）
    accept_conversation_answer(session, conversation_id=cid,
                               question_id=ask_question.id,
                               owner_user_id=user.id, answer="没了")
    _drain(saver, session)

    assert _run(session, run_id).status == "succeeded"
    versions = _versions(session)
    assert len(versions) == 1  # 重放不产生第二个共享版本
    assert versions[0].source_revision_id == revision.id


# ---------------------------------------------------------------- 升级中止


def test_migration_upgrade_aborts_undrainable_waiting_runs(env):
    """旧等待运行升级中止策略（计划第 4 节第 7 条）：无法排水的等待运行
    （无开放问题可答、无恢复任务会推进）在迁移中明确取消并标记
    upgrade_aborted；可排水的（有开放问题 / 恢复任务在队列）保留等待，
    走兼容路径正常收敛，不伪造成功也不静默等待。"""
    from alembic import command
    from alembic.config import Config

    session = env["session"]
    user_id = env["user"].id
    stale = uuid.uuid4().hex       # 无开放问题、无恢复任务：只能静默悬挂
    drainable_q = uuid.uuid4().hex  # 有开放问题：文本对账兼容路径可答可排
    drainable_job = uuid.uuid4().hex  # 无问题但恢复任务在队列：服务会推进
    for run_id in (stale, drainable_q, drainable_job):
        session.add(Run(id=run_id, kind="conversation",
                        status="waiting_user", owner_user_id=user_id))
    session.commit()  # 先提交 runs：jobs.run_id 外键依赖
    session.add(UserQuestion(
        id=f"{drainable_q}:legacy-q", run_id=drainable_q, task_id=drainable_q,
        sequence_no=1, owner_user_id=user_id, kind="text",
        question_text="旧问题（无标识载荷）", status="open"))
    session.add(Job(
        id=uuid.uuid4().hex, kind="conversation_resume", status="queued",
        run_id=drainable_job, payload=json.dumps({
            "run_id": drainable_job, "question_id": "legacy-q",
            "answer": "是"})))
    session.commit()

    cfg = Config("alembic.ini")
    command.downgrade(cfg, "b8e3adc4b04e")
    try:
        command.upgrade(cfg, "head")

        session.expire_all()
        aborted = session.get(Run, stale)
        assert aborted.status == "cancelled"
        assert aborted.error["code"] == "upgrade_aborted"
        assert aborted.finished_at is not None
        # 仍可排水的两个运行保持等待（由兼容路径或恢复任务收敛）
        assert session.get(Run, drainable_q).status == "waiting_user"
        assert session.get(Run, drainable_job).status == "waiting_user"
        # 终态收敛有事件留痕（恰一条 run_finished(cancelled)，带去重键）
        finished = [e for e in _events(session, stale)
                    if e.event_type == "run_finished"]
        assert len(finished) == 1
        assert finished[0].dedup_key == "cancelled"
        assert finished[0].payload["status"] == "cancelled"
        assert finished[0].payload["reason"] == "upgrade_aborted"
    finally:
        session.rollback()
        command.upgrade(cfg, "head")  # 兜底：测试库停在 head
