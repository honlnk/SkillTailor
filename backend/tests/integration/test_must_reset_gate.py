"""P26/F1 回归：待改密会话的业务接口统一拒绝（失败先行）。

问题：首登改密仅由前端路由限制；持有效待改密会话直接调用业务接口仍被
接受。修复口径：待改密会话仅允许必要身份信息（/auth/me）、改密
（/auth/password）与退出（/auth/logout）；普通用户与管理员的其他读写
接口统一 403（password_reset_required）；改密后按既有会话规则恢复。
"""

from __future__ import annotations

import uuid

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import delete

from app.infrastructure.config import get_settings
from app.infrastructure.db import get_session_factory
from app.main import create_app
from app.modules.identity import models as identity_models
from app.modules.identity import service as identity_service, sessions

PASSWORD = "t-P26f1-pw-abcdef-123456"
NEW_PASSWORD = "t-P26f1-new-abcdef-654321"


@pytest.fixture()
def env():
    session = get_session_factory()()
    prefix = f"t-p26f1-{uuid.uuid4().hex[:8]}"
    # create_user 生成的一律 must_reset_password=True（首登/代设都必须重置）
    user, _ = identity_service.create_user(
        session, actor_role="admin", username=f"{prefix}-u",
        password=PASSWORD, display_name="P26/F1 用户")
    admin, _ = identity_service.create_user(
        session, actor_role="admin", username=f"{prefix}-a",
        password=PASSWORD, display_name="P26/F1 管理员", role="admin")
    session.commit()

    user_token = sessions.login(
        session, username=f"{prefix}-u", password=PASSWORD,
        purpose=identity_models.SESSION_PURPOSE_USER).token
    admin_token = sessions.login(
        session, username=f"{prefix}-a", password=PASSWORD,
        purpose=identity_models.SESSION_PURPOSE_ADMIN).token
    client = TestClient(create_app(process="api"))
    yield {
        "session": session, "user": user, "admin": admin,
        "user_headers": {"Authorization": f"Bearer {user_token}"},
        "admin_headers": {"Authorization": f"Bearer {admin_token}"},
        "client": client,
    }
    session.rollback()  # 结束 REPEATABLE READ 快照，删除才能看到全部行
    for account in (user, admin):
        session.execute(delete(identity_models.AuthSession).where(
            identity_models.AuthSession.user_id == account.id))
        session.execute(delete(identity_models.UserCustomerScope).where(
            identity_models.UserCustomerScope.user_id == account.id))
        session.execute(delete(identity_models.User).where(
            identity_models.User.id == account.id))
    session.commit()
    session.close()


def _assert_reset_required(resp, method: str, url: str) -> None:
    assert resp.status_code == 403, (method, url, resp.status_code, resp.text)
    body = resp.json()["error"]
    assert body["code"] == "permission_denied", (method, url, body)
    assert body.get("detail") == "password_reset_required", (method, url, body)


# ---------------------------------------------------------------- 用户端矩阵


def test_must_reset_session_rejected_on_business_routes(env):
    client, headers = env["client"], env["user_headers"]
    # 必要身份信息通道开放（/auth/me 走 sessions.authenticate，不经会话守卫）
    assert client.get("/api/auth/me", headers=headers).status_code == 200

    rejected = [
        ("get", "/api/user/conversations", None),
        ("get", "/api/user/skills", None),
        ("get", "/api/user/runs", None),
        ("get", "/api/user/repository/skills", None),
        ("post", "/api/user/conversations", {"title": "x"}),
        ("post", "/api/user/skills/nonexistent/runs", {}),
        ("post", "/api/user/repository/versions/nonexistent/install", {}),
    ]
    for method, url, body in rejected:
        kwargs = {"headers": headers}
        if body is not None:
            kwargs["json"] = body
        resp = getattr(client, method)(url, **kwargs)
        _assert_reset_required(resp, method, url)


def test_must_reset_cookie_session_rejected_on_read_route(env):
    """Cookie 会话与 Bearer 同样受门禁约束（守卫按用途 Cookie 优先解析）。"""
    client = env["client"]
    # 用真实令牌构造 Cookie 会话（守卫按用途 Cookie 优先解析）
    session = env["session"]
    fresh = sessions.login(
        session, username=env["user"].username, password=PASSWORD,
        purpose=identity_models.SESSION_PURPOSE_USER)
    session.commit()
    client.cookies.set(get_settings().user_cookie_name, fresh.token)
    resp = client.get("/api/user/conversations")
    _assert_reset_required(resp, "get", "/api/user/conversations")


def test_must_reset_session_change_password_logout_still_work(env):
    client, headers = env["client"], env["user_headers"]
    # 改密通道开放：改密成功后业务接口恢复
    resp = client.post("/api/auth/password", headers=headers,
                       json={"old_password": PASSWORD,
                             "new_password": NEW_PASSWORD})
    assert resp.status_code == 200, resp.text
    resp = client.get("/api/user/conversations", headers=headers)
    assert resp.status_code == 200, resp.text  # 恢复正常


def test_must_reset_logout_allowed(env):
    client, headers = env["client"], env["user_headers"]
    resp = client.post("/api/auth/logout", headers=headers)
    assert resp.status_code == 200, resp.text
    assert resp.json()["revoked"] is True


# ---------------------------------------------------------------- 管理端矩阵


def test_must_reset_admin_rejected_then_recovers(env):
    client, headers = env["client"], env["admin_headers"]
    resp = client.get("/api/admin/users", headers=headers)
    _assert_reset_required(resp, "get", "/api/admin/users")
    # 管理员的写操作同样拒绝（守卫在路由级 require_admin_access 内）
    resp = client.post("/api/admin/users", headers=headers, json={
        "username": "should-not-be-created-p26", "password": PASSWORD})
    _assert_reset_required(resp, "post", "/api/admin/users")
    # /auth/me 仍可用（自识别身份）
    assert client.get("/api/auth/me", headers=headers).status_code == 200
    # 管理员改密后管理台恢复
    resp = client.post("/api/auth/password", headers=headers,
                       json={"old_password": PASSWORD,
                             "new_password": NEW_PASSWORD})
    assert resp.status_code == 200, resp.text
    resp = client.get("/api/admin/users", headers=headers)
    assert resp.status_code == 200, resp.text
