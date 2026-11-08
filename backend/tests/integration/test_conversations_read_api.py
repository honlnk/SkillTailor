"""P05-04 回归：任务/运行读取、事件游标、SSE 流与快照恢复（真实 MySQL + 真实 HTTP）。

覆盖：
- 会话列表：仅本人会话、活动运行状态与待回答标记；他人对象一律 404；
- 快照：消息/活动运行/待答问题/事件游标（last_sequence）——刷新不重复的基线；
- 事件补发：sequence > after 单调不重复；信封含顺序/任务/运行/类型/时间；
- SSE 流：先补发后跟随（TestClient 流式读取 + 独立会话驱动真实 Worker 路径），
  Last-Event-ID 重连不重复；waiting_user/终态且事件排空后服务端收线；
- P10-03 复核：跨用户响应归属拒绝且无副作用、并发冲突答案恰一生效、
  回答与停止并发恰一生效、停用期间改授权后恢复不复活旧会话且权限即时生效。
"""

from __future__ import annotations

import json
import threading
import time
import uuid
from decimal import Decimal

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import delete, select

from app.infrastructure.checkpointer import build_checkpointer_from_settings
from app.infrastructure.db import get_session_factory
from app.main import create_app
from app.modules.agent.loop import AgentTurnResult
from app.modules.conversations import agent_runner, events
from app.modules.conversations.models import Conversation, ConversationMessage
from app.modules.identity import models as identity_models
from app.modules.identity import service as identity_service, sessions
from app.modules.jobs_models import Job
from app.modules.models import provider_models as pmodels
from app.modules.models import provider_service as svc
from app.modules.models.model_entry import ToolCallAggregated
from app.modules.runtime_models import Run, RunEvent, UserQuestion
from app.modules.worker import run_worker_once
from tests.fixtures import settle_password

PASSWORD = "t-P504-pw-abcdef-123456"
TEMPLATE_IDS = (
    "00000000-0000-0000-0000-ds0000000001",
    "00000000-0000-0000-0000-ds00000000c1",
    "00000000-0000-0000-0000-ds00000000p1",
)


# ---------------------------------------------------------------- fixture


@pytest.fixture()
def env(monkeypatch):
    """两个真实用户（客户范围 1/3）+ 合成 Provider + HTTP 客户端与令牌。"""
    session = get_session_factory()()
    prefix = f"t-p504-{uuid.uuid4().hex[:8]}"
    user, _ = identity_service.create_user(
        session, actor_role="admin", username=f"{prefix}-user",
        password=PASSWORD, display_name="P05-04 用户", customer_ids=[1, 3])
    other, _ = identity_service.create_user(
        session, actor_role="admin", username=f"{prefix}-other",
        password=PASSWORD, display_name="P05-04 他人", customer_ids=[2])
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

    settle_password(session, [user.id, other.id])  # 建模已改密的正常登录态
    user_token = sessions.login(
        session, username=f"{prefix}-user", password=PASSWORD,
        purpose=identity_models.SESSION_PURPOSE_USER).token
    other_token = sessions.login(
        session, username=f"{prefix}-other", password=PASSWORD,
        purpose=identity_models.SESSION_PURPOSE_USER).token
    client = TestClient(create_app(process="api"))
    saver = build_checkpointer_from_settings()
    monkeypatch.setattr(events, "POLL_INTERVAL_SECONDS", 0.05)

    yield {
        "session": session, "user": user, "other": other,
        "provider": provider, "client": client, "saver": saver,
        "headers": {"Authorization": f"Bearer {user_token}"},
        "other_headers": {"Authorization": f"Bearer {other_token}"},
    }

    session.rollback()
    session.flush()
    user_ids = [user.id, other.id]
    for uid in user_ids:
        run_ids = [r.id for r in session.execute(
            select(Run).where(Run.owner_user_id == uid)).scalars()]
        conversation_ids = [c.id for c in session.execute(
            select(Conversation).where(Conversation.owner_user_id == uid)).scalars()]
        for table, column in ((RunEvent, "task_id"), (UserQuestion, "run_id")):
            if run_ids:
                session.execute(delete(table).where(
                    getattr(table, column).in_(run_ids)))
        if run_ids:
            session.execute(delete(Job).where(Job.run_id.in_(run_ids)))
        if conversation_ids:
            session.execute(delete(ConversationMessage).where(
                ConversationMessage.conversation_id.in_(conversation_ids)))
            session.execute(delete(Conversation).where(
                Conversation.id.in_(conversation_ids)))
        if run_ids:
            session.execute(delete(Run).where(Run.id.in_(run_ids)))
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
        identity_models.AuthSession.user_id.in_(user_ids)))
    session.execute(delete(identity_models.UserCustomerScope).where(
        identity_models.UserCustomerScope.user_id.in_(user_ids)))
    session.execute(delete(identity_models.User).where(
        identity_models.User.id.in_(user_ids)))
    session.commit()
    session.close()


