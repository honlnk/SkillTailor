"""P04-03 回归：管理端 Provider API（真实 MySQL + 真实 HTTP）。

保存不自动切换、明确切换、连接测试端点接线与凭据不泄露。
"""

from __future__ import annotations

import json
import uuid
from decimal import Decimal

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import delete, select

from app.infrastructure.db import get_session_factory
from app.main import create_app
from app.modules.identity import models as identity_models
from app.modules.identity import models, service, sessions
from tests.fixtures import settle_password
from app.modules.models import provider_models as pmodels

TEMPLATE_IDS = (
    "00000000-0000-0000-0000-ds0000000001",
    "00000000-0000-0000-0000-ds00000000c1",
    "00000000-0000-0000-0000-ds00000000p1",
)


def _cleanup(session, prefix: str) -> None:
    ids = list(session.execute(
        select(pmodels.Provider.id).where(pmodels.Provider.name.like(f"{prefix}%"))).scalars())
    if ids:
        pointer = session.get(pmodels.ProviderSelection, 1)
        if pointer is not None and pointer.provider_id in ids:
            session.execute(delete(pmodels.ProviderSelection).where(pmodels.ProviderSelection.id == 1))
            session.execute(pmodels.ProviderSelection.__table__.insert().values(
                id=1, provider_id=TEMPLATE_IDS[0],
                provider_revision_id=TEMPLATE_IDS[1], price_revision_id=TEMPLATE_IDS[2]))
        session.execute(delete(pmodels.ModelCall).where(pmodels.ModelCall.provider_id.in_(ids)))
        session.execute(delete(pmodels.PriceRevision).where(pmodels.PriceRevision.provider_id.in_(ids)))
        session.execute(delete(pmodels.ProviderRevision).where(pmodels.ProviderRevision.provider_id.in_(ids)))
        session.execute(delete(pmodels.Provider).where(pmodels.Provider.id.in_(ids)))
    admin_ids = list(session.execute(
        select(models.User.id).where(models.User.username.like(f"{prefix}%"))).scalars())
    if admin_ids:
        # P09-07：本夹具触发的 Provider 写操作审计行一并清理（无外键，仅为不留脏数据）
        from app.modules.audit import models as audit_models
        session.execute(delete(audit_models.AdminAuditLog).where(
            audit_models.AdminAuditLog.actor_user_id.in_(admin_ids)))
        session.execute(delete(models.AuthSession).where(models.AuthSession.user_id.in_(admin_ids)))
        session.execute(delete(models.UserCustomerScope).where(models.UserCustomerScope.user_id.in_(admin_ids)))
        session.execute(delete(models.User).where(models.User.id.in_(admin_ids)))
    session.commit()


@pytest.fixture()
def env():
    session = get_session_factory()()
    prefix = f"t-p043-{uuid.uuid4().hex[:8]}"
    admin, _ = service.create_user(
        session, actor_role=identity_models.ROLE_ADMIN, username=f"{prefix}-root",
        password="root-pass-123456", role=identity_models.ROLE_ADMIN,
    )
    settle_password(session, [admin.id])  # 建模已改密的管理员登录态
    token = sessions.login(
        session, username=admin.username, password="root-pass-123456",
        purpose=identity_models.SESSION_PURPOSE_ADMIN,
    ).token
    client = TestClient(create_app(process="api"))
    headers = {"Authorization": f"Bearer {token}"}
    yield session, prefix, client, headers
    _cleanup(session, prefix)
    session.close()


def _create_provider(client, headers, name):
    r = client.post("/api/admin/providers", headers=headers, json={"name": name, "kind": "deepseek"})
    assert r.status_code == 201, r.text
    return r.json()


