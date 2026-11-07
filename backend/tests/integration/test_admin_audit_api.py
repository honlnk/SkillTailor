"""P09-07 管理操作审计测试（真实 MySQL + 真实 HTTP）。

覆盖四类写入点：Provider 维护（新建/配置修订/价格修订/切换）、账号操作
（创建/范围/启停/重置）、仓库状态流转与推荐指针。成功与业务失败
（AppError）均落 admin_audit_log；查询端点可按动作/对象类型/结果过滤；
审计行绝不包含生成口令（只记 password_generated 布尔值）。
守卫：用户端会话访问审计查询 401。
"""

from __future__ import annotations

import json
import uuid

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import delete, select

from app.infrastructure.db import get_session_factory
from app.main import create_app
from app.modules.audit import models as audit_models
from app.modules.identity import models as identity_models
from app.modules.identity import service as identity_service, sessions
from app.modules.models import provider_models as pmodels
from app.modules.repository import models as repo_models
from app.modules.repository import storage as repo_storage
from app.modules.skills import storage as skill_storage
from tests.fixtures import settle_password

PASSWORD = "t-P907-pw-abcdef-123456"

# 模板 Provider 三元组（指针复位用，与 test_provider_admin_api 同源）
TEMPLATE_IDS = (
    "00000000-0000-0000-0000-ds0000000001",
    "00000000-0000-0000-0000-ds00000000c1",
    "00000000-0000-0000-0000-ds00000000p1",
)


def _wf() -> dict:
    return {
        "schema_version": "1.0",
        "id": "audit-repo-flow",
        "inputs_schema": {
            "type": "object",
            "properties": {"order_id": {"type": "integer", "minimum": 1}},
            "required": ["order_id"],
        },
        "dependencies": [{"tool": "query_database", "contract_version": "1"}],
        "entry": "lookup",
        "nodes": [
            {"id": "lookup", "type": "tool", "tool": "query_database",
             "arguments": {"datasource": "demo-business", "resource": "orders",
                           "filters": [{"field": "id", "op": "eq",
                                        "value": {"ref": "inputs#/order_id"}}],
                           "limit": 1},
             "next": "done"},
            {"id": "done", "type": "output",
             "value": {"order": {"ref": "steps.lookup#/data/0"}}},
        ],
    }


def _files() -> dict[str, str]:
    return {
        "SKILL.md": "# 审计测试技能\n按订单号查询订单。",
        "workflow.json": json.dumps(_wf(), ensure_ascii=False),
    }


