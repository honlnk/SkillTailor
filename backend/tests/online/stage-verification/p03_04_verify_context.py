"""P03-04 在线验收：正式执行上下文（身份表授权）与统一对象归属。

覆盖（真实 MySQL + 真实 HTTP + 真实 DB2Rest）：
  1) 管理员经用户维护 API 创建带客户范围的用户 → 以 actor_user_id 查询即受
     该范围约束（身份表 → get_actor_scope → 强制过滤全链路）；
  2) 范围经 HTTP 替换后立即生效（订单白名单缓存失效）；
  3) X-Debug-User 调试头已死：携带也不再影响范围（缺省不受限管理路径）；
  4) 未知/空白名单/停用用户的 actor_user_id 一律 403 fail-closed；
  5) 统一归属检查：B 不能回答/取消 A 的运行与问题，A 可以（真实用户 id 走
     accept_answer/cancel_run）；
  6) 普通用户会话访问用户维护 API → 401（服务端拒绝）。

运行：backend 下 `.venv\\Scripts\\python.exe tests\\p03_04_verify_context.py`
"""

from __future__ import annotations

import pathlib
import sys
import uuid

ROOT = pathlib.Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / "backend"))
sys.path.insert(0, str(ROOT / "backend" / "tests"))

from fastapi.testclient import TestClient  # noqa: E402
from sqlalchemy import delete, select  # noqa: E402

from app.infrastructure.checkpointer import build_checkpointer_from_settings  # noqa: E402
from app.infrastructure.db import get_session_factory  # noqa: E402
from app.main import create_app  # noqa: E402
from app.modules import minimal_flow as flow  # noqa: E402
from app.modules.answers import AnswerRejected, accept_answer, cancel_run  # noqa: E402
from app.modules.identity import models, service, sessions  # noqa: E402
from app.modules.jobs_models import Job  # noqa: E402
from app.modules.runtime_models import Run, RunEvent, RunStep, UserQuestion  # noqa: E402
from actor_harness import ensure_admin  # noqa: E402

PREFIX = f"p304-vfy-{uuid.uuid4().hex[:8]}"
RESULTS: list[tuple[str, bool, str]] = []


def check(name: str, ok: bool, note: str = "") -> None:
    RESULTS.append((name, bool(ok), note))
    print(f"  [{'PASS' if ok else 'FAIL'}] {name}" + (f" —— {note}" if note else ""))


def cleanup(session, run_ids: list[str]) -> None:
    for prefix in (PREFIX, f"{PREFIX[:9]}adm"):
        ids = list(
            session.execute(
                select(models.User.id).where(models.User.username.like(f"{prefix}%"))
            ).scalars()
        )
        if ids:
            session.execute(delete(models.AuthSession).where(models.AuthSession.user_id.in_(ids)))
            session.execute(
                delete(models.UserCustomerScope).where(models.UserCustomerScope.user_id.in_(ids))
            )
            session.execute(delete(models.User).where(models.User.id.in_(ids)))
    for rid in run_ids:
        session.execute(delete(Job).where(Job.run_id == rid))
        session.execute(delete(RunEvent).where(RunEvent.run_id == rid))
        session.execute(delete(RunStep).where(RunStep.run_id == rid))
        session.execute(delete(UserQuestion).where(UserQuestion.run_id == rid))
        session.execute(delete(Run).where(Run.id == rid))
    session.commit()


