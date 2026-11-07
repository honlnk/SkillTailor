"""P03-03 回归：会话 Cookie、两端会话守卫与 CSRF 来源检查（真实 HTTP + 真实 MySQL）。

覆盖 Cookie 属性与两端隔离的核心不变量；正式环境行为（Secure 属性、无凭据
管理台 401、X-Debug-User 拒绝）在 tests/p03_03_verify_split.py 以子进程验收。
"""

from __future__ import annotations

import uuid

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import delete, select

from app.infrastructure.config import get_settings
from app.infrastructure.db import get_session_factory
from app.main import create_app
from app.modules.identity import models, service
from tests.fixtures import settle_password

ALLOWED = "http://localhost:5173"


def _cleanup(session, prefix: str) -> None:
    ids = list(
        session.execute(select(models.User.id).where(models.User.username.like(f"{prefix}%"))).scalars()
    )
    if ids:
        session.execute(delete(models.AuthSession).where(models.AuthSession.user_id.in_(ids)))
        session.execute(
            delete(models.UserCustomerScope).where(models.UserCustomerScope.user_id.in_(ids))
        )
        session.execute(delete(models.User).where(models.User.id.in_(ids)))
    session.commit()


@pytest.fixture()
def env():
    session = get_session_factory()()
    prefix = f"t-sec-{uuid.uuid4().hex[:8]}"
    client = TestClient(create_app(process="api"))
    yield session, prefix, client
    _cleanup(session, prefix)
    session.close()


def _mk_admin(session, prefix):
    user, _ = service.create_user(
        session, actor_role=models.ROLE_ADMIN, username=f"{prefix}-admin",
        password="admin-pass-123456", role=models.ROLE_ADMIN,
    )
    settle_password(session, [user.id])  # 建模已改密
    return user


def _mk_user(session, prefix):
    user, _ = service.create_user(
        session, actor_role=models.ROLE_ADMIN, username=f"{prefix}-user",
        password="user-pass-123456",
    )
    settle_password(session, [user.id])  # 建模已改密
    return user


def _cookies(response) -> list[str]:
    return [c.lower() for c in response.headers.get_list("set-cookie")]


def test_login_sets_purpose_scoped_cookie_attributes(env):
    session, prefix, client = env
    user = _mk_user(session, prefix)
    r = client.post("/api/auth/login", json={
        "username": user.username, "password": "user-pass-123456", "purpose": "user",
    })
    assert r.status_code == 200
    settings = get_settings()
    raw = _cookies(r)
    assert len(raw) == 1, raw
    cookie = raw[0]
    assert cookie.startswith(f"{settings.user_cookie_name.lower()}=")
    assert "httponly" in cookie
    assert "samesite=lax" in cookie
    assert "path=/" in cookie
    assert "secure" not in cookie  # 开发环境默认非 Secure；正式环境子进程验收
    assert settings.admin_cookie_name.lower() not in cookie


def test_admin_login_uses_distinct_cookie(env):
    session, prefix, client = env
    admin = _mk_admin(session, prefix)
    r = client.post("/api/auth/login", json={
        "username": admin.username, "password": "admin-pass-123456", "purpose": "admin",
    })
    assert r.status_code == 200
    settings = get_settings()
    raw = _cookies(r)
    assert len(raw) == 1, raw
    assert raw[0].startswith(f"{settings.admin_cookie_name.lower()}=")


def test_normal_user_cannot_open_admin_session(env):
    session, prefix, client = env
    user = _mk_user(session, prefix)
    client.cookies.clear()
    r = client.post("/api/auth/login", json={
        "username": user.username, "password": "user-pass-123456", "purpose": "admin",
    })
    assert r.status_code == 403
    assert r.json()["error"]["detail"] == "admin_role_required"
    assert _cookies(r) == []  # 失败登录不下发 Cookie


