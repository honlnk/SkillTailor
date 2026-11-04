"""Worker 循环错误路径回归（真实 MySQL）。

场景来源：P06 会话遗留的演示 Worker 与测试清库碰撞（model_calls 外键失效后，
任务行被外部删除），run_worker_once 的 except 分支访问回滚后已过期的 Job 实例
属性，ObjectDeletedError 逃逸出错误处理杀死了循环。这里固化两条不变量：
- 执行器异常 + 任务行仍在 → 按 attempt 重排队（requeued），不抛出；
- 执行器异常 + 任务行已被外部删除 → 处置 lost，不抛出。
"""

from __future__ import annotations

import uuid

import pytest
from sqlalchemy import delete, select

from app.infrastructure.db import get_session_factory
from app.modules import scheduler, worker
from app.modules.jobs_models import Job


def _cleanup(session, prefix: str) -> None:
    session.execute(delete(Job).where(Job.idempotency_key.like(f"{prefix}%")))
    session.commit()


def _enqueue(session, key: str) -> str:
    job = scheduler.enqueue_job(session, kind="advance_run", payload="{}",
                                idempotency_key=key)
    return job.id


def test_execute_error_job_present_requeues():
    factory = get_session_factory()
    session = factory()
    prefix = f"t-worker-{uuid.uuid4().hex[:8]}"
    try:
        job_id = _enqueue(session, f"{prefix}-a")

        def boom(saver, session, job):
            raise RuntimeError("executor down")

        original = worker.execute_job
        worker.execute_job = boom
        try:
            outcome = worker.run_worker_once(
                saver=None, worker_id="w-a", session=session)
        finally:
            worker.execute_job = original
        assert outcome["status"] == "error"
        assert outcome["job_id"] == job_id and outcome["kind"] == "advance_run"
        assert outcome["disposition"] == "requeued"

        session.expire_all()
        row = session.get(Job, job_id)
        assert row.status == "queued" and row.claimed_by is None
        assert row.attempt == 1 and "executor down" in row.last_error
    finally:
        _cleanup(session, prefix)
        session.close()


def test_execute_error_job_deleted_reports_lost_not_crash():
    factory = get_session_factory()
    session = factory()
    other = factory()
    prefix = f"t-worker-{uuid.uuid4().hex[:8]}"
    try:
        job_id = _enqueue(session, f"{prefix}-a")

        def boom(saver, sess, job):
            # 执行期间任务行被外部会话删除并提交（清库/重置竞态）
            other.execute(delete(Job).where(Job.id == job_id))
            other.commit()
            raise RuntimeError("fk broken")

        original = worker.execute_job
        worker.execute_job = boom
        try:
            outcome = worker.run_worker_once(
                saver=None, worker_id="w-a", session=session)
        finally:
            worker.execute_job = original
        # 回归点：不得抛 ObjectDeletedError；行已不在 → lost
        assert outcome["status"] == "error"
        assert outcome["job_id"] == job_id
        assert outcome["disposition"] == "lost"
        assert session.execute(select(Job).where(Job.id == job_id)).scalar_one_or_none() is None
    finally:
        _cleanup(session, prefix)
        session.close()
        other.close()