# ---------------------------------------------------------------- 辅助


def _ask_then_done_script():
    return [
        AgentTurnResult(ok=True, content="", tool_calls=[
            ToolCallAggregated(id="ask1", name="ask_user", arguments=json.dumps({
                "question": "要明细还是摘要？", "choices": ["明细", "摘要"]}))]),
        AgentTurnResult(ok=True, content="已按明细处理。"),
    ]


def _drain(env, *, limit: int = 10) -> list[dict]:
    outcomes = []
    for _ in range(limit):
        outcome = run_worker_once(env["saver"], f"t-p504-{uuid.uuid4().hex[:8]}",
                                  lease_seconds=60)
        if outcome["status"] == "idle":
            break
        outcomes.append(outcome)
    env["session"].commit()
    env["session"].expire_all()
    return outcomes


def _new_conversation(env) -> str:
    response = env["client"].post("/api/user/conversations", headers=env["headers"])
    assert response.status_code == 200, response.text
    return response.json()["conversation_id"]


def _submit(env, conversation_id: str, content: str) -> dict:
    response = env["client"].post(
        f"/api/user/conversations/{conversation_id}/messages",
        json={"content": content}, headers=env["headers"])
    assert response.status_code == 200, response.text
    return response.json()


def _parse_sse(lines: list[str]) -> list[dict]:
    frames = []
    current: dict = {}
    for line in lines:
        if line.startswith("id: "):
            current["id"] = int(line[4:])
        elif line.startswith("event: "):
            current["event"] = line[7:]
        elif line.startswith("data: "):
            current["data"] = json.loads(line[6:])
            # 心跳是传输层保活帧（P10-02/A18），无 id 无领域语义，不计入
            frames.append(current)
            current = {}
    return [f for f in frames if f.get("event") != "heartbeat"]


def _consume_stream(env, url: str, *, last_event_id: str | None = None,
                    timeout: float = 15.0) -> list[dict]:
    """在线程里读完整个 SSE 响应（服务端收线或超时）。"""
    headers = dict(env["headers"])
    if last_event_id is not None:
        headers["Last-Event-ID"] = last_event_id
    lines: list[str] = []
    connected = threading.Event()
    failure: list[BaseException] = []

    def reader():
        try:
            with env["client"].stream("GET", url, headers=headers) as response:
                connected.set()
                if response.status_code != 200:
                    failure.append(RuntimeError(
                        f"stream status {response.status_code}"))
                    return
                for line in response.iter_lines():
                    lines.append(line)
        except BaseException as exc:  # 线程内异常带回主线程断言
            failure.append(exc)

    thread = threading.Thread(target=reader, daemon=True)
    thread.start()
    assert connected.wait(timeout), "SSE 流未能建立连接"
    thread.join(timeout)
    assert not failure, failure
    return _parse_sse(lines)


