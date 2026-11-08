"""P02-02 MySQL 任务队列：领取、租约、续租、失效接管与所有权条件写入。

规则（与 jobs_models 的调度约定一致）：
- 领取原子性：`SELECT ... FOR UPDATE SKIP LOCKED` 选中候选后按原条件 UPDATE，
  同一任务不会被两个 Worker 同时持有；
- 所有权：每次领取 ownership+1；持有者的一切状态写入（续租/完成/失败/重排队）
  都带 `claimed_by + ownership` 条件，租约失效被接管后旧 Worker 的写入 rowcount=0，
  不能覆盖新 Worker 状态；
- 时间基准：租约比较与过期时间一律用数据库服务器时间，避免应用时钟偏差
  （R2.5 起按方言取等价表达式：MySQL NOW()/DATE_ADD 语义不变；SQLite 用
  CURRENT_TIMESTAMP/datetime('now') 同钟同格式，仅服务离线测试环境）；
- 幂等入队：同 idempotency_key 重复创建返回既有任务，不产生第二条。
"""

from __future__ import annotations

import uuid

from sqlalchemy import and_, func, or_, select, text, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.modules.jobs_models import Job

CLAIMABLE = or_(
    Job.status == "queued",
    and_(Job.status == "running", Job.lease_expires_at <= func.now()),
)


def _lease_expr(session: Session, lease_seconds: int):
    """数据库时钟 + 租约秒数的方言等价表达式（两边同用服务器时钟）。

    MySQL：DATE_ADD(NOW(), INTERVAL n SECOND)——生产行为逐字节不变；
    SQLite：datetime('now', '+n seconds') 返回与 CURRENT_TIMESTAMP 同格式
    的 UTC 字符串，比较语义一致。
    """
    seconds = int(lease_seconds)
    if session.get_bind().dialect.name == "mysql":
        return text(f"DATE_ADD(NOW(), INTERVAL {seconds} SECOND)")
    return text(f"datetime('now', '+{seconds} seconds')")


def _holder(job_id: str, worker_id: str, ownership: int):
    """持有者写入条件：身份 + 所有权 + 仍在运行态。"""
    return and_(
        Job.id == job_id,
        Job.claimed_by == worker_id,
        Job.ownership == ownership,
        Job.status == "running",
    )


def enqueue_job_in_tx(
    session: Session,
    *,
    kind: str,
    payload: str,
    run_id: str | None = None,
    task_id: str | None = None,
    idempotency_key: str | None = None,
) -> Job:
    """入队但不提交：供调用方把入队与其他写放进同一应用事务（P02-05 答案接受）。"""
    job = Job(
        id=uuid.uuid4().hex,
        kind=kind,
        payload=payload,
        run_id=run_id,
        task_id=task_id,
        idempotency_key=idempotency_key,
        status="queued",
    )
    session.add(job)
    session.flush()
    return job


def enqueue_job(
    session: Session,
    *,
    kind: str,
    payload: str,
    run_id: str | None = None,
    task_id: str | None = None,
    idempotency_key: str | None = None,
) -> Job:
    """入队；同幂等键返回既有任务。"""
    from sqlalchemy import select as _select

    job = Job(
        id=uuid.uuid4().hex,
        kind=kind,
        payload=payload,
        run_id=run_id,
        task_id=task_id,
        idempotency_key=idempotency_key,
        status="queued",
    )
    session.add(job)
    try:
        session.commit()
    except IntegrityError as exc:
        session.rollback()
        text_repr = str(exc.orig)
        if idempotency_key is None or "Duplicate entry" not in text_repr:
            raise
        existing = session.execute(
            _select(Job).where(Job.idempotency_key == idempotency_key)
        ).scalar_one()
        return existing
    session.refresh(job)
    return job


def claim_next_job(session: Session, worker_id: str, *, lease_seconds: int = 60) -> Job | None:
    """领取下一个可执行任务（FIFO；含租约过期的 running 任务=失效接管）。

    返回 None 表示当前无可领取任务。接管时 ownership+1，旧持有者随即失去写入资格。
    行锁 + SKIP LOCKED 保证并发领取不会拿到同一行；锁内再按领取条件核一次后翻转持有权。
    """
    locked = session.execute(
        select(Job.id)
        .where(CLAIMABLE)
        .order_by(Job.created_at, Job.id)
        .limit(1)
        .with_for_update(skip_locked=True)
    ).scalar_one_or_none()
    if locked is None:
        session.rollback()
        return None
    res = session.execute(
        update(Job)
        .where(CLAIMABLE, Job.id == locked)
        .values(
            status="running",
            claimed_by=worker_id,
            ownership=Job.ownership + 1,
            lease_expires_at=_lease_expr(session, lease_seconds),
            attempt=Job.attempt + 1,
        )
    )
    if res.rowcount != 1:
        session.rollback()
        return None
    session.commit()
    return session.get(Job, locked)


def renew_lease(
    session: Session, job_id: str, worker_id: str, ownership: int, *, lease_seconds: int = 60
) -> bool:
    """续租；仅当前持有者成功。失败=已被接管或已结束。"""
    res = session.execute(
        update(Job)
        .where(_holder(job_id, worker_id, ownership))
        .values(lease_expires_at=_lease_expr(session, lease_seconds))
    )
    session.commit()
    return res.rowcount == 1


def complete_job(session: Session, job_id: str, worker_id: str, ownership: int) -> bool:
    """标记成功并释放租约；非当前持有者写入被拒。"""
    res = session.execute(
        update(Job)
        .where(_holder(job_id, worker_id, ownership))
        .values(status="succeeded", lease_expires_at=None)
    )
    session.commit()
    return res.rowcount == 1


def fail_job(
    session: Session, job_id: str, worker_id: str, ownership: int, *, error: str
) -> bool:
    """标记失败并释放租约；非当前持有者写入被拒。"""
    res = session.execute(
        update(Job)
        .where(_holder(job_id, worker_id, ownership))
        .values(status="failed", lease_expires_at=None, last_error=error[:2000])
    )
    session.commit()
    return res.rowcount == 1


def release_or_fail(
    session: Session, job_id: str, worker_id: str, ownership: int, *, error: str
) -> str:
    """失败处置：attempt 未达上限回队列（可被重新领取），否则终态 failed。

    返回 "requeued" / "failed" / "lost"（lost=已非持有者）。
    """
    job = session.get(Job, job_id)
    if job is None:
        return "lost"
    requeue = job.attempt < job.max_attempts
    values = {"last_error": error[:2000], "lease_expires_at": None}
    if requeue:
        values.update(status="queued", claimed_by=None)
    else:
        values.update(status="failed")
    res = session.execute(
        update(Job).where(_holder(job_id, worker_id, ownership)).values(**values)
    )
    session.commit()
    if res.rowcount != 1:
        return "lost"
    return "requeued" if requeue else "failed"
