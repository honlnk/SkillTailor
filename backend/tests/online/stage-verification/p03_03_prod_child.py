"""P03-03 验收子进程：APP_ENV=production + COOKIE_SECURE=true 下的安全行为。

由 tests/p03_03_verify_split.py 以子进程方式拉起（同一真实 MySQL）：
  1) 无凭据访问管理台 → 401（开发回退在非开发环境关闭）；
  2) X-Debug-User 调试头不可再进入管理台端点；
  3) 登录 Cookie 带 Secure 属性（正式环境）；
  4) 用户端会话访问管理台 → 401；
  5) 管理员会话访问管理台 → 200；
  6) 携带 Cookie 的变更操作来源白名单依旧生效（evil origin → 403）。

退出码 0 = 全部通过。
"""

from __future__ import annotations

import sys
from pathlib import Path

BACKEND = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(BACKEND))

from fastapi.testclient import TestClient  # noqa: E402

from app.infrastructure.config import get_settings  # noqa: E402
from app.main import create_app  # noqa: E402

RESULTS: list[tuple[str, bool, str]] = []


def check(name: str, ok: bool, note: str = "") -> None:
    RESULTS.append((name, bool(ok), note))
    print(f"  [{'PASS' if ok else 'FAIL'}] {name}" + (f" —— {note}" if note else ""))


def main() -> int:
    prefix, user_pw, admin_pw = sys.argv[1], sys.argv[2], sys.argv[3]
    settings = get_settings()
    check("子进程确为 production/COOKIE_SECURE", settings.env == "production" and settings.cookie_secure is True,
          f"env={settings.env} secure={settings.cookie_secure}")

    # Secure Cookie 只经 HTTPS 传输：子进程客户端必须用 https 基址（否则
    # httpx 依规范拒绝在明文连接上回放 Secure Cookie，会话会“消失”）
    client = TestClient(create_app(process="api"), base_url="https://testserver")

    r = client.get("/api/admin/ping")
    check("无凭据访问管理台 401（开发回退关闭）",
          r.status_code == 401 and r.json()["error"]["detail"] == "session_invalid",
          f"status={r.status_code}")

    r = client.post("/api/admin/tools/query-database",
                    json={"resource": "customers", "limit": 1}, headers={"X-Debug-User": "A"})
    check("X-Debug-User 不能进入管理台端点", r.status_code == 401, f"status={r.status_code}")

    r = client.post("/api/auth/login", json={
        "username": f"{prefix}-user", "password": user_pw, "purpose": "user",
    })
    cookie = r.headers.get_list("set-cookie")
    raw = " ".join(cookie).lower()
    check("登录成功且 Cookie 带 Secure", r.status_code == 200 and "secure" in raw and "httponly" in raw,
          f"status={r.status_code} cookie={raw[:80]}…")

    r = client.get("/api/user/me")
    check("用户端 Cookie 会话可用", r.status_code == 200 and r.json().get("username") == f"{prefix}-user",
          f"status={r.status_code}")

    r = client.get("/api/admin/ping")
    check("用户端会话访问管理台 401", r.status_code == 401, f"status={r.status_code}")

    evil = client.post("/api/auth/logout", headers={"Origin": "http://evil.example"})
    check("evil 来源变更操作 403", evil.status_code == 403
          and evil.json()["error"]["detail"] == "csrf_origin_rejected", f"status={evil.status_code}")

    client.cookies.clear()
    r = client.post("/api/auth/login", json={
        "username": f"{prefix}-admin", "password": admin_pw, "purpose": "admin",
    })
    check("管理员可登录管理台用途", r.status_code == 200, f"status={r.status_code}")
    r = client.get("/api/admin/ping")
    check("管理员会话访问管理台 200", r.status_code == 200, f"status={r.status_code}")

    passed = sum(1 for _, ok, _ in RESULTS if ok)
    print(f"CHILD RESULT: {'PASS' if passed == len(RESULTS) else 'FAIL'} ({passed}/{len(RESULTS)})")
    return 0 if passed == len(RESULTS) else 1


if __name__ == "__main__":
    sys.exit(main())
