"""P03-02 在线验收：登录、退出、会话过期失效与凭据重置（真实 HTTP + 真实 MySQL）。

覆盖：
  1) HTTP 登录：成功（令牌一次性下发、库中仅哈希、last_login_at 更新）、
     口令错误/未知用户统一 401 login_failed、停用账号 403 account_disabled；
  2) /api/auth/me：有效令牌 200；篡改令牌/缺头 401；
  3) 会话用途域：用户端令牌不能过管理端校验（purpose mismatch）；
  4) 退出：HTTP logout 后 /me 401 session_revoked，重复 logout 幂等，库中
     revoked_at+reason=logout；
  5) 过期：ttl=0 的会话校验 401 session_expired；
  6) 本人改密（HTTP）：错原口令 401；成功后当前会话保留、其他会话撤销、
     旧口令不能再登录、must_reset 清除；
  7) 管理员重置（服务层）：撤销目标全部会话、一次性口令、必须首登重置、
     非管理员被拒；
  8) 错误信封统一 {"error":{code,message,...}}。

运行：backend 下 `.venv\\Scripts\\python.exe tests\\p03_02_verify_auth.py`
"""

from __future__ import annotations

import sys
import uuid
from pathlib import Path

BACKEND = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(BACKEND))

from fastapi.testclient import TestClient  # noqa: E402
from sqlalchemy import delete, select  # noqa: E402

from app.infrastructure.db import get_session_factory  # noqa: E402
from app.infrastructure.errors import PermissionDeniedError, UnauthorizedError  # noqa: E402
from app.main import create_app  # noqa: E402
from app.modules.identity import models, service, sessions  # noqa: E402

PREFIX = f"p302-vfy-{uuid.uuid4().hex[:8]}"
RESULTS: list[tuple[str, bool, str]] = []

def _post_login(client, **kw):
    """登录并立即清空客户端 Cookie：本脚本全程保持 Bearer 形态回归
    （P03-03 起 /api/auth/login 会同时下发会话 Cookie，Cookie 形态由
    tests/test_security.py 与 tests/p03_03_verify_split.py 验收覆盖）。"""
    r = client.post("/api/auth/login", **kw)
    client.cookies.clear()
    return r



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


