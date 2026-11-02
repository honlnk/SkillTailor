"""P03-03 在线验收：用户端/管理台接口与会话用途分离、安全 Cookie、CSRF 来源检查。

覆盖（开发环境进程内 TestClient + 真实 MySQL）：
  1) 登录下发用途专属 Cookie：HttpOnly/SameSite=lax/Path=/、Max-Age=会话 TTL、
     开发环境无 Secure；两端 Cookie 名称互不混用；
  2) 普通账号不得取得管理台会话（403 admin_role_required，失败不下发 Cookie）；
  3) /api/user/me 仅认用户端会话；管理台 Cookie/匿名均 401；
  4) /api/admin/*：用户端会话 401；管理员会话 200；无凭据 401（P03-04 起调试回退
     移除，开发环境同样强制管理台会话）；Bearer 令牌同样受用途隔离；
  5) CSRF：携带会话 Cookie 的变更操作，白名单外 Origin 403、白名单内放行；
     无 Cookie 的 API 客户端不受影响；
  6) 登出清理两端 Cookie 并撤销会话（库中 revoked_reason=logout）；
  7) 子进程 APP_ENV=production + COOKIE_SECURE=true：开发回退关闭、调试头
     拒绝、Cookie 带 Secure、来源白名单仍生效（见 p03_03_prod_child.py）。

运行：backend 下 `.venv\\Scripts\\python.exe tests\\p03_03_verify_split.py`
"""

from __future__ import annotations

import os
import subprocess
import sys
import uuid
from pathlib import Path

BACKEND = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(BACKEND))

from fastapi.testclient import TestClient  # noqa: E402
from sqlalchemy import delete, select  # noqa: E402

from app.infrastructure.config import get_settings  # noqa: E402
from app.infrastructure.db import get_session_factory  # noqa: E402
from app.main import create_app  # noqa: E402
from app.modules.identity import models, service, sessions  # noqa: E402

PREFIX = f"p303-vfy-{uuid.uuid4().hex[:8]}"
USER_PW = "user-pass-123456"
ADMIN_PW = "admin-pass-123456"
ALLOWED = "http://localhost:5173"
RESULTS: list[tuple[str, bool, str]] = []


def check(name: str, ok: bool, note: str = "") -> None:
    RESULTS.append((name, bool(ok), note))
    print(f"  [{'PASS' if ok else 'FAIL'}] {name}" + (f" —— {note}" if note else ""))


def cleanup(session) -> None:
    ids = list(
        session.execute(select(models.User.id).where(models.User.username.like(f"{PREFIX}%"))).scalars()
    )
    if ids:
        session.execute(delete(models.AuthSession).where(models.AuthSession.user_id.in_(ids)))
        session.execute(delete(models.UserCustomerScope).where(models.UserCustomerScope.user_id.in_(ids)))
        session.execute(delete(models.User).where(models.User.id.in_(ids)))
    session.commit()


def _set_cookies(response) -> str:
    return " ".join(c.lower() for c in response.headers.get_list("set-cookie"))