# ---------------------------------------------------------------- 会话列表与归属


def test_list_conversations_scope_and_pending(env, monkeypatch):
    # 脚本跨会话顺序推进：第一轮直接完成，第二轮停在 ask
    monkeypatch.setattr(agent_runner, "chat_factory", _fake_chat([
        AgentTurnResult(ok=True, content="完成。"),
        _ask_then_done_script()[0],
    ]))
    done_cid = _new_conversation(env)
    _submit(env, done_cid, "第一轮")
    waiting_cid = _new_conversation(env)
    _submit(env, waiting_cid, "看订单")
    _drain(env)  # done → succeeded；waiting → waiting_user

    rows = env["client"].get(
        "/api/user/conversations", headers=env["headers"]).json()
    by_id = {r["conversation_id"]: r for r in rows}
    assert set(by_id) == {done_cid, waiting_cid}
    # 领取顺序不保证与提交顺序一致：按结果区分——一轮完成、一轮等待
    done = [cid for cid in (done_cid, waiting_cid)
            if by_id[cid]["active_run"] is None]
    assert len(done) == 1
    done_cid, waiting_cid = done[0], (
        waiting_cid if done[0] == done_cid else done_cid)
    assert by_id[done_cid]["pending_question_count"] == 0
    waiting = by_id[waiting_cid]
    assert waiting["active_run"]["status"] == "waiting_user"
    assert waiting["pending_question_count"] == 1

    # 他人视角：完全看不到（列表为空、直连 404）
    other_rows = env["client"].get(
        "/api/user/conversations", headers=env["other_headers"]).json()
    assert other_rows == []
    assert env["client"].get(
        f"/api/user/conversations/{waiting_cid}",
        headers=env["other_headers"]).status_code == 404
    other_run_id = waiting["active_run"]["run_id"]
    assert env["client"].get(
        f"/api/user/runs/{other_run_id}",
        headers=env["other_headers"]).status_code == 404
    assert env["client"].get(
        f"/api/user/runs/{other_run_id}/events",
        headers=env["other_headers"]).status_code == 404


def _fake_chat(script):
    """脚本化模型：index 在整个测试内跨运行顺序推进（恢复任务拿到下一段）。"""
    state = {"index": 0}

    def factory(*, actor, run, tools):
        def chat(messages):
            turn = script[state["index"]] if state["index"] < len(script) else \
                AgentTurnResult(ok=True, content="（脚本耗尽）")
            state["index"] += 1
            return turn
        return chat
    return factory


# ---------------------------------------------------------------- 快照与游标


def test_snapshot_is_refresh_baseline(env, monkeypatch):
    monkeypatch.setattr(agent_runner, "chat_factory", _fake_chat(
        _ask_then_done_script()))
    cid = _new_conversation(env)
    result = _submit(env, cid, "看一下 30 号订单")
    _drain(env)  # → waiting_user

    snapshot = env["client"].get(
        f"/api/user/conversations/{cid}", headers=env["headers"]).json()
    assert [m["role"] for m in snapshot["messages"]] == ["user"]
    active = snapshot["active_run"]
    assert active["status"] == "waiting_user" and active["run_id"] == result["run_id"]
    assert active["last_sequence"] == 2  # run_started + user_question
    question = snapshot["open_questions"][0]
    assert question["question"] == "要明细还是摘要？"
    assert question["options"] == {"choices": ["明细", "摘要"]}
    assert question["run_id"] == result["run_id"]

    # 快照游标之后没有历史遗漏（刷新不重复）；接受答案恢复到终态
    page = env["client"].get(
        f"/api/user/runs/{result['run_id']}/events?after={active['last_sequence']}",
        headers=env["headers"]).json()
    assert page["events"] == [] and page["run"]["status"] == "waiting_user"

    answer = env["client"].post(
        f"/api/user/conversations/{cid}/questions/{question['question_id']}/answers",
        json={"answer": "明细"}, headers=env["headers"])
    assert answer.status_code == 200 and answer.json()["status"] == "accepted"
    _drain(env)

    resumed = env["client"].get(
        f"/api/user/runs/{result['run_id']}/events?after={active['last_sequence']}",
        headers=env["headers"]).json()
    types = [e["type"] for e in resumed["events"]]
    assert types == ["user_question_resolved", "run_finished"]
    assert resumed["run"]["status"] == "succeeded"

    finished = env["client"].get(
        f"/api/user/conversations/{cid}", headers=env["headers"]).json()
    assert finished["active_run"] is None
    assert [m["role"] for m in finished["messages"]] == ["user", "assistant"]