def main() -> int:
    session = get_session_factory()()
    client = TestClient(create_app(process="api"))
    try:
        print("== 1) HTTP 登录 ==")
        admin, admin_pw = None, "admin-pass-123456"
        admin = service.create_user(
            session, actor_role=models.ROLE_ADMIN, username=f"{PREFIX}-admin",
            password=admin_pw, role=models.ROLE_ADMIN,
        )[0]
        user, user_pw = None, "user-pass-123456"
        user = service.create_user(
            session, actor_role=models.ROLE_ADMIN, username=f"{PREFIX}-user", password=user_pw,
            customer_ids=[1, 27],
        )[0]

        r = _post_login(client, json={
            "username": user.username, "password": user_pw, "purpose": "user",
        })
        check("登录成功 200", r.status_code == 200, f"status={r.status_code}")
        body = r.json()
        token1 = body.get("token", "")
        check("令牌一次性下发且非空", bool(token1) and len(token1) >= 32, f"len={len(token1)}")
        check("响应不带口令哈希", "password_hash" not in body and "password" not in body)
        session.commit()
        hashes = session.execute(
            select(models.AuthSession.token_hash).where(models.AuthSession.user_id == user.id)
        ).scalars().all()
        check("库中仅存令牌哈希", sessions.hash_token(token1) in hashes and token1 not in hashes)
        last_login = session.execute(
            select(models.User.last_login_at).where(models.User.id == user.id)
        ).scalar_one()
        check("last_login_at 已更新", last_login is not None)

        r_bad = _post_login(client, json={
            "username": user.username, "password": "totally-wrong-9", "purpose": "user",
        })
        e = r_bad.json().get("error", {})
        check("错误口令 401 login_failed", r_bad.status_code == 401 and e.get("detail") == "login_failed", str(e))
        r_ghost = _post_login(client, json={
            "username": f"{PREFIX}-ghost", "password": "whatever-pass-9", "purpose": "user",
        })
        eg = r_ghost.json().get("error", {})
        check("未知用户同样 401 login_failed（不区分存在性）",
              r_ghost.status_code == 401 and eg.get("detail") == "login_failed", str(eg))
        r_badpurpose = _post_login(client, json={
            "username": user.username, "password": user_pw, "purpose": "session",
        })
        check("非法 purpose 422", r_badpurpose.status_code == 422)

        user.status = models.STATUS_DISABLED
        session.commit()
        r_disabled = _post_login(client, json={
            "username": user.username, "password": user_pw, "purpose": "user",
        })
        ed = r_disabled.json().get("error", {})
        check("停用账号 403 account_disabled",
              r_disabled.status_code == 403 and ed.get("detail") == "account_disabled", str(ed))
        user.status = models.STATUS_ACTIVE
        session.commit()

        print("== 2) /api/auth/me ==")
        r_me = client.get("/api/auth/me", headers={"Authorization": f"Bearer {token1}"})
        m = r_me.json()
        check("有效令牌 /me 200", r_me.status_code == 200 and m.get("username") == user.username, str(m)[:120])
        check("/me 不回传口令字段", "password_hash" not in m)
        r_tamper = client.get("/api/auth/me", headers={"Authorization": f"Bearer {token1}x"})
        check("篡改令牌 401 session_invalid", r_tamper.status_code == 401
              and r_tamper.json()["error"]["detail"] == "session_invalid")
        r_nohdr = client.get("/api/auth/me")
        check("缺 Bearer 头 401", r_nohdr.status_code == 401)

        print("== 3) 会话用途域 ==")
        r_admin = _post_login(client, json={
            "username": admin.username, "password": admin_pw, "purpose": "admin",
        })
        admin_token = r_admin.json()["token"]
        check("管理员可登录管理台用途", r_admin.status_code == 200)
        session.commit()
        mismatched = False
        try:
            sessions.authenticate(session, token=token1, purpose="admin")
        except UnauthorizedError as exc:
            mismatched = exc.detail == "session_purpose_mismatch"
            session.rollback()
        check("用户端令牌不能过管理端校验", mismatched)
        admin_on_user = False
        try:
            sessions.authenticate(session, token=admin_token, purpose="user")
        except UnauthorizedError as exc:
            admin_on_user = exc.detail == "session_purpose_mismatch"
            session.rollback()
        check("管理台令牌不能过用户端校验", admin_on_user)

        print("== 4) 退出 ==")
        r_out = client.post("/api/auth/logout", headers={"Authorization": f"Bearer {token1}"})
        check("logout 200 revoked=true", r_out.status_code == 200 and r_out.json().get("revoked") is True)
        r_me2 = client.get("/api/auth/me", headers={"Authorization": f"Bearer {token1}"})
        check("退出后 /me 401 session_revoked",
              r_me2.status_code == 401 and r_me2.json()["error"]["detail"] == "session_revoked")
        session.commit()
        revoked_row = session.execute(
            select(models.AuthSession.revoked_at, models.AuthSession.revoked_reason)
            .where(models.AuthSession.token_hash == sessions.hash_token(token1))
        ).one()
        check("库中 revoked_at/reason=logout", revoked_row[0] is not None and revoked_row[1] == "logout")
        r_out2 = client.post("/api/auth/logout", headers={"Authorization": f"Bearer {token1}"})
        check("重复 logout 幂等 revoked=false", r_out2.status_code == 200 and r_out2.json().get("revoked") is False)

        print("== 5) 会话过期 ==")
        expired = sessions.login(session, username=user.username, password=user_pw, purpose="user", ttl_hours=0)
        session.commit()
        expired_hit = False
        try:
            sessions.authenticate(session, token=expired.token, purpose="user")
        except UnauthorizedError as exc:
            expired_hit = exc.detail == "session_expired"
            session.rollback()
        check("ttl=0 会话校验 401 session_expired", expired_hit)

        print("== 6) 本人改密（HTTP）==")
        s1 = _post_login(client, json={
            "username": user.username, "password": user_pw, "purpose": "user"}).json()
        s2 = _post_login(client, json={
            "username": user.username, "password": user_pw, "purpose": "user"}).json()
        session.commit()
        r_wrongold = client.post("/api/auth/password", json={
            "old_password": "wrong-old-pass-9", "new_password": "fresh-pass-456789",
        }, headers={"Authorization": f"Bearer {s1['token']}"})
        check("错原口令 401 old_password_mismatch",
              r_wrongold.status_code == 401 and r_wrongold.json()["error"]["detail"] == "old_password_mismatch")
        r_chg = client.post("/api/auth/password", json={
            "old_password": user_pw, "new_password": "fresh-pass-456789",
        }, headers={"Authorization": f"Bearer {s1['token']}"})
        check("改密 200", r_chg.status_code == 200, str(r_chg.json())[:100])
        r_s1 = client.get("/api/auth/me", headers={"Authorization": f"Bearer {s1['token']}"})
        check("当前会话保留可用", r_s1.status_code == 200)
        r_s2 = client.get("/api/auth/me", headers={"Authorization": f"Bearer {s2['token']}"})
        check("其他会话已撤销 401 session_revoked",
              r_s2.status_code == 401 and r_s2.json()["error"]["detail"] == "session_revoked")
        r_oldlogin = _post_login(client, json={
            "username": user.username, "password": user_pw, "purpose": "user"})
        check("旧口令不能再登录", r_oldlogin.status_code == 401)
        r_newlogin = _post_login(client, json={
            "username": user.username, "password": "fresh-pass-456789", "purpose": "user"})
        check("新口令可登录且 must_reset=False",
              r_newlogin.status_code == 200 and r_newlogin.json()["must_reset_password"] is False)
        token1 = r_newlogin.json()["token"]
        session.commit()

        print("== 7) 管理员重置（服务层）==")
        live = _post_login(client, json={
            "username": user.username, "password": "fresh-pass-456789", "purpose": "user"}).json()
        session.commit()
        denied = False
        try:
            service.admin_reset_password(session, actor_role=models.ROLE_USER, user_id=user.id)
        except PermissionDeniedError:
            denied = True
            session.rollback()
        check("非管理员重置被拒", denied)
        _, generated = service.admin_reset_password(session, actor_role=models.ROLE_ADMIN, user_id=user.id)
        session.commit()
        check("生成一次性口令", bool(generated) and len(generated) >= 20)
        r_revoked = client.get("/api/auth/me", headers={"Authorization": f"Bearer {live['token']}"})
        check("重置后目标全部会话失效",
              r_revoked.status_code == 401 and r_revoked.json()["error"]["detail"] == "session_revoked")
        r_reset_login = _post_login(client, json={
            "username": user.username, "password": generated, "purpose": "user"})
        check("一次性口令可登录且必须首登重置",
              r_reset_login.status_code == 200 and r_reset_login.json()["must_reset_password"] is True,
              f"status={r_reset_login.status_code} must_reset={r_reset_login.json().get('must_reset_password')}")
        token1 = r_reset_login.json()["token"]
        session.commit()

        print("== 8) 错误信封统一 ==")
        shapes_ok = all(
            isinstance(resp.json().get("error"), dict) and "code" in resp.json()["error"] and "message" in resp.json()["error"]
            for resp in (r_bad, r_ghost, r_disabled, r_tamper, r_me2, r_wrongold)
        )
        check("所有非 2xx 均为 {\"error\":{code,message,...}}", shapes_ok)
    finally:
        cleanup(session)
        session.close()

    passed = sum(1 for _, ok, _ in RESULTS if ok)
    print(f"\nRESULT: {'PASS' if passed == len(RESULTS) else 'FAIL'} ({passed}/{len(RESULTS)})")
    return 0 if passed == len(RESULTS) else 1


if __name__ == "__main__":
    sys.exit(main())
