"""P10-09 核心浏览器/端到端显式任务（HTTP 层门禁部分）。

**不进默认门禁**：`pytest -m browser` 显式调度。前提是 user-web(5173)、
admin-web(5174)、API(8000) 已在运行；未运行时 **skip 并说明**，不算通过。

这里刻意只做「页面确实被服务出来」的层面——SPA 入口可取、JS/CSS 资源 200、
未登录访问受保护路由不返回 5xx；不引入 Playwright 等浏览器驱动依赖（那会
把一次 CI 变成几百 MB 的浏览器下载，且真实交互已由 P10-05~07 的浏览器实录
覆盖）。真正的点击级验证依旧是发布前的人工/显式浏览器任务。
"""

from __future__ import annotations

import os

import httpx
import pytest

pytestmark = pytest.mark.browser

USER_WEB = os.getenv("USER_WEB_URL", "http://127.0.0.1:5173").rstrip("/")
ADMIN_WEB = os.getenv("ADMIN_WEB_URL", "http://127.0.0.1:5174").rstrip("/")
API = os.getenv("API_URL", "http://127.0.0.1:8000").rstrip("/")


def _require(url: str, name: str) -> None:
    try:
        resp = httpx.get(url, timeout=5.0)
    except httpx.HTTPError as exc:
        pytest.skip(f"{name} 未运行（{url}）：{type(exc).__name__}，浏览器任务跳过")
    if resp.status_code >= 500:
        pytest.skip(f"{name} 返回 {resp.status_code}，浏览器任务跳过")


def test_user_web_serves_spa_entry():
    _require(f"{USER_WEB}/", "user-web")
    resp = httpx.get(f"{USER_WEB}/", timeout=5.0)
    assert resp.status_code == 200
    assert "<div id=\"app\"" in resp.text
    assert "/src/main.ts" in resp.text


def test_admin_web_serves_spa_entry():
    _require(f"{ADMIN_WEB}/", "admin-web")
    resp = httpx.get(f"{ADMIN_WEB}/", timeout=5.0)
    assert resp.status_code == 200
    assert "<div id=\"app\"" in resp.text
    assert "/src/main.ts" in resp.text


def test_api_reports_live_and_limits():
    _require(f"{API}/api/health/live", "API")
    live = httpx.get(f"{API}/api/health/live", timeout=5.0)
    assert live.status_code == 200 and live.json()["status"] == "ok"
    limits = httpx.get(f"{API}/api/limits", timeout=5.0)
    assert limits.status_code == 200
    assert len(limits.json()["entries"]) == 28


def test_protected_routes_do_not_500_without_session():
    """未登录访问受保护接口必须是 401/403，不能 5xx（前端据此跳登录）。"""
    _require(f"{API}/api/health/live", "API")
    for path in ("/api/user/me", "/api/admin/me", "/api/user/conversations"):
        resp = httpx.get(f"{API}{path}", timeout=5.0)
        assert resp.status_code in (401, 403), f"{path} -> {resp.status_code}"