def test_events_envelope_and_cursor_no_duplicates(env, monkeypatch):
    monkeypatch.setattr(agent_runner, "chat_factory", _fake_chat(
        [AgentTurnResult(ok=True, content="完成。")]))
    cid = _new_conversation(env)
    result = _submit(env, cid, "查订单")
    _drain(env)

    run_id = result["run_id"]
    page = env["client"].get(
        f"/api/user/runs/{run_id}/events", headers=env["headers"]).json()
    events = page["events"]
    assert [e["type"] for e in events] == ["run_started", "run_finished"]
    for envelope in events:
        assert set(envelope) == {"event_id", "sequence", "task_id", "run_id",
                                 "type", "occurred_at", "payload"}
        assert envelope["task_id"] == run_id and envelope["run_id"] == run_id
        assert envelope["occurred_at"] and envelope["event_id"]
    assert [e["sequence"] for e in events] == [1, 2]

    tail = env["client"].get(
        f"/api/user/runs/{run_id}/events?after=1",
        headers=env["headers"]).json()["events"]
    assert [e["sequence"] for e in tail] == [2]  # 游标之后不重复


# ---------------------------------------------------------------- SSE 流


def test_sse_lives_and_closes_on_terminal(env, monkeypatch):
    monkeypatch.setattr(agent_runner, "chat_factory", _fake_chat(
        [AgentTurnResult(ok=True, content="完成。")]))
    cid = _new_conversation(env)
    result = _submit(env, cid, "查订单")  # 运行已入队，Worker 未执行

    # TestClient 把整个 ASGI 响应缓冲到应用返回：读者线程自顾自消费（流在
    # 运行终态后由服务端收线），主线程并行驱动真实 Worker 路径——两个会话
    # 独立，无锁交叉；事件经轮询循环从已落库行补进流（live 跟随语义）。
    lines: list[str] = []
    failure: list[BaseException] = []

    def reader():
        try:
            with env["client"].stream(
                "GET", f"/api/user/runs/{result['run_id']}/events/stream",
                headers=env["headers"],
            ) as response:
                if response.status_code != 200:
                    failure.append(RuntimeError(
                        f"stream status {response.status_code}"))
                    return
                for line in response.iter_lines():
                    lines.append(line)
        except BaseException as exc:
            failure.append(exc)

    thread = threading.Thread(target=reader, daemon=True)
    thread.start()
    _drain(env)  # 流在线时执行：事件落库后进入流，终态排空 → 服务端收线
    thread.join(15)
    assert not failure, failure

    frames = _parse_sse(lines)
    assert [f["id"] for f in frames] == [1, 2]
    assert [f["event"] for f in frames] == ["run_started", "run_finished"]
    assert frames[-1]["data"]["payload"]["status"] == "succeeded"
    run = env["client"].get(
        f"/api/user/runs/{result['run_id']}", headers=env["headers"]).json()
    assert run["status"] == "succeeded"


