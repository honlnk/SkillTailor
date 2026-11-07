"""P03-05 在线验收：账号启停——会话级联、授权失效与各复查点。

覆盖（真实 MySQL + 真实 HTTP + 真实 DB2Rest + 真实 checkpoint）：
  1) 管理端启停 API：停用撤销全部会话（旧令牌 401/登录 403，库中 revoked_reason=
     account_disabled）、代理查询执行上下文即时 fail-closed、重新启用需重新登录；
  2) 运行生命周期复查点：停用后建运行被拒；排队运行执行前终态失败
     （actor_unavailable，不执行图不伪造结果）；等待中的运行冻结（不能回答/取消），
     重新启用后同一运行可回答并恢复完成；已回答的恢复任务在停用后不借 checkpoint
     继续（运行 failed、error 事件恰一次、幂等重放不再推进）；
  3) 守卫矩阵：自停 409、重复停用幂等、未知用户 404、无凭据/用户端令牌 401。

运行：backend 下 `.venv\\Scripts\\python.exe tests\\p03_05_verify_account_status.py`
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
from app.modules.answers import AnswerRejected, accept_answer, cancel_run, execute_resume_job  # noqa: E402
from app.modules.identity import models, service, sessions  # noqa: E402
from app.modules.jobs_models import Job  # noqa: E402
from app.modules.runtime_models import Run, RunEvent, RunStep, UserQuestion  # noqa: E402
from actor_harness import ensure_admin  # noqa: E402

PREFIX = f"p305-vfy-{uuid.uuid4().hex[:8]}"
PASSWORD = "actor-pass-123456"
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


def run_columns(session, run_id: str) -> tuple:
    return session.execute(
        select(Run.status, Run.error, Run.output).where(Run.id == run_id)
    ).one()


def main() -> int:
    session = get_session_factory()()
    saver = build_checkpointer_from_settings()
    client = TestClient(create_app(process="api"))
    admin_headers, _ = ensure_admin(f"{PREFIX[:9]}adm")
    run_ids: list[str] = []
    try:
        print("== 1) 启停 API 与会话级联 ==")
        r = client.post("/api/admin/users", headers=admin_headers, json={
            "username": f"{PREFIX}-alice", "role": "user", "customer_ids": [1, 3, 4, 27],
        })
        alice = r.json()["user"]["user_id"]
        initial_pw = r.json()["initial_password"]
        t1 = sessions.login(session, username=f"{PREFIX}-alice", password=initial_pw,
                            purpose=models.SESSION_PURPOSE_USER).token
        t2 = sessions.login(session, username=f"{PREFIX}-alice", password=initial_pw,
                            purpose=models.SESSION_PURPOSE_USER).token
        session.commit()

        r = client.put(f"/api/admin/users/{alice}/status", headers=admin_headers,
                       json={"status": "disabled"})
        check("HTTP 停用 200", r.status_code == 200
              and r.json()["user"]["status"] == "disabled", f"status={r.status_code}")
        check("停用撤销在线会话（两枚全部）", r.json()["revoked_sessions"] == 2,
              f"revoked={r.json()['revoked_sessions']}")

        me = client.get("/api/user/me", headers={"Authorization": f"Bearer {t1}"})
        check("旧令牌立刻 401 session_revoked", me.status_code == 401
              and me.json()["error"]["detail"] == "session_revoked", f"HTTP {me.status_code}")
        relogin = client.post("/api/auth/login", json={
            "username": f"{PREFIX}-alice", "password": initial_pw, "purpose": "user",
        })
        client.cookies.clear()
        check("停用后登录 403 account_disabled", relogin.status_code == 403
              and relogin.json()["error"]["detail"] == "account_disabled",
              f"HTTP {relogin.status_code}")

        session.commit()
        reasons = session.execute(
            select(models.AuthSession.revoked_reason).where(
                models.AuthSession.user_id == alice,
                models.AuthSession.revoked_reason.is_not(None))
        ).scalars().all()
        check("库中撤销原因 account_disabled ×2", reasons == ["account_disabled"] * 2, str(reasons))

        q = client.post("/api/admin/tools/query-database", headers=admin_headers, json={
            "datasource": "demo-business", "resource": "orders",
            "filters": [{"field": "id", "op": "eq", "value": 30}], "fields": ["id"],
            "actor_user_id": alice,
        })
        check("停用后代理查询 403 actor_unresolvable", q.status_code == 403
              and q.json()["error"]["detail"] == "actor_unresolvable", f"HTTP {q.status_code}")

        r2 = client.put(f"/api/admin/users/{alice}/status", headers=admin_headers,
                        json={"status": "disabled"})
        check("重复停用幂等（撤销数 0）", r2.status_code == 200
              and r2.json()["revoked_sessions"] == 0, f"revoked={r2.json()['revoked_sessions']}")

        enable = client.put(f"/api/admin/users/{alice}/status", headers=admin_headers,
                            json={"status": "active"})
        check("重新启用 200", enable.status_code == 200
              and enable.json()["user"]["status"] == "active")
        still_old = client.get("/api/user/me", headers={"Authorization": f"Bearer {t2}"})
        check("启用不复活已撤销会话（需重新登录）", still_old.status_code == 401, f"HTTP {still_old.status_code}")
        # 启用后登录走真实口令（原口令未变，直接复登验证）
        ok_login = client.post("/api/auth/login", json={
            "username": f"{PREFIX}-alice", "password": initial_pw, "purpose": "user",
        })
        client.cookies.clear()
        check("启用后可重新登录", ok_login.status_code == 200, f"HTTP {ok_login.status_code}")

        print("== 2) 守卫矩阵 ==")
        admin_id = session.execute(
            select(models.User.id).where(models.User.username.like(f"{PREFIX[:9]}adm%"))
        ).scalars().first()
        self_disable = client.put(f"/api/admin/users/{admin_id}/status", headers=admin_headers,
                                  json={"status": "disabled"})
        check("自停 409 self_disable_forbidden", self_disable.status_code == 409
              and self_disable.json()["error"]["detail"] == "self_disable_forbidden",
              f"HTTP {self_disable.status_code}")
        check("未知用户 404", client.put("/api/admin/users/{0}/status".format(uuid.uuid4().hex),
                                        headers=admin_headers,
                                        json={"status": "disabled"}).status_code == 404)
        check("无凭据 401", client.put(f"/api/admin/users/{alice}/status",
                                       json={"status": "active"}).status_code == 401)

        print("== 3) 运行生命周期复查点 ==")
        from app.infrastructure.errors import PermissionDeniedError

        bob, _ = service.create_user(
            session, actor_role=models.ROLE_ADMIN, username=f"{PREFIX}-bob",
            password=PASSWORD, customer_ids=[1, 3, 4, 27],
        )
        service.set_user_status(session, actor_user_id=admin_id, actor_role=models.ROLE_ADMIN,
                                target_user_id=bob.id, status=models.STATUS_DISABLED)
        session.commit()

        rejected = False
        try:
            flow.create_run(order_id=30, actor_user=bob.id)  # 新请求入口复查
        except PermissionDeniedError:
            rejected = True
        check("停用后建运行被拒（fail-closed）", rejected)

        service.set_user_status(session, actor_user_id=admin_id, actor_role=models.ROLE_ADMIN,
                                target_user_id=bob.id, status=models.STATUS_ACTIVE)
        session.commit()
        rid = flow.create_run(order_id=30, actor_user=bob.id)
        run_ids.append(rid)
        service.set_user_status(session, actor_user_id=admin_id, actor_role=models.ROLE_ADMIN,
                                target_user_id=bob.id, status=models.STATUS_DISABLED)
        session.commit()
        result = flow.start_run(saver, run_id=rid)  # 任务执行前复查
        session.commit()
        status, error, _ = run_columns(session, rid)
        errors = session.execute(
            select(RunEvent.payload).where(RunEvent.run_id == rid,
                                           RunEvent.event_type == "error")
        ).scalars().all()
        check("排队运行执行前终态失败 actor_unavailable",
              result.get("status") == "failed" and status == "failed"
              and error["code"] == "actor_unavailable",
              f"result={result.get('status')} run={status}")
        check("失败 error 事件恰一次", len(errors) == 1
              and errors[0]["code"] == "actor_unavailable", f"events={len(errors)}")

        # 等待中的运行：冻结 → 重新启用 → 同一运行回答并完成
        service.set_user_status(session, actor_user_id=admin_id, actor_role=models.ROLE_ADMIN,
                                target_user_id=bob.id, status=models.STATUS_ACTIVE)
        session.commit()
        rid2 = flow.create_run(order_id=30, actor_user=bob.id)
        run_ids.append(rid2)
        started = flow.start_run(saver, run_id=rid2)
        qid = started["question"]["question_id"]
        check("活跃用户运行到 waiting_user", started["status"] == "waiting_user",
              f"status={started['status']}")
        service.set_user_status(session, actor_user_id=admin_id, actor_role=models.ROLE_ADMIN,
                                target_user_id=bob.id, status=models.STATUS_DISABLED)
        session.commit()
        blocked_answer = blocked_cancel = False
        try:
            accept_answer(session, run_id=rid2, question_id=qid,
                          owner_user_id=bob.id, answer="details")
        except AnswerRejected:
            blocked_answer = True
            session.rollback()
        try:
            cancel_run(session, run_id=rid2, owner_user_id=bob.id)
        except AnswerRejected:
            blocked_cancel = True
            session.rollback()
        session.commit()
        status2, _, _ = run_columns(session, rid2)
        q_status = session.execute(
            select(UserQuestion.status).where(UserQuestion.id == qid)
        ).scalar_one()
        check("停用期间不能回答/取消（冻结）", blocked_answer and blocked_cancel
              and status2 == "waiting_user" and q_status == "open",
              f"answer_blocked={blocked_answer} cancel_blocked={blocked_cancel} run={status2} q={q_status}")

        service.set_user_status(session, actor_user_id=admin_id, actor_role=models.ROLE_ADMIN,
                                target_user_id=bob.id, status=models.STATUS_ACTIVE)
        session.commit()
        acc = accept_answer(session, run_id=rid2, question_id=qid,
                            owner_user_id=bob.id, answer="details")
        job = session.execute(select(Job).where(Job.id == acc["job_id"])).scalar_one()
        outcome = execute_resume_job(saver, session, job)
        session.commit()
        status3, _, output3 = run_columns(session, rid2)
        items = {i["product"]: i["quantity"] for i in (output3 or {}).get("items", [])}
        check("重新启用后同一运行回答并恢复完成",
              acc["status"] == "accepted" and outcome == "executed"
              and status3 == "succeeded" and items.get("Northwind Traders Beer") == 100,
              f"outcome={outcome} run={status3} items={len(items)}")

        # 已回答 → 停用 → 恢复任务不借 checkpoint 继续
        rid3 = flow.create_run(order_id=30, actor_user=bob.id)
        run_ids.append(rid3)
        started3 = flow.start_run(saver, run_id=rid3)
        qid3 = started3["question"]["question_id"]
        acc3 = accept_answer(session, run_id=rid3, question_id=qid3,
                             owner_user_id=bob.id, answer="summary")
        service.set_user_status(session, actor_user_id=admin_id, actor_role=models.ROLE_ADMIN,
                                target_user_id=bob.id, status=models.STATUS_DISABLED)
        session.commit()
        job3 = session.execute(select(Job).where(Job.id == acc3["job_id"])).scalar_one()
        outcome3 = execute_resume_job(saver, session, job3)
        again = execute_resume_job(saver, session, job3)  # 幂等重放
        session.commit()
        status4, error4, output4 = run_columns(session, rid3)
        errors3 = session.execute(
            select(RunEvent.payload).where(RunEvent.run_id == rid3,
                                           RunEvent.event_type == "error")
        ).scalars().all()
        check("停用后恢复任务不借 checkpoint 继续（运行 failed 不伪造成功）",
              outcome3 == "actor_unavailable" and status4 == "failed"
              and error4["code"] == "actor_unavailable" and output4 is None,
              f"outcome={outcome3} run={status4}")
        check("失败幂等（重放不再推进、事件恰一次）",
              again == "failed_noop" and len(errors3) == 1,
              f"again={again} events={len(errors3)}")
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