@pytest.fixture()
def env():
    session = get_session_factory()()
    prefix = f"t-p907-{uuid.uuid4().hex[:8]}"
    admin, _ = identity_service.create_user(
        session, actor_role="admin", username=f"{prefix}-root",
        password=PASSWORD, display_name="P09-07 管理员", role="admin")
    user, _ = identity_service.create_user(
        session, actor_role="admin", username=f"{prefix}-user",
        password=PASSWORD, display_name="P09-07 普通用户")

    # 直接入库一个 pending 共享版本（状态流转/推荐指针的操作对象）
    skill = repo_storage.create_skill(
        session, name=f"{prefix}-共享技能", uploaded_by=admin.id,
        summary="审计测试用")
    version = repo_storage.create_version(
        session, skill=skill, files=_files(), uploaded_by=admin.id,
        display_version="1.0.0-audit")
    session.commit()

    settle_password(session, [admin.id, user.id])  # 建模已改密
    admin_token = sessions.login(
        session, username=f"{prefix}-root", password=PASSWORD,
        purpose=identity_models.SESSION_PURPOSE_ADMIN).token
    user_token = sessions.login(
        session, username=f"{prefix}-user", password=PASSWORD,
        purpose=identity_models.SESSION_PURPOSE_USER).token
    client = TestClient(create_app(process="api"))

    yield {
        "session": session, "prefix": prefix, "admin": admin, "user": user,
        "skill": skill, "version": version, "client": client,
        "admin_headers": {"Authorization": f"Bearer {admin_token}"},
        "user_headers": {"Authorization": f"Bearer {user_token}"},
    }

    session.rollback()
    # 审计行先清（含成功与失败两路径的行）
    session.execute(delete(audit_models.AdminAuditLog).where(
        audit_models.AdminAuditLog.actor_user_id.in_([admin.id, user.id])))
    # 仓库（只清本夹具技能：先摘推荐指针再删版本/文件/技能）
    session.execute(repo_models.RepositorySkill.__table__.update().where(
        repo_models.RepositorySkill.id == skill.id).values(
        recommended_version_id=None))
    session.execute(delete(repo_models.RepositoryFile).where(
        repo_models.RepositoryFile.version_id.in_(select(
            repo_models.RepositoryVersion.id).where(
            repo_models.RepositoryVersion.repository_skill_id == skill.id))))
    session.execute(delete(repo_models.RepositoryVersion).where(
        repo_models.RepositoryVersion.repository_skill_id == skill.id))
    session.execute(delete(repo_models.RepositorySkill).where(
        repo_models.RepositorySkill.id == skill.id))
    # Provider（前缀匹配；指针若指向本组先复位到模板三元组）
    pids = list(session.execute(select(pmodels.Provider.id).where(
        pmodels.Provider.name.like(f"{prefix}%"))).scalars())
    if pids:
        pointer = session.get(pmodels.ProviderSelection, 1)
        if pointer is not None and pointer.provider_id in pids:
            session.execute(delete(pmodels.ProviderSelection).where(
                pmodels.ProviderSelection.id == 1))
            session.execute(pmodels.ProviderSelection.__table__.insert().values(
                id=1, provider_id=TEMPLATE_IDS[0],
                provider_revision_id=TEMPLATE_IDS[1], price_revision_id=TEMPLATE_IDS[2]))
        session.execute(delete(pmodels.ModelCall).where(
            pmodels.ModelCall.provider_id.in_(pids)))
        session.execute(delete(pmodels.PriceRevision).where(
            pmodels.PriceRevision.provider_id.in_(pids)))
        session.execute(delete(pmodels.ProviderRevision).where(
            pmodels.ProviderRevision.provider_id.in_(pids)))
        session.execute(delete(pmodels.Provider).where(
            pmodels.Provider.id.in_(pids)))
    # 用户（前缀匹配，含经 API 创建的普通用户）
    uids = list(session.execute(select(identity_models.User.id).where(
        identity_models.User.username.like(f"{prefix}%"))).scalars())
    if uids:
        session.execute(delete(identity_models.AuthSession).where(
            identity_models.AuthSession.user_id.in_(uids)))
        session.execute(delete(identity_models.UserCustomerScope).where(
            identity_models.UserCustomerScope.user_id.in_(uids)))
        session.execute(delete(identity_models.User).where(
            identity_models.User.id.in_(uids)))
    session.commit()
    session.close()


def _my_logs(env, **params) -> list[dict]:
    """取本夹具管理员产生的审计行（其他测试/种子行按操作者过滤掉）。"""
    query = {"limit": 200, **params}
    resp = env["client"].get("/api/admin/audit-logs",
                             headers=env["admin_headers"], params=query)
    assert resp.status_code == 200, resp.text
    return [row for row in resp.json()["logs"]
            if row["actor_user_id"] == env["admin"].id]