def test_sse_waiting_user_closes_after_question_persisted(env, monkeypatch):
    monkeypatch.setattr(agent_runner, "chat_factory", _fake_chat(
        _ask_then_done_script()))
    cid = _new_conversation(env)
    result = _submit(env, cid, "看订单")
    _drain(env)  # → waiting_user

    frames = _consume_stream(
        env, f"/api/user/runs/{result['run_id']}/events/stream")
    # 收线前重发最近的问题事件作为收线标记（P05-07）：客户端以事件类型识别
    # “这是收线而非断连”，按 sequence 去重不重复入列
    assert [f["id"] for f in frames] == [1, 2, 2]
    assert [f["event"] for f in frames] == ["run_started", "user_question",
                                            "user_question"]
    assert frames[1]["data"] == frames[2]["data"]
    question_event = frames[1]["data"]
    assert question_event["payload"]["question"] == "要明细还是摘要？"

    # 事件先持久化再通知：快照里问题行已存在且与事件一致
    snapshot = env["client"].get(
        f"/api/user/conversations/{cid}", headers=env["headers"]).json()
    assert snapshot["open_questions"][0]["question_id"] == \
        question_event["payload"]["question_id"]


def test_sse_reconnect_into_waiting_resends_question_as_close_marker(
        env, monkeypatch):
    """重连进等待态（游标已越过问题事件）：收线帧重发问题事件，不误报断连。"""
    monkeypatch.setattr(agent_runner, "chat_factory", _fake_chat(
        _ask_then_done_script()))
    cid = _new_conversation(env)
    result = _submit(env, cid, "看订单")
    _drain(env)  # → waiting_user（事件 1 run_started、2 user_question）

    # Last-Event-ID=2：无新事件可补发，waiting 收线仍需给出收线标记
    frames = _consume_stream(
        env, f"/api/user/runs/{result['run_id']}/events/stream",
        last_event_id="2")
    assert [f["id"] for f in frames] == [2]
    assert [f["event"] for f in frames] == ["user_question"]
    assert frames[0]["data"]["payload"]["question"] == "要明细还是摘要？"


def test_sse_reconnect_last_event_id_no_duplicates(env, monkeypatch):
    monkeypatch.setattr(agent_runner, "chat_factory", _fake_chat(
        _ask_then_done_script()))
    cid = _new_conversation(env)
    result = _submit(env, cid, "看订单")
    _drain(env)  # → waiting_user（事件 1 run_started、2 user_question）

    snapshot = env["client"].get(
        f"/api/user/conversations/{cid}", headers=env["headers"]).json()
    question_id = snapshot["open_questions"][0]["question_id"]
    answer = env["client"].post(
        f"/api/user/conversations/{cid}/questions/{question_id}/answers",
        json={"answer": "摘要"}, headers=env["headers"])
    assert answer.status_code == 200
    _drain(env)  # → succeeded（事件 3 resolved、4 run_finished）

    # 重连：以 Last-Event-ID=2 接续，只补发缺失事件
    frames = _consume_stream(
        env, f"/api/user/runs/{result['run_id']}/events/stream",
        last_event_id="2")
    assert [f["id"] for f in frames] == [3, 4]
    assert [f["event"] for f in frames] == ["user_question_resolved",
                                            "run_finished"]
    assert frames[0]["data"]["payload"]["answer"] == {"value": "摘要"}


