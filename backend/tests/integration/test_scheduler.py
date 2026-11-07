"""P02-02 回归：任务队列核心不变量（真实 MySQL；完整场景见 p02_02_verify_scheduler.py）。"""

from __future__ import annotations

import uuid

import pytest
from sqlalchemy import delete, select, update

from app.infrastructure.db import get_session_factory
from app.modules import scheduler
from app.modules.jobs_models import Job


def _cleanup(session, prefix: str) -> None:
    session.execute(delete(Job).where(Job.idempotency_key.like(f"{prefix}%")))
    session.commit()


def test_idempotent_enqueue_single_row():
    factory = get_session_factory()
    session = factory()
    prefix = f"t-sched-{uuid.uuid4().hex[:8]}"
    try:
        key = f"{prefix}-a"
        first = scheduler.enqueue_job(session, kind="advance_conversation", payload="{}",
                                      idempotency_key=key)
        second = scheduler.enqueue_job(session, kind="advance_conversation", payload="{}",
                                       idempotency_key=key)
        assert first.id == second.id
        count = session.execute(
            select(Job.id).where(Job.idempotency_key == key)
        ).scalars().all()
        assert len(count) == 1
    finally:
        _cleanup(session, prefix)
        session.close()


def test_lease_takeover_blocks_stale_writes():
    factory = get_session_factory()
    sa, sb = factory(), factory()
    prefix = f"t-sched-{uuid.uuid4().hex[:8]}"
    try:
        job = scheduler.enqueue_job(sa, kind="advance_run", payload="{}",
                                    idempotency_key=f"{prefix}-a")
        # a 持有新鲜租约 → b 领取不到
        first = scheduler.claim_next_job(sa, "worker-a", lease_seconds=120)
        assert first is not None and first.id == job.id
        assert scheduler.claim_next_job(sb, "worker-b", lease_seconds=120) is None

        # 租约过期 → b 接管，ownership/attempt 递增
        sa.execute(update(Job).where(Job.id == job.id)
                   .values(lease_expires_at=Job.created_at))  # 一定已过期
        sa.commit()
        taken = scheduler.claim_next_job(sb, "worker-b", lease_seconds=120)
        assert taken is not None and taken.claimed_by == "worker-b"
        assert taken.ownership == 2 and taken.attempt == 2

        # 旧持有者 a 的所有写入被拒；新持有者 b 成功
        assert not scheduler.complete_job(sa, job.id, "worker-a", 1)
        assert not scheduler.renew_lease(sa, job.id, "worker-a", 1)
        assert not scheduler.fail_job(sa, job.id, "worker-a", 1, error="stale")
        assert scheduler.complete_job(sb, job.id, "worker-b", 2)
    finally:
        _cleanup(sa, prefix)
        sa.close()
        sb.close()


def test_release_or_fail_requeue_then_terminal():
    factory = get_session_factory()
    session = factory()
    prefix = f"t-sched-{uuid.uuid4().hex[:8]}"
    try:
        scheduler.enqueue_job(session, kind="advance_conversation", payload="{}",
                              idempotency_key=f"{prefix}-a")
        attempts = []
        outcomes = []
        for i in range(3):  # max_attempts=3
            job = scheduler.claim_next_job(session, "worker-a", lease_seconds=60)
            attempts.append(
                session.execute(select(Job.attempt).where(Job.id == job.id)).scalar_one()
            )
            outcomes.append(
                scheduler.release_or_fail(session, job.id, "worker-a", job.ownership,
                                          error=f"boom{i}")
            )
        assert outcomes == ["requeued", "requeued", "failed"]
        assert attempts == [1, 2, 3]
        status = session.execute(
            select(Job.status).where(Job.idempotency_key == f"{prefix}-a")
        ).scalar_one()
        assert status == "failed"
    finally:
        _cleanup(session, prefix)
        session.close()


def test_enqueue_bad_foreign_key_reraised():
    """非幂等键冲突的唯一约束/外键错误必须原样抛出，不能误吞成幂等返回。"""
    factory = get_session_factory()
    session = factory()
    prefix = f"t-sched-{uuid.uuid4().hex[:8]}"
    try:
        with pytest.raises(Exception):
            scheduler.enqueue_job(session, kind="advance_run", payload="{}",
                                  run_id="no-such-run", idempotency_key=f"{prefix}-fk")
    finally:
        _cleanup(session, prefix)
        session.close()
