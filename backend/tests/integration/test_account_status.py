"""P03-05 回归：账号启停——会话级联撤销与各复查点（真实 MySQL + 真实 HTTP）。

覆盖：
- 管理端启停 API：停用撤销全部会话（旧令牌 401 session_revoked、登录 403
  account_disabled）、重新启用可登录、重复停用幂等、不允许自停、404/权限矩阵；
- 执行上下文复查点：停用后建运行被拒（create_run）、排队运行执行前终态失败
  （start_run → failed/actor_unavailable）、等待中的运行冻结（accept/cancel 拒绝）
  且重新启用后同一运行可回答并完成、已回答的恢复任务在停用后不借 checkpoint
  继续（execute_resume_job → actor_unavailable，运行 failed、error 事件恰一次）。
"""

from __future__ import annotations

import uuid

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import delete, select

from app.infrastructure.checkpointer import build_checkpointer_from_settings
from app.infrastructure.db import get_session_factory
from app.main import create_app
from app.modules import minimal_flow as flow
from app.modules.answers import AnswerRejected, accept_answer, cancel_run, execute_resume_job
from app.modules.identity import models, service, sessions
from app.modules.jobs_models import Job
from app.modules.runtime_models import Run, RunEvent, RunStep, UserQuestion
from tests.fixtures import settle_password

PASSWORD = "actor-pass-123456"


def _cleanup_users(session, prefix: str) -> None:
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


def _cleanup_runs(session, run_ids: list[str]) -> None:
    for rid in run_ids:
        session.execute(delete(Job).where(Job.run_id == rid))
        session.execute(delete(RunEvent).where(RunEvent.run_id == rid))
        session.execute(delete(RunStep).where(RunStep.run_id == rid))
        session.execute(delete(UserQuestion).where(UserQuestion.run_id == rid))
        session.execute(delete(Run).where(Run.id == rid))
    session.commit()


@pytest.fixture()
def env():
    session = get_session_factory()()
    prefix = f"t-acct-{uuid.uuid4().hex[:8]}"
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
    saver = build_checkpointer_from_settings()
    run_ids: list[str] = []
    yield session, prefix, admin, client, headers, saver, run_ids
    _cleanup_runs(session, run_ids)
    _cleanup_users(session, prefix)
    session.close()
    for rid in run_ids:
        try:
            saver.delete_thread({"configurable": {"thread_id": rid}})
        except Exception:
            pass


def _make_user(session, prefix, name, customer_ids=(1, 3, 4, 27)):
    user, _ = service.create_user(
        session, actor_role=models.ROLE_ADMIN, username=f"{prefix}-{name}",
        password=PASSWORD, customer_ids=customer_ids,
    )
    settle_password(session, [user.id])  # 建模已改密
    return user
def _make_user(session, prefix, name, customer_ids=(1, 3, 4, 27)):
    user, _ = service.create_user(
        session, actor_role=models.ROLE_ADMIN, username=f"{prefix}-{name}",
        password=PASSWORD, customer_ids=customer_ids,
    )
    return user


def _set(session, admin, user_id, status):
    return service.set_user_status(
        session, actor_user_id=admin.id, actor_role=admin.role,
        target_user_id=user_id, status=status,
    )


def test_disable_revokes_sessions_and_blocks_actor(env):
    session, prefix, admin, client, headers, _, _ = env
    alice = _make_user(session, prefix, "alice")
    login = sessions.login(
        session, username=alice.username, password=PASSWORD,
        purpose=models.SESSION_PURPOSE_USER,
    ).token

    r = client.put(f"/api/admin/users/{alice.id}/status", headers=headers,
                   json={"status": "disabled"})
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["user"]["status"] == "disabled"
    assert body["revoked_sessions"] == 1  # 停用即撤销在线会话

    # 旧令牌立刻失效（不能借旧会话继续操作）；登录被 403 account_disabled 拒绝
    me = client.get("/api/user/me", headers={"Authorization": f"Bearer {login}"})
    assert me.status_code == 401 and me.json()["error"]["detail"] == "session_revoked"
    relogin = client.post("/api/auth/login", json={
        "username": alice.username, "password": PASSWORD, "purpose": "user",
    })
    client.cookies.clear()
    assert relogin.status_code == 403
    assert relogin.json()["error"]["detail"] == "account_disabled"

    # 代理查询以该用户为执行上下文 → 403 fail-closed
    q = client.post("/api/admin/tools/query-database", headers=headers, json={
        "datasource": "demo-business", "resource": "orders",
        "actor_user_id": alice.id,
    })
    assert q.status_code == 403
    assert q.json()["error"]["detail"] == "actor_unresolvable"

    # 重新启用：不产生撤销、可登录、执行上下文恢复（30 号订单可见）
    _, revoked = _set(session, admin, alice.id, models.STATUS_ACTIVE)
    assert revoked == 0
    relogin = client.post("/api/auth/login", json={
        "username": alice.username, "password": PASSWORD, "purpose": "user",
    })
    client.cookies.clear()
    assert relogin.status_code == 200
    q = client.post("/api/admin/tools/query-database", headers=headers, json={
        "datasource": "demo-business", "resource": "orders",
        "filters": [{"field": "id", "op": "eq", "value": 30}], "fields": ["id"],
        "actor_user_id": alice.id,
    })
    assert q.status_code == 200 and q.json()["status"] == "ok"