def test_sse_heartbeat_is_named_frame(env, monkeypatch):
    """心跳为具名事件帧而非注释行（P10-02/A18）。

    注释帧（: ping）对 EventSource 不可见——连接被代理/网关无声吞掉时
    客户端 onerror 永不触发，页面停在"执行中"直到手动刷新（实测）。具名
    心跳帧客户端可监听养活看门狗。心跳不带 id：不进 Last-Event-ID 游标。
    """
    from sqlalchemy import update

    monkeypatch.setattr(events, "HEARTBEAT_SECONDS", 0.3)
    monkeypatch.setattr(events, "POLL_INTERVAL_SECONDS", 0.1)
    session, user = env["session"], env["user"]
    cid = _new_conversation(env)
    result = _submit(env, cid, "看订单")  # 入队即停：流保持打开
    run_id = result["run_id"]
    session.execute(update(Run).where(Run.id == run_id).values(status="running"))
    session.commit()

    gen = events.stream_run_events(run_id, owner_user_id=user.id, after=0)
    frames: list[str] = []
    deadline = time.monotonic() + 3.0
    try:
        for frame in gen:
            frames.append(frame)
            if sum(1 for f in frames if "event: heartbeat" in f) >= 2:
                break
            assert time.monotonic() < deadline, "3s 内未见两帧心跳"
    finally:
        gen.close()

    heartbeats = [f for f in frames if "event: heartbeat" in f]
    assert len(heartbeats) >= 2
    assert not any(f.strip() == ": ping" for f in frames)  # 注释帧已废弃
    assert all("id:" not in f for f in heartbeats)  # 不进游标
    assert frames[0].startswith("retry: ")  # 首帧 retry 提示保留


# ---------------------------------------------------------------- 停止端点（P05-07）


def test_stop_endpoint_waiting_user(env, monkeypatch):
    """POST /stop：等待回答时停止 → cancelled；问题失效；他人会话 404。"""
    monkeypatch.setattr(agent_runner, "chat_factory", _fake_chat(
        _ask_then_done_script()))
    cid = _new_conversation(env)
    result = _submit(env, cid, "看订单")
    _drain(env)  # → waiting_user

    # 他人会话：与提交/回答一致的写路径归属拒绝（answer_rejected），不泄露细节
    other = env["client"].post(
        f"/api/user/conversations/{cid}/stop", headers=env["other_headers"])
    assert other.status_code == 400
    assert other.json()["error"]["code"] == "answer_rejected"

    response = env["client"].post(
        f"/api/user/conversations/{cid}/stop", headers=env["headers"])
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["status"] == "cancelled"
    assert body["run_id"] == result["run_id"]
    assert body["child_runs"] == {}

    snapshot = env["client"].get(
        f"/api/user/conversations/{cid}", headers=env["headers"]).json()
    assert snapshot["active_run"] is None  # 无进行中任务
    assert snapshot["open_questions"] == []  # 问题已失效

    # 终态后再次停止：400 明确拒绝
    again = env["client"].post(
        f"/api/user/conversations/{cid}/stop", headers=env["headers"])
    assert again.status_code == 400


def test_stop_endpoint_no_active_run(env, monkeypatch):
    """空闲会话停止：400 + stop_rejected 错误码。"""
    monkeypatch.setattr(agent_runner, "chat_factory", _fake_chat(
        _ask_then_done_script()))
    cid = _new_conversation(env)
    response = env["client"].post(
        f"/api/user/conversations/{cid}/stop", headers=env["headers"])
    assert response.status_code == 400
    assert response.json()["error"]["code"] == "stop_rejected"


# ---------------------------------------------------------------- P10-03 复核


def _parked_question(env, monkeypatch, content="看订单"):
    """推进到 waiting_user 并返回 (cid, run_id, question_id)。"""
    monkeypatch.setattr(agent_runner, "chat_factory", _fake_chat(
        _ask_then_done_script()))
    cid = _new_conversation(env)
    result = _submit(env, cid, content)
    _drain(env)
    snapshot = env["client"].get(
        f"/api/user/conversations/{cid}", headers=env["headers"]).json()
    assert snapshot["active_run"]["status"] == "waiting_user"
    return cid, result["run_id"], snapshot["open_questions"][0]["question_id"]


def _answer(env, cid: str, qid: str, answer: str, *, client=None, headers=None):
    return (client or env["client"]).post(
        f"/api/user/conversations/{cid}/questions/{qid}/answers",
        json={"answer": answer}, headers=headers or env["headers"])


def _resume_job_count(session, run_id: str) -> int:
    return len(session.execute(select(Job).where(
        Job.run_id == run_id, Job.kind == "conversation_resume")).scalars().all())