def main() -> int:
    settings = get_settings()
    session = get_session_factory()()
    client = TestClient(create_app(process="api"))
    child_ok = False
    child_output = ""
    try:
        user = service.create_user(
            session, actor_role=models.ROLE_ADMIN, username=f"{PREFIX}-user",
            password=USER_PW, customer_ids=[1],
        )[0]
        admin = service.create_user(
            session, actor_role=models.ROLE_ADMIN, username=f"{PREFIX}-admin",
            password=ADMIN_PW, role=models.ROLE_ADMIN,
        )[0]
        session.commit()

        print("== 1) 用途专属安全 Cookie ==")
        r = client.post("/api/auth/login", json={
            "username": user.username, "password": USER_PW, "purpose": "user"})
        raw = _set_cookies(r)
        ttl_max_age = settings.session_ttl_hours * 3600
        check("登录 200 且仅一枚用户端 Cookie", r.status_code == 200 and raw.count("httponly") == 1,
              f"status={r.status_code}")
        check("HttpOnly + SameSite=lax + Path=/",
              all(k in raw for k in ("httponly", "samesite=lax", "path=/")), raw[:120])
        check(f"Max-Age=会话 TTL（{ttl_max_age}s）", f"max-age={ttl_max_age}" in raw)
        check("开发环境不带 Secure", "secure" not in raw)

        r_admin = client.post("/api/auth/login", json={
            "username": admin.username, "password": ADMIN_PW, "purpose": "admin"},
            headers={"Origin": ALLOWED})  # 客户端已持用户端 Cookie，再登录走浏览器语义带 Origin
        raw_admin = _set_cookies(r_admin)
        check("管理台登录下发另一枚专属 Cookie",
              r_admin.status_code == 200 and settings.admin_cookie_name.lower() in raw_admin
              and settings.user_cookie_name.lower() not in raw_admin, raw_admin[:100])

        print("== 2) 普通账号不得取得管理台会话 ==")
        fresh = TestClient(create_app(process="api"))
        r = fresh.post("/api/auth/login", json={
            "username": user.username, "password": USER_PW, "purpose": "admin"})
        check("403 admin_role_required", r.status_code == 403
              and r.json()["error"]["detail"] == "admin_role_required", f"status={r.status_code}")
        check("失败登录不下发 Cookie", _set_cookies(r) == "")

        print("== 3) 用户端 /api/user/me 仅认用户端会话 ==")
        r = client.get("/api/user/me")
        check("用户端 Cookie 会话 200", r.status_code == 200 and r.json().get("username") == user.username,
              f"status={r.status_code}")
        only_admin = TestClient(create_app(process="api"))
        only_admin.post("/api/auth/login", json={
            "username": admin.username, "password": ADMIN_PW, "purpose": "admin"})
        check("仅管理台 Cookie → 401", only_admin.get("/api/user/me").status_code == 401)
        check("匿名 → 401", TestClient(create_app(process="api")).get("/api/user/me").status_code == 401)

        print("== 4) 管理台接口访问控制 ==")
        user_client = TestClient(create_app(process="api"))
        user_client.post("/api/auth/login", json={
            "username": user.username, "password": USER_PW, "purpose": "user"})
        r = user_client.get("/api/admin/ping")
        check("用户端会话访问管理台 401 purpose_mismatch",
              r.status_code == 401 and r.json()["error"]["detail"] == "session_purpose_mismatch",
              f"status={r.status_code}")
        admin_client = TestClient(create_app(process="api"))
        admin_client.post("/api/auth/login", json={
            "username": admin.username, "password": ADMIN_PW, "purpose": "admin"})
        check("管理员会话访问管理台 200", admin_client.get("/api/admin/ping").status_code == 200)
        check("无凭据访问管理台 401（P03-04 移除调试回退）",
              TestClient(create_app(process="api")).get("/api/admin/ping").status_code == 401)
        bearer_client = TestClient(create_app(process="api"))
        token = bearer_client.post("/api/auth/login", json={
            "username": user.username, "password": USER_PW, "purpose": "user"}).json()["token"]
        bearer_client.cookies.clear()
        r = bearer_client.get("/api/admin/ping", headers={"Authorization": f"Bearer {token}"})
        check("Bearer 用户端令牌访问管理台 401", r.status_code == 401
              and r.json()["error"]["detail"] == "session_purpose_mismatch", f"status={r.status_code}")
        r = bearer_client.get("/api/user/me", headers={"Authorization": f"Bearer {token}"})
        check("Bearer 用户端令牌访问用户端 200（API 客户端兼容）", r.status_code == 200)

        print("== 5) CSRF 来源检查 ==")
        evil = user_client.post("/api/auth/logout", headers={"Origin": "http://evil.example"})
        check("白名单外 Origin 403 csrf_origin_rejected",
              evil.status_code == 403 and evil.json()["error"]["detail"] == "csrf_origin_rejected",
              f"status={evil.status_code}")
        referer_ok = user_client.post("/api/auth/logout", headers={"Referer": f"{ALLOWED}/chat"})
        check("白名单 Referer 放行（撤销真实生效）",
              referer_ok.status_code == 200 and referer_ok.json().get("revoked") is True)
        api_client = TestClient(create_app(process="api"))
        r = api_client.post("/api/auth/logout")
        check("无 Cookie 的 API 客户端不做来源检查", r.status_code == 200 and r.json().get("revoked") is False)

        print("== 6) 登出清理与库内撤销 ==")
        out_client = TestClient(create_app(process="api"))
        login_resp = out_client.post("/api/auth/login", json={
            "username": user.username, "password": USER_PW, "purpose": "user"})
        out_token = login_resp.json()["token"]
        r = out_client.post("/api/auth/logout", headers={"Origin": ALLOWED})
        cleared = _set_cookies(r)
        check("登出同时清理两端 Cookie",
              settings.user_cookie_name.lower() in cleared and settings.admin_cookie_name.lower() in cleared,
              cleared[:120])
        check("登出后用户端接口 401", out_client.get("/api/user/me").status_code == 401)
        session.commit()  # 结束旧快照后读库
        row = session.execute(
            select(models.AuthSession.revoked_at, models.AuthSession.revoked_reason)
            .where(models.AuthSession.token_hash == sessions.hash_token(out_token))
        ).one()
        check("库中 revoked_reason=logout", row[0] is not None and row[1] == "logout")

        print("== 7) 正式环境子进程（APP_ENV=production + COOKIE_SECURE=true）==")
        env = dict(os.environ)
        env.update({"APP_ENV": "production", "COOKIE_SECURE": "true", "PYTHONIOENCODING": "utf-8"})
        proc = subprocess.run(
            [sys.executable, str(Path(__file__).parent / "p03_03_prod_child.py"),
             PREFIX, USER_PW, ADMIN_PW],
            capture_output=True, text=True, encoding="utf-8", env=env, cwd=str(BACKEND),
        )
        child_output = (proc.stdout or "") + (proc.stderr or "")
        child_ok = proc.returncode == 0
        for line in (proc.stdout or "").splitlines():
            print(f"    {line}")
        check("正式环境子进程全部通过", child_ok,
              "" if child_ok else child_output.strip()[-400:])
    finally:
        cleanup(session)
        session.close()

    passed = sum(1 for _, ok, _ in RESULTS if ok)
    print(f"\nRESULT: {'PASS' if passed == len(RESULTS) else 'FAIL'} ({passed}/{len(RESULTS)})")
    return 0 if passed == len(RESULTS) else 1


if __name__ == "__main__":
    sys.exit(main())