def test_create_and_duplicate_name(env):
    session, prefix, client, headers = env
    name = f"{prefix}-prov"
    body = _create_provider(client, headers, name)
    assert body["name"] == name and body["kind"] == "deepseek"
    assert body["config_revisions"] == [] and body["price_revisions"] == []

    r = client.post("/api/admin/providers", headers=headers, json={"name": name, "kind": "deepseek"})
    assert r.status_code == 422
    assert r.json()["error"]["code"] == "validation_failed"

    r = client.post("/api/admin/providers", headers=headers, json={"name": f"{prefix}-x", "kind": "openai"})
    assert r.status_code == 422  # 首版仅 deepseek


def test_save_does_not_auto_switch(env):
    session, prefix, client, headers = env
    name = f"{prefix}-prov"
    provider = _create_provider(client, headers, name)
    pid = provider["provider_id"]
    secret = f"sk-synthetic-{uuid.uuid4().hex}"

    r = client.post(f"/api/admin/providers/{pid}/config-revisions", headers=headers, json={
        "base_url": "https://api.deepseek.com", "model": "deepseek-flash",
        "timeout_ms": 30000, "max_retries": 1, "api_key": secret,
    })
    assert r.status_code == 201, r.text
    rev = r.json()["revision"]
    assert rev["has_api_key"] is True and rev["key_fingerprint"]
    assert r.json()["switched"] is False
    dumped = json.dumps(r.json())
    assert secret not in dumped and "api_key_ciphertext" not in dumped

    r = client.post(f"/api/admin/providers/{pid}/price-revisions", headers=headers, json={
        "model": "deepseek-flash", "currency": "USD", "unit_tokens": 1000000,
        "input_mode": "cache_split", "cache_hit_price": "0.006",
        "cache_miss_price": "0.30", "output_price": "1.20",
    })
    assert r.status_code == 201, r.text
    assert r.json()["switched"] is False

    # 当前指针仍指向模板（保存不自动切换）
    r = client.get("/api/admin/providers", headers=headers)
    assert r.status_code == 200
    current = r.json()["current"]
    assert current["provider_id"] == TEMPLATE_IDS[0]
    assert current["provider_revision"]["revision_id"] == TEMPLATE_IDS[1]
    # 列表响应不含任何密文/明文
    assert "api_key_ciphertext" not in r.text
    assert secret not in r.text


def test_explicit_switch_and_invariants(env):
    session, prefix, client, headers = env
    provider = _create_provider(client, headers, f"{prefix}-prov")
    pid = provider["provider_id"]
    secret = f"sk-synthetic-{uuid.uuid4().hex}"
    r = client.post(f"/api/admin/providers/{pid}/config-revisions", headers=headers, json={
        "base_url": "https://api.deepseek.com", "model": "deepseek-flash",
        "timeout_ms": 30000, "max_retries": 1, "api_key": secret,
    })
    rev_id = r.json()["revision"]["revision_id"]
    r = client.post(f"/api/admin/providers/{pid}/price-revisions", headers=headers, json={
        "model": "deepseek-flash", "currency": "USD", "unit_tokens": 1000000,
        "input_mode": "cache_split", "cache_hit_price": "0.006",
        "cache_miss_price": "0.30", "output_price": "1.20",
    })
    price_id = r.json()["price_revision"]["price_revision_id"]

    # 模型不一致的价格不能搭配
    r = client.post(f"/api/admin/providers/{pid}/price-revisions", headers=headers, json={
        "model": "deepseek-v4-pro", "currency": "USD", "unit_tokens": 1000000,
        "input_mode": "uniform", "input_price": "1", "output_price": "4",
    })
    other_price = r.json()["price_revision"]["price_revision_id"]
    r = client.post("/api/admin/providers/switch", headers=headers, json={
        "provider_revision_id": rev_id, "price_revision_id": other_price})
    assert r.status_code == 422 and "model" in r.json()["error"]["message"]

    r = client.post("/api/admin/providers/switch", headers=headers, json={
        "provider_revision_id": rev_id, "price_revision_id": price_id})
    assert r.status_code == 200, r.text
    assert r.json()["provider_revision"]["revision_id"] == rev_id
    # 指针仍单行
    pointers = session.execute(select(pmodels.ProviderSelection)).scalars().all()
    assert len(pointers) == 1

    # 无凭据不能访问
    r = client.post("/api/admin/providers/switch", json={
        "provider_revision_id": rev_id, "price_revision_id": price_id})
    assert r.status_code == 401