def test_cross_user_answer_rejected_without_effect(env, monkeypatch):
    """A08：B 对 A 的问题提交答案——与停止端点一致的归属拒绝（answer_rejected），
    问题保持 open、不产生恢复任务（拒绝即无副作用）。"""
    cid, run_id, qid = _parked_question(env, monkeypatch)

    response = _answer(env, cid, qid, "明细",
                       headers=env["other_headers"])
    assert response.status_code == 400
    assert response.json()["error"]["code"] == "answer_rejected"

    session = env["session"]
    session.rollback()
    session.expire_all()
    question = session.get(UserQuestion, qid)
    assert question.status == "open" and question.answer is None
    assert _resume_job_count(session, run_id) == 0

    # 本人作答不受影响：正常接受并推进
    accepted = _answer(env, cid, qid, "摘要")
    assert accepted.status_code == 200, accepted.text
    assert accepted.json()["status"] == "accepted"


def test_concurrent_conflicting_answers_exactly_one_effect(env, monkeypatch):
    """A08：双线程同时提交不同答案——行锁串行化，恰一个 accepted，
    另一个 409 answer_conflict；最终答案唯一且只产生一个恢复任务。"""
    cid, run_id, qid = _parked_question(env, monkeypatch)
    # 独立 TestClient（独立 portal）×2：真实并发请求
    clients = [TestClient(create_app(process="api")) for _ in range(2)]
    barrier = threading.Barrier(3)
    results: dict[str, object] = {}

    def submit(name: str, client: TestClient, answer: str) -> None:
        barrier.wait()
        response = _answer(env, cid, qid, answer, client=client)
        results[name] = (response.status_code, response.json())

    threads = [
        threading.Thread(target=submit, args=("a", clients[0], "明细")),
        threading.Thread(target=submit, args=("b", clients[1], "摘要")),
    ]
    for thread in threads:
        thread.start()
    barrier.wait()
    for thread in threads:
        thread.join(timeout=30)
    assert not any(thread.is_alive() for thread in threads), "并发提交未收敛"

    statuses = sorted(results[name][0] for name in ("a", "b"))
    assert statuses == [200, 409], results
    winner = "a" if results["a"][0] == 200 else "b"
    assert results[winner][1]["status"] == "accepted"
    loser = "b" if winner == "a" else "a"
    assert results[loser][1]["error"]["code"] == "answer_conflict"

    session = env["session"]
    session.rollback()
    session.expire_all()
    question = session.get(UserQuestion, qid)
    assert question.answer == {"value": "明细" if winner == "a" else "摘要"}
    assert _resume_job_count(session, run_id) == 1

    _drain(env)
    session.expire_all()
    run = session.get(Run, run_id)
    assert run.status == "succeeded"
    assert run.output == {"answer": "已按明细处理。"}  # 推进按胜出答案，恰一次