def test_provider_actions_audited(env):
    client, headers, prefix = env["client"], env["admin_headers"], env["prefix"]

    resp = client.post("/api/admin/providers", headers=headers,
                       json={"name": f"{prefix}-p", "kind": "deepseek"})
    assert resp.status_code == 201, resp.text
    provider_id = resp.json()["provider_id"]

    resp = client.post(f"/api/admin/providers/{provider_id}/config-revisions",
                       headers=headers,
                       json={"base_url": "https://api.example.test",
                             "model": "audit-model", "timeout_ms": 30000,
                             "max_retries": 1})
    assert resp.status_code == 201, resp.text
    revision_id = resp.json()["revision"]["revision_id"]

    resp = client.post(f"/api/admin/providers/{provider_id}/price-revisions",
                       headers=headers,
                       json={"model": "audit-model", "currency": "USD",
                             "unit_tokens": 1000000, "input_mode": "uniform",
                             "input_price": "1.5", "output_price": "2"})
    assert resp.status_code == 201, resp.text
    price_id = resp.json()["price_revision"]["price_revision_id"]

    resp = client.post(f"/api/admin/providers/{provider_id}/price-revisions",
                       headers=headers,
                       json={"model": "audit-model-b", "currency": "USD",
                             "unit_tokens": 1000000, "input_mode": "uniform",
                             "input_price": "1", "output_price": "1"})
    assert resp.status_code == 201, resp.text
    other_price_id = resp.json()["price_revision"]["price_revision_id"]

    # 成功切换；再以模型不一致的价格修订失败切换；不存在的 Provider 存修订 404
    resp = client.post("/api/admin/providers/switch", headers=headers,
                       json={"provider_revision_id": revision_id,
                             "price_revision_id": price_id})
    assert resp.status_code == 200, resp.text
    resp = client.post("/api/admin/providers/switch", headers=headers,
                       json={"provider_revision_id": revision_id,
                             "price_revision_id": other_price_id})
    assert resp.status_code == 422, resp.text
    resp = client.post(f"/api/admin/providers/{prefix}-none/config-revisions",
                       headers=headers,
                       json={"base_url": "https://x.test", "model": "m",
                             "timeout_ms": 30000, "max_retries": 1})
    assert resp.status_code == 404, resp.text

    rows = _my_logs(env, target_type="provider")
    by_action: dict[str, list[dict]] = {}
    for row in rows:
        by_action.setdefault(row["action"], []).append(row)

    created = by_action["provider.create"]
    assert created and created[0]["ok"] is True
    assert created[0]["target_label"] == f"{prefix}-p"
    assert created[0]["detail"] == {"kind": "deepseek"}

    config_rows = by_action["provider.config_revision"]
    ok_cfg = [r for r in config_rows if r["ok"]]
    fail_cfg = [r for r in config_rows if not r["ok"]]
    assert ok_cfg and ok_cfg[0]["detail"]["revision_no"] == 1
    assert ok_cfg[0]["detail"]["model"] == "audit-model"
    assert fail_cfg and fail_cfg[0]["error_code"] == "not_found"
    assert "error" in fail_cfg[0]["detail"]  # 失败原因可追踪

    price_rows = by_action["provider.price_revision"]
    assert price_rows and price_rows[0]["ok"] is True
    assert price_rows[0]["detail"]["currency"] == "USD"

    switches = by_action["provider.switch"]
    ok_sw = [r for r in switches if r["ok"]]
    fail_sw = [r for r in switches if not r["ok"]]
    assert ok_sw and fail_sw
    assert ok_sw[0]["target_label"] == f"{prefix}-p"
    assert ok_sw[0]["detail"]["provider_revision_no"] == 1
    assert fail_sw[0]["error_code"] == "validation_failed"
    assert "error" in fail_sw[0]["detail"]


def test_user_actions_audited(env):
    client, headers, prefix = env["client"], env["admin_headers"], env["prefix"]
    username = f"{prefix}-alice"

    resp = client.post("/api/admin/users", headers=headers,
                       json={"username": username, "role": "user",
                             "customer_ids": [1001]})
    assert resp.status_code == 201, resp.text
    created_password = resp.json()["initial_password"]
    user_id = resp.json()["user"]["user_id"]

    # 重名冲突 409；不能停用自己 409（两次失败路径）
    resp = client.post("/api/admin/users", headers=headers,
                       json={"username": username, "role": "user",
                             "customer_ids": []})
    assert resp.status_code == 409, resp.text
    resp = client.put(f"/api/admin/users/{env['admin'].id}/status",
                      headers=headers, json={"status": "disabled"})
    assert resp.status_code == 409, resp.text

    resp = client.put(f"/api/admin/users/{user_id}/scopes", headers=headers,
                      json={"customer_ids": [1001, 1003]})
    assert resp.status_code == 200, resp.text
    resp = client.put(f"/api/admin/users/{user_id}/status", headers=headers,
                      json={"status": "disabled"})
    assert resp.status_code == 200, resp.text
    assert resp.json()["revoked_sessions"] == 0
    resp = client.post(f"/api/admin/users/{user_id}/reset-password",
                       headers=headers, json={})
    assert resp.status_code == 200, resp.text
    reset_password = resp.json()["initial_password"]

    rows = _my_logs(env, target_type="user")
    by_action: dict[str, list[dict]] = {}
    for row in rows:
        by_action.setdefault(row["action"], []).append(row)

    creates = by_action["user.create"]
    ok_creates = [r for r in creates if r["ok"]]
    fail_creates = [r for r in creates if not r["ok"]]
    assert ok_creates and ok_creates[0]["target_label"] == username
    assert ok_creates[0]["detail"]["password_generated"] is True
    assert ok_creates[0]["detail"]["customer_ids"] == [1001]
    assert fail_creates and fail_creates[0]["error_code"] == "conflict"

    scopes = by_action["user.scopes"]
    assert scopes and scopes[0]["detail"]["customer_ids"] == [1001, 1003]

    statuses = by_action["user.status"]
    ok_st = [r for r in statuses if r["ok"]]
    fail_st = [r for r in statuses if not r["ok"]]
    assert ok_st and ok_st[0]["detail"]["status"] == "disabled"
    assert ok_st[0]["detail"]["revoked_sessions"] == 0
    assert fail_st and fail_st[0]["error_code"] == "conflict"  # 自停被拒

    resets = by_action["user.reset_password"]
    assert resets and resets[0]["ok"] is True
    assert resets[0]["detail"]["password_generated"] is True

    # 审计行绝不包含任何生成口令（只记布尔值）
    dumped = json.dumps(rows, ensure_ascii=False)
    assert created_password not in dumped
    assert reset_password not in dumped