def test_model_calls_usage_view(env):
    """P04-08 用量视图：完整计价行有精确金额、不完整/无价行为待确定（final NULL），
    归属用户名与系统标识可见，响应不携带内容类字段。"""
    import uuid as uuid_mod
    from dataclasses import replace
    from datetime import datetime, timedelta, timezone
    from decimal import Decimal as D

    from app.modules.models import call_log
    from app.modules.models import provider_service as svc
    from app.modules.models.model_entry import (
        AttemptRecord,
        CallContext,
        ModelCallResult,
        PinnedModelConfig,
    )

    session, prefix, client, headers = env
    provider = _create_provider(client, headers, f"{prefix}-prov")
    pid = provider["provider_id"]
    r = client.post(f"/api/admin/providers/{pid}/config-revisions", headers=headers, json={
        "base_url": "https://model.invalid.example", "model": "deepseek-v4.1-flash",
        "timeout_ms": 15000, "max_retries": 1,
    })
    rev_id = r.json()["revision"]["revision_id"]
    r = client.post(f"/api/admin/providers/{pid}/price-revisions", headers=headers, json={
        "model": "deepseek-v4.1-flash", "currency": "USD", "unit_tokens": 1000000,
        "input_mode": "cache_split", "cache_hit_price": "0.006",
        "cache_miss_price": "0.30", "output_price": "1.20",
    })
    price_id = r.json()["price_revision"]["price_revision_id"]

    revision = session.get(pmodels.ProviderRevision, rev_id)
    price_row = session.get(pmodels.PriceRevision, price_id)
    snapshot = svc.snapshot_from_row(price_row)
    pinned = PinnedModelConfig(
        provider_id=pid, provider_name=provider["name"], revision_id=rev_id,
        revision_no=revision.revision_no, base_url=revision.base_url,
        model=revision.model, timeout_ms=revision.timeout_ms,
        max_retries=revision.max_retries, price_revision_id=price_id)
    now = datetime(2026, 11, 2, 12, 0, 0, tzinfo=timezone.utc)
    usage = {"prompt_tokens": 100, "completion_tokens": 50, "total_tokens": 150,
             "prompt_cache_hit_tokens": 10, "prompt_cache_miss_tokens": 90}
    ok_call = ModelCallResult(
        pinned=pinned, context=CallContext(purpose="chat", user_id=session_user_id(session, prefix)),
        attempts=[AttemptRecord(call_id=str(uuid_mod.uuid4()), attempt_no=1, status="succeeded",
                                responded_model="deepseek-v4.1-flash", finish_reason="stop",
                                started_at=now, finished_at=now + timedelta(seconds=2),
                                usage=usage, request_id="chatcmpl-1")])
    cancelled_call = ModelCallResult(
        pinned=pinned, context=CallContext(purpose="chat", user_id=session_user_id(session, prefix)),
        attempts=[AttemptRecord(call_id=str(uuid_mod.uuid4()), attempt_no=1, status="cancelled",
                                error_code="cancelled", started_at=now,
                                finished_at=now + timedelta(seconds=1), usage=None)])
    system_call = ModelCallResult(
        pinned=replace(pinned, price_revision_id=None),
        context=CallContext(purpose="connection_test", is_system=True),
        attempts=[AttemptRecord(call_id=str(uuid_mod.uuid4()), attempt_no=1, status="succeeded",
                                responded_model="deepseek-v4.1-flash", finish_reason="stop",
                                started_at=now, finished_at=now + timedelta(seconds=2),
                                usage=usage, request_id="chatcmpl-2", step_ref="basic")])
    for result, snap in ((ok_call, snapshot), (cancelled_call, snapshot), (system_call, None)):
        call_log.record_call_result(session, result, price_snapshot=snap)
    session.commit()

    r = client.get("/api/admin/model-calls", headers=headers, params={"limit": 200})
    assert r.status_code == 200, r.text
    body = r.json()
    rows = [c for c in body["calls"] if c["provider_id"] == pid]
    assert len(rows) == 3
    # 响应不含内容类字段（业务内容不出现在计量视图）
    assert all("content" not in c and "tool_calls" not in c and "usage_raw" not in c
               for c in body["calls"])
    by_purpose = {}
    for c in rows:
        by_purpose.setdefault(c["purpose"], []).append(c)
    chat_rows = by_purpose["chat"]
    ok_row = next(c for c in chat_rows if c["status"] == "succeeded")
    cancelled_row = next(c for c in chat_rows if c["status"] == "cancelled")
    # 完整计价行：精确小数金额（0.30*90 + 1.20*50 + 0.006*10)/1e6 = 0.08706/1000... 精确值
    assert ok_row["amount"]["final"] == "0.00008706"
    assert ok_row["amount"]["currency"] == "USD" and ok_row["usage"]["complete"] is True
    assert ok_row["username"] and ok_row["is_system"] is False
    # 取消行：待确定（final None），usage 不完整
    assert cancelled_row["amount"]["final"] is None
    assert cancelled_row["usage"]["complete"] is False
    # 系统行：用户名空、金额待确定且带原因
    sys_row = by_purpose["connection_test"][0]
    assert sys_row["is_system"] is True and sys_row["username"] is None and sys_row["user_id"] is None
    assert sys_row["amount"]["final"] is None and sys_row["amount"]["issues"]
    # 当时价格快照（P09-04）：与保存的价格修订同源；cache_split 双档输入价（input_price 为空）
    assert ok_row["price"]["revision_id"] == price_id
    assert ok_row["price"]["currency"] == "USD" and ok_row["price"]["unit_tokens"] == 1000000
    assert ok_row["price"]["input_mode"] == "cache_split"
    assert ok_row["price"]["input_price"] is None
    assert ok_row["price"]["cache_hit_price"] == "0.006"
    assert ok_row["price"]["cache_miss_price"] == "0.3"
    assert ok_row["price"]["output_price"] == "1.2"
    # 未计价系统行：价格快照全空；请求状态细节字段随行返回
    assert all(v is None for v in sys_row["price"].values())
    assert ok_row["first_chunk_latency_ms"] is None and ok_row["attempt_no"] == 1
    # 汇总：USD 组含不完整 → final None；未知币种组（无价系统行）也存在
    assert body["summary"]["USD"]["incomplete"] >= 1 and body["summary"]["USD"]["final"] is None
    assert body["summary"]["USD"]["count"] >= 2
    assert "未知币种" in body["summary"]
    # limit 参数生效
    r = client.get("/api/admin/model-calls", headers=headers, params={"limit": 1})
    assert len(r.json()["calls"]) == 1
    # 无凭据拒绝
    r = client.get("/api/admin/model-calls")
    assert r.status_code == 401


