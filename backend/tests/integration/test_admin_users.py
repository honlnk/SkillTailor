"""P03-04 回归：管理端用户维护 API（真实 MySQL + 真实 HTTP）。"""

from __future__ import annotations

import uuid

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import delete, select

from app.infrastructure.db import get_session_factory
from app.main import create_app
from app.modules.identity import models, service, sessions
from tests.fixtures import settle_password


def _cleanup(session, prefix: str) -> None:
    ids = list(
        session.execute(select(models.User.id).where(models.User.username.like(f"{prefix}%"))).scalars()
    )
    if ids:
        # P09-07：本夹具触发的账号操作审计行一并清理（无外键，仅为不留脏数据）
        from app.modules.audit import models as audit_models
        session.execute(delete(audit_models.AdminAuditLog).where(
            audit_models.AdminAuditLog.actor_user_id.in_(ids)))
        session.execute(delete(models.AuthSession).where(models.AuthSession.user_id.in_(ids)))
        session.execute(
            delete(models.UserCustomerScope).where(models.UserCustomerScope.user_id.in_(ids))
        )
        session.execute(delete(models.User).where(models.User.id.in_(ids)))
    session.commit()


@pytest.fixture()
def env():
    session = get_session_factory()()
    prefix = f"t-admu-{uuid.uuid4().hex[:8]}"
    admin, _ = service.create_user(
        session, actor_role=models.ROLE_ADMIN, username=f"{prefix}-root",
        password="root-pass-123456", role=models.ROLE_ADMIN,
    )
    settle_password(session, [admin.id])  # 建模已改密的管理员登录态
    token = sessions.login(
        session, username=admin.username, password="root-pass-123456",
        purpose=models.SESSION_PURPOSE_ADMIN,
    ).token
    client = TestClient(create_app(process="api"))
    headers = {"Authorization": f"Bearer {token}"}
    yield session, prefix, client, headers
    _cleanup(session, prefix)
    session.close()


def test_create_list_get_user(env):
    session, prefix, client, headers = env
    r = client.post("/api/admin/users", headers=headers, json={
        "username": f"{prefix}-alice", "role": "user", "customer_ids": [1, 27, 3],
    })
    assert r.status_code == 201, r.text
    body = r.json()
    assert body["user"]["username"] == f"{prefix}-alice"
    assert body["user"]["customer_ids"] == [1, 3, 27]  # 排序去重
    assert body["user"]["must_reset_password"] is True
    assert body["initial_password"] and len(body["initial_password"]) >= 20
    assert "password_hash" not in body["user"]

    r = client.get("/api/admin/users", headers=headers)
    assert r.status_code == 200
    assert any(u["username"] == f"{prefix}-alice" for u in r.json())

    uid = body["user"]["user_id"]
    r = client.get(f"/api/admin/users/{uid}", headers=headers)
    assert r.status_code == 200 and r.json()["customer_ids"] == [1, 3, 27]

    # 生成口令可真实登录（必须首登重置）；登录会种 Cookie，后续 Bearer 断言前清掉
    login = client.post("/api/auth/login", json={
        "username": f"{prefix}-alice", "password": body["initial_password"], "purpose": "user",
    })
    client.cookies.clear()
    assert login.status_code == 200 and login.json()["must_reset_password"] is True


def test_replace_scopes_and_cache_reflected(env):
    session, prefix, client, headers = env
    created = client.post("/api/admin/users", headers=headers, json={
        "username": f"{prefix}-bob", "role": "user", "customer_ids": [1, 3, 4, 27],
    }).json()
    uid = created["user"]["user_id"]

    q = client.post("/api/admin/tools/query-database", headers=headers, json={
        "datasource": "demo-business", "resource": "orders",
        "filters": [{"field": "id", "op": "eq", "value": 30}], "fields": ["id"],
        "actor_user_id": uid,
    })
    assert q.status_code == 200 and q.json()["status"] == "ok"  # 30 在 A 型范围内

    r = client.put(f"/api/admin/users/{uid}/scopes", headers=headers,
                   json={"customer_ids": [6, 7, 8]})
    assert r.status_code == 200 and r.json()["customer_ids"] == [6, 7, 8]

    # 范围替换立即生效（订单白名单缓存已失效）
    q = client.post("/api/admin/tools/query-database", headers=headers, json={
        "datasource": "demo-business", "resource": "orders",
        "filters": [{"field": "id", "op": "eq", "value": 30}], "fields": ["id"],
        "actor_user_id": uid,
    })
    assert q.status_code == 200 and q.json()["status"] == "empty"


def test_reset_password_revokes_sessions(env):
    session, prefix, client, headers = env
    created = client.post("/api/admin/users", headers=headers, json={
        "username": f"{prefix}-carol", "role": "user",
    }).json()
    uid = created["user"]["user_id"]
    initial = created["initial_password"]

    login = client.post("/api/auth/login", json={
        "username": f"{prefix}-carol", "password": initial, "purpose": "user",
    }).json()
    client.cookies.clear()  # 纯 Bearer 形态：避免用户端 Cookie 触发 CSRF 来源检查
    carol_headers = {"Authorization": f"Bearer {login['token']}"}
    # P26/F1：首登会话待改密，业务接口被拒；先完成改密建模「使用中」账号
    changed = client.post("/api/auth/password", headers=carol_headers, json={
        "old_password": initial, "new_password": "carol-own-pw-12345678",
    })
    assert changed.status_code == 200, changed.text
    me = client.get("/api/user/me", headers=carol_headers)
    assert me.status_code == 200

    reset = client.post(f"/api/admin/users/{uid}/reset-password", headers=headers, json={})
    assert reset.status_code == 200
    new_pw = reset.json()["initial_password"]
    assert new_pw and new_pw != initial

    old = client.get("/api/user/me", headers=carol_headers)
    assert old.status_code == 401 and old.json()["error"]["detail"] == "session_revoked"
    relogin = client.post("/api/auth/login", json={
        "username": f"{prefix}-carol", "password": new_pw, "purpose": "user",
    })
    assert relogin.status_code == 200 and relogin.json()["must_reset_password"] is True


def test_admin_users_requires_admin_session(env):
    session, prefix, client, headers = env
    created = client.post("/api/admin/users", headers=headers, json={
        "username": f"{prefix}-dave", "role": "user", "customer_ids": [1],
    }).json()
    dave_login = client.post("/api/auth/login", json={
        "username": f"{prefix}-dave", "password": created["initial_password"], "purpose": "user",
    }).json()
    client.cookies.clear()  # 纯 Bearer 形态
    user_headers = {"Authorization": f"Bearer {dave_login['token']}"}

    r = client.get("/api/admin/users", headers=user_headers)
    assert r.status_code == 401  # 用户端令牌过不了管理台用途校验
    assert r.json()["error"]["detail"] == "session_purpose_mismatch"
    assert client.get("/api/admin/users").status_code == 401  # 无凭据

    r = client.get(f"/api/admin/users/{created['user']['user_id']}", headers=headers)
    assert r.status_code == 200
    assert client.get("/api/admin/users/{0}".format(uuid.uuid4().hex), headers=headers).status_code == 404
    dup = client.post("/api/admin/users", headers=headers, json={
        "username": f"{prefix}-dave", "role": "user",
    })
    assert dup.status_code == 409