def test_user_me_with_user_cookie(env):
    session, prefix, client = env
    user = _mk_user(session, prefix)
    client.post("/api/auth/login", json={
        "username": user.username, "password": "user-pass-123456", "purpose": "user",
    })
    r = client.get("/api/user/me")
    assert r.status_code == 200
    body = r.json()
    assert body["username"] == user.username
    assert body["role"] == models.ROLE_USER
    assert "password_hash" not in body


def test_user_me_rejects_admin_cookie_and_no_credentials(env):
    session, prefix, client = env
    admin = _mk_admin(session, prefix)
    client.post("/api/auth/login", json={
        "username": admin.username, "password": "admin-pass-123456", "purpose": "admin",
    })
    assert client.get("/api/user/me").status_code == 401  # 管理台 Cookie 不是用户端凭据
    anon = TestClient(create_app(process="api"))
    assert anon.get("/api/user/me").status_code == 401


def test_user_session_rejected_on_admin_router(env):
    session, prefix, client = env
    user = _mk_user(session, prefix)
    client.post("/api/auth/login", json={
        "username": user.username, "password": "user-pass-123456", "purpose": "user",
    })
    r = client.get("/api/admin/ping")
    assert r.status_code == 401
    assert r.json()["error"]["detail"] == "session_purpose_mismatch"


def test_admin_session_accepted_on_admin_router(env):
    session, prefix, client = env
    _mk_admin(session, prefix)
    client.post("/api/auth/login", json={
        "username": f"{prefix}-admin", "password": "admin-pass-123456", "purpose": "admin",
    })
    assert client.get("/api/admin/ping").status_code == 200


def test_admin_router_rejects_missing_credentials(env):
    # P03-04 起 X-Debug-User 调试回退移除：无凭据一律 401（含开发环境）
    _, _, client = env
    r = client.get("/api/admin/ping")
    assert r.status_code == 401
    assert r.json()["error"]["detail"] == "session_invalid"


def test_bearer_purpose_isolation(env):
    session, prefix, client = env
    user = _mk_user(session, prefix)
    client.cookies.clear()
    token = client.post("/api/auth/login", json={
        "username": user.username, "password": "user-pass-123456", "purpose": "user",
    }).json()["token"]
    headers = {"Authorization": f"Bearer {token}"}
    assert client.get("/api/user/me", headers=headers).status_code == 200
    r = client.get("/api/admin/ping", headers=headers)
    assert r.status_code == 401
    assert r.json()["error"]["detail"] == "session_purpose_mismatch"


def test_mutation_with_cookie_requires_allowed_origin(env):
    session, prefix, client = env
    user = _mk_user(session, prefix)
    client.post("/api/auth/login", json={
        "username": user.username, "password": "user-pass-123456", "purpose": "user",
    })
    evil = client.post("/api/auth/logout", headers={"Origin": "http://evil.example"})
    assert evil.status_code == 403
    assert evil.json()["error"]["detail"] == "csrf_origin_rejected"

    # 白名单来源放行（登出成功后撤销真实生效）
    ok = client.post("/api/auth/logout", headers={"Origin": ALLOWED})
    assert ok.status_code == 200
    assert ok.json()["revoked"] is True


def test_mutation_without_cookie_ignores_origin(env):
    # 纯 API 客户端（Bearer）无 Cookie 可伪造，不校验来源
    _, _, client = env
    r = client.post("/api/auth/logout")
    assert r.status_code == 200
    assert r.json()["revoked"] is False


def test_logout_clears_both_cookies(env):
    session, prefix, client = env
    user = _mk_user(session, prefix)
    client.post("/api/auth/login", json={
        "username": user.username, "password": "user-pass-123456", "purpose": "user",
    })
    r = client.post("/api/auth/logout", headers={"Origin": ALLOWED})
    assert r.status_code == 200
    settings = get_settings()
    cleared = " ".join(_cookies(r))
    assert settings.user_cookie_name.lower() in cleared
    assert settings.admin_cookie_name.lower() in cleared
    assert client.get("/api/user/me").status_code == 401  # 会话已撤销