def test_model_calls_usage_filters(env):
    """P09-03 用量筛选：user_id/日期/Provider/模型/币种同时作用于明细与汇总，
    汇总在全量匹配行上计算（不受 limit 影响）；currency=UNKNOWN 下钻未计价行；
    filter_options.models 给出除 model 自身外的去重模型（切换不塌缩）。"""
    import uuid as uuid_mod
    from dataclasses import replace
    from datetime import datetime, timedelta, timezone

    from app.modules.models import call_log
    from app.modules.models import provider_service as svc
    from app.modules.models.model_entry import (
        AttemptRecord,
        CallContext,
        ModelCallResult,
        PinnedModelConfig,
    )

    session, prefix, client, headers = env
    provider = _create_provider(client, headers, f"{prefix}-prov")
    pid = provider["provider_id"]
    # 先完成全部 API 写入再读测试会话：REPEATABLE READ 下首次 SELECT 开快照，
    # 之后经 API 提交的行对本会话不可见（与既有用量测试同模式）
    r = client.post(f"/api/admin/providers/{pid}/config-revisions", headers=headers, json={
        "base_url": "https://model.invalid.example", "model": "deepseek-v4.1-flash",
        "timeout_ms": 15000, "max_retries": 1,
    })
    flash_id = r.json()["revision"]["revision_id"]
    r = client.post(f"/api/admin/providers/{pid}/price-revisions", headers=headers, json={
        "model": "deepseek-v4.1-flash", "currency": "USD", "unit_tokens": 1000000,
        "input_mode": "cache_split", "cache_hit_price": "0.006",
        "cache_miss_price": "0.30", "output_price": "1.20",
    })
    price_id = r.json()["price_revision"]["price_revision_id"]
    # 同 Provider 第二个模型：验证模型筛选与去重模型选项
    r = client.post(f"/api/admin/providers/{pid}/config-revisions", headers=headers, json={
        "base_url": "https://model.invalid.example", "model": "deepseek-v4.1-lite",
        "timeout_ms": 15000, "max_retries": 1,
    })
    lite_id = r.json()["revision"]["revision_id"]
    flash_rev = session.get(pmodels.ProviderRevision, flash_id)
    lite_rev = session.get(pmodels.ProviderRevision, lite_id)
    price_row = session.get(pmodels.PriceRevision, price_id)
    snapshot = svc.snapshot_from_row(price_row)
    uid = session_user_id(session, prefix)

    def pinned_for(rev):
        return PinnedModelConfig(
            provider_id=pid, provider_name=provider["name"], revision_id=rev.id,
            revision_no=rev.revision_no, base_url=rev.base_url, model=rev.model,
            timeout_ms=rev.timeout_ms, max_retries=rev.max_retries, price_revision_id=price_id)

    now = datetime(2026, 11, 2, 12, 0, 0, tzinfo=timezone.utc)
    usage = {"prompt_tokens": 100, "completion_tokens": 50, "total_tokens": 150,
             "prompt_cache_hit_tokens": 10, "prompt_cache_miss_tokens": 90}

    def attempt(responded, *, status="succeeded", error_code=None,
                usage_body=usage, request_id="chatcmpl"):
        return AttemptRecord(call_id=str(uuid_mod.uuid4()), attempt_no=1, status=status,
                             responded_model=responded, finish_reason="stop",
                             started_at=now, finished_at=now + timedelta(seconds=2),
                             usage=usage_body, request_id=request_id)

    results = [
        # 用户 chat：完整计价 USD
        (ModelCallResult(pinned=pinned_for(flash_rev),
                         context=CallContext(purpose="chat", user_id=uid),
                         attempts=[attempt("deepseek-v4.1-flash")]), snapshot),
        # 用户 chat：取消 → 不完整计费 USD
        (ModelCallResult(pinned=pinned_for(flash_rev),
                         context=CallContext(purpose="chat", user_id=uid),
                         attempts=[attempt("deepseek-v4.1-flash", status="cancelled",
                                           error_code="cancelled", usage_body=None)]),
         snapshot),
        # 用户 chat：lite 模型完整计价 USD
        (ModelCallResult(pinned=pinned_for(lite_rev),
                         context=CallContext(purpose="chat", user_id=uid),
                         attempts=[attempt("deepseek-v4.1-lite", request_id="chatcmpl-lite")]),
         snapshot),
        # 系统连接测试：无价格快照 → 未知币种
        (ModelCallResult(pinned=replace(pinned_for(flash_rev), price_revision_id=None),
                         context=CallContext(purpose="connection_test", is_system=True),
                         attempts=[attempt("deepseek-v4.1-flash", request_id="chatcmpl-sys")]),
         None),
    ]
    call_ids = []
    for result, snap in results:
        call_log.record_call_result(session, result, price_snapshot=snap)
        call_ids.append(result.attempts[0].call_id)
    session.commit()

    base = {"provider_id": pid, "limit": 200}
    # Provider 全量：USD 3 行（完整 2 + 不完整 1）+ 未计价系统 1 行
    body = client.get("/api/admin/model-calls", headers=headers, params=base).json()
    assert len(body["calls"]) == 4
    assert body["summary"]["USD"]["count"] == 3 and body["summary"]["USD"]["incomplete"] == 1
    assert body["summary"]["未知币种"]["count"] == 1
    assert body["filter_options"]["models"] == ["deepseek-v4.1-flash", "deepseek-v4.1-lite"]

    # 汇总不受 limit 影响：limit=1 只截明细页，汇总仍统计全量匹配行
    body = client.get("/api/admin/model-calls", headers=headers,
                      params={**base, "limit": 1}).json()
    assert len(body["calls"]) == 1
    assert body["summary"]["USD"]["count"] == 3

    # 用户筛选：系统行（user_id NULL）不归属任何用户，未知币种组随之消失
    body = client.get("/api/admin/model-calls", headers=headers,
                      params={**base, "user_id": uid}).json()
    assert len(body["calls"]) == 3 and all(c["purpose"] == "chat" for c in body["calls"])
    assert body["summary"]["USD"]["count"] == 3
    assert "未知币种" not in body["summary"]

    # 模型筛选：flash → 3 行（含系统行）；模型选项排除 model 自身条件不塌缩
    body = client.get("/api/admin/model-calls", headers=headers,
                      params={**base, "model": "deepseek-v4.1-flash"}).json()
    assert len(body["calls"]) == 3
    assert body["summary"]["USD"]["count"] == 2 and body["summary"]["未知币种"]["count"] == 1
    assert body["filter_options"]["models"] == ["deepseek-v4.1-flash", "deepseek-v4.1-lite"]
    # 模型名精确匹配（不做模糊包含）
    body = client.get("/api/admin/model-calls", headers=headers,
                      params={**base, "model": "deepseek-v4"}).json()
    assert body["calls"] == [] and body["summary"] == {}

    # 币种下钻：UNKNOWN 只剩未计价行；USD 只剩计价行
    body = client.get("/api/admin/model-calls", headers=headers,
                      params={**base, "currency": "UNKNOWN"}).json()
    assert len(body["calls"]) == 1 and body["calls"][0]["is_system"] is True
    assert list(body["summary"]) == ["未知币种"] and body["summary"]["未知币种"]["count"] == 1
    body = client.get("/api/admin/model-calls", headers=headers,
                      params={**base, "currency": "USD"}).json()
    assert len(body["calls"]) == 3 and "未知币种" not in body["summary"]

    # 日期筛选（UTC 口径，date_to 含当日）：按落库 created_at 取当日 → 全量；次日起 → 空
    created = session.get(pmodels.ModelCall, call_ids[0]).created_at
    day = created.date()
    body = client.get("/api/admin/model-calls", headers=headers,
                      params={**base, "date_from": day.isoformat(),
                              "date_to": day.isoformat()}).json()
    assert len(body["calls"]) == 4
    body = client.get("/api/admin/model-calls", headers=headers,
                      params={**base, "date_from": (day + timedelta(days=1)).isoformat()}).json()
    assert body["calls"] == [] and body["summary"] == {}