def main() -> int:
    session = get_session_factory()()
    saver = build_checkpointer_from_settings()
    client = TestClient(create_app(process="api"))
    admin_headers, _ = ensure_admin(f"{PREFIX[:9]}adm")
    run_ids: list[str] = []
    try:
        print("== 1) 用户维护 API 创建 → 正式范围查询 ==")
        r = client.post("/api/admin/users", headers=admin_headers, json={
            "username": f"{PREFIX}-alice", "role": "user", "customer_ids": [1, 3, 4, 27],
        })
        check("HTTP 创建用户 201", r.status_code == 201, f"status={r.status_code}")
        alice = r.json()["user"]["user_id"]

        q = client.post("/api/admin/tools/query-database", headers=admin_headers, json={
            "datasource": "demo-business", "resource": "orders",
            "filters": [{"field": "id", "op": "eq", "value": 30}], "fields": ["id"],
            "actor_user_id": alice,
        })
        check("以 alice 上下文查 30 号订单 ok（范围含 27）",
              q.status_code == 200 and q.json().get("status") == "ok", f"status={q.status_code}")

        print("== 2) 范围替换即时生效 ==")
        r = client.put(f"/api/admin/users/{alice}/scopes", headers=admin_headers,
                       json={"customer_ids": [6, 7, 8]})
        check("HTTP 替换范围 200", r.status_code == 200 and r.json()["customer_ids"] == [6, 7, 8])
        q = client.post("/api/admin/tools/query-database", headers=admin_headers, json={
            "datasource": "demo-business", "resource": "orders",
            "filters": [{"field": "id", "op": "eq", "value": 30}], "fields": ["id"],
            "actor_user_id": alice,
        })
        check("替换后 30 号订单 empty（缓存已失效）",
              q.status_code == 200 and q.json().get("status") == "empty",
              f"status={q.status_code} body_status={q.json().get('status')}")

        print("== 3) X-Debug-User 调试头已死 ==")
        q = client.post("/api/admin/tools/query-database", headers={**admin_headers, "X-Debug-User": "user-b"}, json={
            "datasource": "demo-business", "resource": "orders",
            "filters": [{"field": "id", "op": "eq", "value": 30}], "fields": ["id"],
        })
        check("带调试头缺省 actor_user_id → 不受限（30 可见）",
              q.status_code == 200 and q.json().get("status") == "ok",
              f"status={q.status_code}")

        print("== 4) 未知/空白名单/停用 actor fail-closed ==")
        q = client.post("/api/admin/tools/query-database", headers=admin_headers, json={
            "datasource": "demo-business", "resource": "orders",
            "actor_user_id": uuid.uuid4().hex,
        })
        e = q.json().get("error", {})
        check("未知 actor_user_id 403", q.status_code == 403 and e.get("detail") == "actor_unresolvable", str(e))

        r = client.post("/api/admin/users", headers=admin_headers, json={
            "username": f"{PREFIX}-empty", "role": "user",
        })
        empty_id = r.json()["user"]["user_id"]
        q = client.post("/api/admin/tools/query-database", headers=admin_headers, json={
            "datasource": "demo-business", "resource": "orders",
            "actor_user_id": empty_id,
        })
        check("空白名单用户 403 actor_unresolvable", q.status_code == 403
              and q.json()["error"]["detail"] == "actor_unresolvable", f"status={q.status_code}")

        bob, _ = service.create_user(
            session, actor_role=models.ROLE_ADMIN, username=f"{PREFIX}-bob",
            password="bob-pass-123456", customer_ids=[6, 7, 8],
        )
        session.execute(
            models.User.__table__.update().where(models.User.id == bob.id)
            .values(status=models.STATUS_DISABLED)
        )
        session.commit()
        q = client.post("/api/admin/tools/query-database", headers=admin_headers, json={
            "datasource": "demo-business", "resource": "orders",
            "actor_user_id": bob.id,
        })
        check("停用用户 403 actor_unresolvable", q.status_code == 403, f"status={q.status_code}")

        print("== 5) 统一对象归属（真实用户 id） ==")
        carol, _ = service.create_user(
            session, actor_role=models.ROLE_ADMIN, username=f"{PREFIX}-carol",
            password="carol-pass-123456", customer_ids=[1, 3, 4, 27],
        )
        mallory, _ = service.create_user(
            session, actor_role=models.ROLE_ADMIN, username=f"{PREFIX}-mallory",
            password="mallory-pass-123456", customer_ids=[6, 7, 8],
        )
        session.commit()
        rid = flow.create_run(order_id=30, actor_user=carol.id)
        run_ids.append(rid)
        started = flow.start_run(saver, run_id=rid)
        qid = started["question"]["question_id"]
        check("A 名下运行到 waiting_user", started["status"] == "waiting_user",
              f"status={started['status']}")

        rejected = False
        try:
            accept_answer(session, run_id=rid, question_id=qid,
                          owner_user_id=mallory.id, answer="details")
        except AnswerRejected as exc:
            rejected = "本人" in str(exc)
            session.rollback()
        check("B 不能回答 A 的问题（归属拒绝）", rejected)

        acc = accept_answer(session, run_id=rid, question_id=qid,
                            owner_user_id=carol.id, answer="details")
        check("A 本人回答被接受", acc["status"] == "accepted", str(acc))

        rejected = False
        try:
            cancel_run(session, run_id=rid, owner_user_id=mallory.id)
        except AnswerRejected:
            rejected = True
            session.rollback()
        check("B 不能取消 A 的运行（归属拒绝）", rejected)

        print("== 6) 普通用户会话访问管理 API 被拒 ==")
        carol_login = sessions.login(
            session, username=carol.username, password="carol-pass-123456",
            purpose=models.SESSION_PURPOSE_USER,
        ).token
        session.commit()
        r = client.get("/api/admin/users", headers={"Authorization": f"Bearer {carol_login}"})
        check("用户端令牌访问用户维护 API 401",
              r.status_code == 401 and r.json()["error"]["detail"] == "session_purpose_mismatch",
              f"status={r.status_code}")
    finally:
        cleanup(session, run_ids)
        session.close()
        for rid in run_ids:
            try:
                saver.delete_thread({"configurable": {"thread_id": rid}})
            except Exception:
                pass

    passed = sum(1 for _, ok, _ in RESULTS if ok)
    print(f"\nRESULT: {'PASS' if passed == len(RESULTS) else 'FAIL'} ({passed}/{len(RESULTS)})")
    return 0 if passed == len(RESULTS) else 1


if __name__ == "__main__":
    sys.exit(main())