def test_concurrent_answer_vs_stop_exactly_one_wins(env, monkeypatch):
    """A09：回答与停止并发——先问题行后运行行的锁序串行化，恰一个 200：
    回答先到 → 停止 400 stop_rejected（运行继续推进成功）；
    停止先到 → 回答 400 answer_rejected（运行终态取消）。两种结局都合法。"""
    cid, run_id, qid = _parked_question(env, monkeypatch)
    clients = [TestClient(create_app(process="api")) for _ in range(2)]
    barrier = threading.Barrier(3)
    results: dict[str, object] = {}

    def answer() -> None:
        barrier.wait()
        response = _answer(env, cid, qid, "明细", client=clients[0])
        results["answer"] = (response.status_code, response.json())

    def stop() -> None:
        barrier.wait()
        response = clients[1].post(
            f"/api/user/conversations/{cid}/stop", headers=env["headers"])
        results["stop"] = (response.status_code, response.json())

    threads = [threading.Thread(target=answer),
               threading.Thread(target=stop)]
    for thread in threads:
        thread.start()
    barrier.wait()
    for thread in threads:
        thread.join(timeout=30)
    assert not any(thread.is_alive() for thread in threads), "竞态未收敛"

    codes = {name: results[name][0] for name in ("answer", "stop")}
    assert sorted(codes.values()) == [200, 400], results

    _drain(env)  # 若回答胜出：恢复任务推进到终态；若停止胜出：无任务可跑
    session = env["session"]
    session.rollback()
    session.expire_all()
    run = session.get(Run, run_id)
    question = session.get(UserQuestion, qid)
    if codes["answer"] == 200:
        # 回答获胜：停止被拒（答案已提交），运行按答案推进成功
        assert results["stop"][1]["error"]["code"] == "stop_rejected"
        assert run.status == "succeeded"
        assert question.status == "answered"
    else:
        # 停止获胜：回答被拒（问题已随取消失效），运行终态取消
        assert results["answer"][1]["error"]["code"] == "answer_rejected"
        assert run.status == "cancelled"
        assert question.status == "cancelled"


def test_disable_scope_change_then_recovery_permissions(env, monkeypatch):
    """A13：停用即撤会话；停用期间管理员替换客户白名单；恢复不复活旧会话
    （旧令牌仍 401，需重新登录），重登后旧运行仍可作答（冻结而非销毁）；
    但恢复执行遇授权版本变化按 R1.1 关闭式终止，新白名单即时生效。"""
    cid, run_id, qid = _parked_question(env, monkeypatch)
    session, user = env["session"], env["user"]

    # 停用：旧令牌立即失效，答案提交 401（不能借旧会话继续操作）。
    # actor 用独立管理员身份（服务层已校验角色与自停约束，此处聚焦用户侧语义）
    def _set_status(status: str) -> None:
        identity_service.set_user_status(
            session, actor_user_id=f"{env['user'].id}:admin-actor",
            actor_role=identity_models.ROLE_ADMIN,
            target_user_id=user.id, status=status)
        session.commit()

    _set_status(identity_models.STATUS_DISABLED)
    blocked = _answer(env, cid, qid, "明细")
    assert blocked.status_code == 401
    assert blocked.json()["error"]["detail"] == "session_revoked"

    # 停用期间替换客户白名单（1/3 → 2）
    identity_service.replace_customer_scope(
        session, user_id=user.id, customer_ids=[2])
    session.commit()

    # 恢复：旧令牌不复活，仍需重新登录
    _set_status(identity_models.STATUS_ACTIVE)
    still_blocked = _answer(env, cid, qid, "明细")
    assert still_blocked.status_code == 401

    # 重登后：同一开放问题仍可作答（冻结而非销毁）；但停用期间白名单已被
    # 替换（1/3 → 2），R1.1 在途授权锚定——恢复执行前发现授权版本变化，
    # 当前执行段关闭式终止（authorization_changed / actor_unavailable），
    # 不沿用旧范围继续查询；下一次运行才按新范围锚定。
    new_token = sessions.login(
        session, username=user.username, password=PASSWORD,
        purpose=identity_models.SESSION_PURPOSE_USER).token
    session.commit()
    new_headers = {"Authorization": f"Bearer {new_token}"}
    accepted = _answer(env, cid, qid, "明细", headers=new_headers)
    assert accepted.status_code == 200, accepted.text
    _drain(env)
    session.expire_all()
    run = session.get(Run, run_id)
    assert run.status == "failed"
    assert (run.error or {}).get("code") == "authorization_changed"

    # 授权范围即时生效：解析结果已是新白名单，旧白名单不残留
    from app.modules.tools.authorization import get_actor_scope
    scope = get_actor_scope(user.id)
    assert scope is not None and sorted(scope.customer_ids) == [2]
    assert identity_service.get_customer_scope(session, user.id) == [2]