def test_status_api_guardrails(env):
    session, prefix, admin, client, headers, _, _ = env
    # 不允许停用自己（管理台会话随停用被撤销，自停即自锁）
    r = client.put(f"/api/admin/users/{admin.id}/status", headers=headers,
                   json={"status": "disabled"})
    assert r.status_code == 409
    assert r.json()["error"]["detail"] == "self_disable_forbidden"

    alice = _make_user(session, prefix, "guard")
    client.put(f"/api/admin/users/{alice.id}/status", headers=headers,
               json={"status": "disabled"})
    again = client.put(f"/api/admin/users/{alice.id}/status", headers=headers,
                       json={"status": "disabled"})
    assert again.status_code == 200
    assert again.json()["revoked_sessions"] == 0  # 重复停用幂等
    assert again.json()["user"]["status"] == "disabled"

    assert client.put("/api/admin/users/{0}/status".format(uuid.uuid4().hex),
                      headers=headers, json={"status": "disabled"}).status_code == 404
    assert client.put(f"/api/admin/users/{alice.id}/status",
                      json={"status": "disabled"}).status_code == 401  # 无凭据
    # 服务层同样拒绝非管理员
    from app.infrastructure.errors import PermissionDeniedError

    with pytest.raises(PermissionDeniedError):
        service.set_user_status(
            session, actor_user_id=alice.id, actor_role=models.ROLE_USER,
            target_user_id=alice.id, status=models.STATUS_ACTIVE,
        )


def test_disabled_actor_cannot_create_or_start_run(env):
    session, prefix, admin, _, _, saver, run_ids = env
    from app.infrastructure.errors import PermissionDeniedError

    alice = _make_user(session, prefix, "runner")
    _set(session, admin, alice.id, models.STATUS_DISABLED)

    with pytest.raises(PermissionDeniedError):  # 新请求入口复查
        flow.create_run(order_id=30, actor_user=alice.id)

    # 活跃时建运行 → 停用 → 执行前复查：终态失败，不执行图、不伪造结果
    _set(session, admin, alice.id, models.STATUS_ACTIVE)
    rid = flow.create_run(order_id=30, actor_user=alice.id)
    run_ids.append(rid)
    _set(session, admin, alice.id, models.STATUS_DISABLED)
    result = flow.start_run(saver, run_id=rid)
    assert result["status"] == "failed"
    assert result["error"]["code"] == "actor_unavailable"
    session.commit()
    run = session.execute(select(Run).where(Run.id == rid)).scalar_one()
    assert run.status == "failed" and run.error["code"] == "actor_unavailable"
    errors = session.execute(
        select(RunEvent).where(RunEvent.run_id == rid, RunEvent.event_type == "error")
    ).scalars().all()
    assert len(errors) == 1 and errors[0].payload["code"] == "actor_unavailable"


def test_waiting_run_freezes_then_recovers_after_reenable(env):
    session, prefix, admin, _, _, saver, run_ids = env
    alice = _make_user(session, prefix, "frozen")
    rid = flow.create_run(order_id=30, actor_user=alice.id)
    run_ids.append(rid)
    started = flow.start_run(saver, run_id=rid)
    assert started["status"] == "waiting_user"
    qid = started["question"]["question_id"]

    _set(session, admin, alice.id, models.STATUS_DISABLED)
    with pytest.raises(AnswerRejected):  # 停用后不能回答
        accept_answer(session, run_id=rid, question_id=qid,
                      owner_user_id=alice.id, answer="details")
    session.rollback()
    with pytest.raises(AnswerRejected):  # 停用后不能取消
        cancel_run(session, run_id=rid, owner_user_id=alice.id)
    session.rollback()
    session.commit()
    run = session.execute(select(Run).where(Run.id == rid)).scalar_one()
    assert run.status == "waiting_user"  # 冻结而非销毁

    # 重新启用 → 同一运行仍可回答并恢复完成
    _set(session, admin, alice.id, models.STATUS_ACTIVE)
    acc = accept_answer(session, run_id=rid, question_id=qid,
                        owner_user_id=alice.id, answer="details")
    assert acc["status"] == "accepted"
    job = session.execute(select(Job).where(Job.id == acc["job_id"])).scalar_one()
    outcome = execute_resume_job(saver, session, job)
    assert outcome == "executed"
    session.commit()
    # 列查询断言：运行行的推进由 flow 自己的会话落库，本会话身份映射是旧值
    status, output = session.execute(
        select(Run.status, Run.output).where(Run.id == rid)
    ).one()
    assert status == "succeeded" and output["mode"] == "details"


def test_resume_blocked_when_disabled_after_answer(env):
    session, prefix, admin, _, _, saver, run_ids = env
    alice = _make_user(session, prefix, "late")
    rid = flow.create_run(order_id=30, actor_user=alice.id)
    run_ids.append(rid)
    started = flow.start_run(saver, run_id=rid)
    qid = started["question"]["question_id"]
    acc = accept_answer(session, run_id=rid, question_id=qid,
                        owner_user_id=alice.id, answer="summary")

    # 回答之后、Worker 恢复之前被停用：不能借 checkpoint 继续
    _set(session, admin, alice.id, models.STATUS_DISABLED)
    job = session.execute(select(Job).where(Job.id == acc["job_id"])).scalar_one()
    outcome = execute_resume_job(saver, session, job)
    assert outcome == "actor_unavailable"
    session.commit()
    run_status, run_error = session.execute(
        select(Run.status, Run.error).where(Run.id == rid)
    ).one()
    assert run_status == "failed" and run_error["code"] == "actor_unavailable"
    errors = session.execute(
        select(RunEvent).where(RunEvent.run_id == rid, RunEvent.event_type == "error")
    ).scalars().all()
    assert len(errors) == 1
    # 幂等：重复执行同一任务不再推进也不再发事件
    assert execute_resume_job(saver, session, job) == "failed_noop"
    session.commit()
    errors = session.execute(
        select(RunEvent).where(RunEvent.run_id == rid, RunEvent.event_type == "error")
    ).scalars().all()
    assert len(errors) == 1
