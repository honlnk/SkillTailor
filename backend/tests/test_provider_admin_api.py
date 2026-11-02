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