def test_repository_actions_audited(env):
    client, headers = env["client"], env["admin_headers"]
    skill, version = env["skill"], env["version"]

    resp = client.post(
        f"/api/admin/repository/versions/{version.id}/status", headers=headers,
        json={"to_status": "published"})
    assert resp.status_code == 200, resp.text
    # 已发布不回退：published→pending 409
    resp = client.post(
        f"/api/admin/repository/versions/{version.id}/status", headers=headers,
        json={"to_status": "pending"})
    assert resp.status_code == 409, resp.text

    resp = client.post(
        f"/api/admin/repository/skills/{skill.id}/recommended", headers=headers,
        json={"version_id": version.id})
    assert resp.status_code == 200, resp.text
    resp = client.delete(
        f"/api/admin/repository/skills/{skill.id}/recommended",
        headers=headers)
    assert resp.status_code == 200, resp.text

    rows = _my_logs(env)
    by_action: dict[str, list[dict]] = {}
    for row in rows:
        by_action.setdefault(row["action"], []).append(row)

    flows = by_action["repository.version_status"]
    ok_fl = [r for r in flows if r["ok"]]
    fail_fl = [r for r in flows if not r["ok"]]
    assert ok_fl and ok_fl[0]["target_label"] == f"{skill.name} #1"
    assert ok_fl[0]["detail"]["to_status"] == "published"
    assert fail_fl and fail_fl[0]["error_code"] == "conflict"
    assert fail_fl[0]["detail"]["to_status"] == "pending"
    assert "error" in fail_fl[0]["detail"]

    set_rows = by_action["repository.recommended_set"]
    assert set_rows and set_rows[0]["ok"] is True
    assert set_rows[0]["target_label"] == f"{skill.name} #1（1.0.0-audit）"
    assert set_rows[0]["detail"]["version_id"] == version.id

    clear_rows = by_action["repository.recommended_clear"]
    assert clear_rows and clear_rows[0]["target_label"] == skill.name


def test_query_filters_and_guard(env):
    client, headers = env["client"], env["admin_headers"]

    # 造一成功一失败两条 provider.create 行（重名 → 422 校验失败）
    resp = client.post("/api/admin/providers", headers=headers,
                       json={"name": f"{env['prefix']}-q", "kind": "deepseek"})
    assert resp.status_code == 201, resp.text
    resp = client.post("/api/admin/providers", headers=headers,
                       json={"name": f"{env['prefix']}-q", "kind": "deepseek"})
    assert resp.status_code == 422, resp.text

    failed = _my_logs(env, ok=False)
    assert failed and all(row["ok"] is False for row in failed)

    by_action = _my_logs(env, action="provider.create")
    assert by_action and all(row["action"] == "provider.create" for row in by_action)

    # 用户端会话访问审计查询 401；未登录同样 401
    assert client.get("/api/admin/audit-logs",
                      headers=env["user_headers"]).status_code == 401
    assert client.get("/api/admin/audit-logs").status_code == 401