def session_user_id(session, prefix: str) -> str:
    """env fixture 的临时管理员也是计量归属可用的真实用户（用户行已存在）。"""
    row = session.execute(
        select(models.User.id).where(models.User.username.like(f"{prefix}%"))
        .order_by(models.User.username)).scalars().first()
    assert row
    return row


def test_connection_test_endpoint(env, monkeypatch):
    session, prefix, client, headers = env
    provider = _create_provider(client, headers, f"{prefix}-prov")
    pid = provider["provider_id"]
    secret = f"sk-synthetic-{uuid.uuid4().hex}"
    r = client.post(f"/api/admin/providers/{pid}/config-revisions", headers=headers, json={
        "base_url": "https://api.deepseek.com", "model": "deepseek-flash",
        "timeout_ms": 30000, "max_retries": 0, "api_key": secret,
    })
    with_key = r.json()["revision"]["revision_id"]
    r = client.post(f"/api/admin/providers/{pid}/config-revisions", headers=headers, json={
        "base_url": "https://api.deepseek.com", "model": "deepseek-flash",
        "timeout_ms": 30000, "max_retries": 0,
    })
    keyless = r.json()["revision"]["revision_id"]

    # 无 Key 修订快速失败
    r = client.post(f"/api/admin/providers/{pid}/connection-test", headers=headers,
                    json={"revision_id": keyless})
    assert r.status_code == 422 and "api key" in r.json()["error"]["message"]

    # 正常路径：monkeypatch 真实网络调用（网络行为由 test_connection_test 覆盖）
    from datetime import datetime, timezone

    from app.modules.models import connection_test as ct
    captured = {}
    now = datetime(2026, 11, 2, 12, 0, 0, tzinfo=timezone.utc)

    def fake_run(revision, api_key, **kwargs):
        captured["revision_id"] = revision.id
        captured["api_key"] = api_key
        return {"ok": True,
                "basic": {"ok": True, "latency_ms": 12},
                "tool_call": {"ok": True, "function_name": "get_weather"},
                "requests": [
                    {"call_id": str(uuid.uuid4()), "attempt_no": 1, "step_ref": "basic",
                     "status": "succeeded", "error_code": None, "responded_model": revision.model,
                     "usage": {"prompt_tokens": 5, "completion_tokens": 2, "total_tokens": 7,
                               "prompt_cache_hit_tokens": 0, "prompt_cache_miss_tokens": 5},
                     "request_id": "chatcmpl-1", "started_at": now, "finished_at": now},
                    {"call_id": str(uuid.uuid4()), "attempt_no": 2, "step_ref": "tool:required_string",
                     "status": "succeeded", "error_code": None, "responded_model": revision.model,
                     "usage": {"prompt_tokens": 30, "completion_tokens": 4, "total_tokens": 34,
                               "prompt_cache_hit_tokens": 0, "prompt_cache_miss_tokens": 30},
                     "request_id": "chatcmpl-2", "started_at": now, "finished_at": now},
                ],
                "tested_at": "2026-11-02T00:00:00+00:00"}

    monkeypatch.setattr(ct, "run_connection_test", fake_run)
    r = client.post(f"/api/admin/providers/{pid}/connection-test", headers=headers,
                    json={"revision_id": with_key})
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["result"]["ok"] is True
    # P10-01 修复：tested_at 提升到顶层（契约 AdminConnectionTestResult 与页面读取位置）
    assert body["tested_at"] == "2026-11-02T00:00:00+00:00"
    assert body["attribution"] == "system_admin" and body["actor_user_id"]
    assert captured["revision_id"] == with_key and captured["api_key"] == secret
    assert secret not in json.dumps(body)  # 结果不回显凭据

    # P04-07：每次实际请求计量入 model_calls，归属系统管理，不混入普通用户
    assert body["recorded_calls"] == 2
    rows = session.execute(
        select(pmodels.ModelCall).where(pmodels.ModelCall.provider_id == pid)
        .order_by(pmodels.ModelCall.attempt_no)
    ).scalars().all()
    assert len(rows) == 2
    for row in rows:
        assert row.is_system is True and row.user_id is None  # 系统归属
        assert row.purpose == "connection_test"
        assert row.price_revision_id is None  # 价格快照未知
        assert row.final_amount_numerator is None  # 金额待确定，不是确定的零
        assert row.amount_issues == "price_snapshot_missing"
        assert row.usage_complete is True  # fake 带完整 usage
    assert (rows[0].attempt_no, rows[0].step_ref) == (1, "basic")
    assert rows[0].usage_raw["total_tokens"] == 7

    # 跨 Provider 修订号被拒
    r = client.post(f"/api/admin/providers/{TEMPLATE_IDS[0]}/connection-test", headers=headers,
                    json={"revision_id": with_key})
    assert r.status_code == 404
