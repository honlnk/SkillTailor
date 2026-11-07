"""P28/F1 回归：用户业务路由统一接入 Cookie 写请求来源检查（失败先行）。

问题：来源白名单校验只覆盖 /auth/* 与管理台路由；用户端业务写接口
（会话、答案、停止、技能、安装、升级、上传）携带会话 Cookie 时不校验
Origin/Referer，跨站表单可直接驱动写操作。修复口径：用户业务路由统一
接入 enforce_mutation_origin——Cookie 写请求必须来自白名单来源；
Bearer（无 Cookie）不受影响；安全读方法（GET）不受影响。
"""

from __future__ import annotations

import uuid

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import delete

from app.infrastructure.config import get_settings
from app.infrastructure.db import get_session_factory
from app.main import create_app
from app.modules.conversations.models import Conversation, ConversationMessage
from app.modules.identity import models as identity_models
from app.modules.identity import service as identity_service, sessions

PASSWORD = "t-P28f1-pw-abcdef-123456"
EVIL = "http://evil.example"


@pytest.fixture()
def env():
    session = get_session_factory()()
    prefix = f"t-p28f1-{uuid.uuid4().hex[:8]}"
    user, _ = identity_service.create_user(
        session, actor_role="admin", username=f"{prefix}-u",
        password=PASSWORD, display_name="P28/F1 用户", customer_ids=[1])
    from tests.fixtures import settle_password
    settle_password(session, [user.id])

    login = sessions.login(
        session, username=user.username, password=PASSWORD,
        purpose=identity_models.SESSION_PURPOSE_USER)
    session.commit()
    client = TestClient(create_app(process="api"))
    allowed = sorted(get_settings().allowed_origins)[0]
    yield {
        "session": session, "user": user, "client": client,
        "token": login.token, "allowed": allowed,
        "bearer": {"Authorization": f"Bearer {login.token}"},
    }
    # 登出撤销会话，避免 teardown 前凭据仍有效
    client.cookies.clear()
    session.rollback()
    session.execute(delete(identity_models.AuthSession).where(
        identity_models.AuthSession.user_id == user.id))
    session.execute(delete(identity_models.UserCustomerScope).where(
        identity_models.UserCustomerScope.user_id == user.id))
    session.execute(delete(identity_models.User).where(
        identity_models.User.id == user.id))
    session.commit()
    session.close()


def _login_cookie(env) -> None:
    """让客户端持有用户端会话 Cookie（登录接口本身在 /auth，已校验来源）。"""
    client = env["client"]
    r = client.post("/api/auth/login", headers={"Origin": env["allowed"]}, json={
        "username": env["user"].username, "password": PASSWORD, "purpose": "user",
    })
    assert r.status_code == 200, r.text


def test_cookie_writes_require_allowed_origin(env):
    """携带会话 Cookie 的全部业务写接口：非白名单来源一律 403。"""
    _login_cookie(env)
    client = env["client"]
    writes = [
        ("post", "/api/user/conversations", {"title": "x"}),
        ("post", "/api/user/conversations/fake-id/messages", {"content": "hi"}),
        ("post", "/api/user/conversations/fake-id/questions/q1/answers",
         {"answer": "yes"}),
        ("post", "/api/user/conversations/fake-id/stop", None),
        ("post", "/api/user/skills/fake-id/runs", {}),
        ("post", "/api/user/repository/versions/fake-id/install", {}),
        ("post", "/api/user/repository/versions/fake-id/upgrade", {}),
        ("post", "/api/user/repository/upload", None),
    ]
    for method, url, body in writes:
        kwargs = {"headers": {"Origin": EVIL}}
        if body is not None:
            kwargs["json"] = body
        resp = getattr(client, method)(url, **kwargs)
        assert resp.status_code == 403, (url, resp.status_code, resp.text[:200])
        assert resp.json()["error"]["detail"] == "csrf_origin_rejected", (url, resp.text)


def test_cookie_write_with_allowed_origin_passes_csrf(env):
    _login_cookie(env)
    client = env["client"]
    resp = client.post("/api/user/conversations",
                       headers={"Origin": env["allowed"]}, json={"title": "来源合法"})
    assert resp.status_code == 200, resp.text  # 通过来源检查，进入业务处理


def test_get_reads_unaffected_by_origin(env):
    _login_cookie(env)
    client = env["client"]
    assert client.get("/api/user/conversations",
                      headers={"Origin": EVIL}).status_code == 200


def test_bearer_writes_unaffected_by_origin(env):
    """纯 API 客户端（Bearer，无 Cookie）没有可伪造凭据，不做来源检查。"""
    client, headers = env["client"], env["bearer"]
    resp = client.post("/api/user/conversations", headers={
        **headers, "Origin": EVIL}, json={"title": "Bearer 建会话"})
    assert resp.status_code == 200, resp.text
    resp = client.post("/api/user/conversations/fake-id/stop", headers={
        **headers, "Origin": EVIL})
    assert resp.status_code in (200, 404), resp.text  # 不再是 CSRF 拒绝
