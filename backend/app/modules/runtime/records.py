"""运行/事件的通用落库辅助（P05-03 起与 minimal_flow 共用）。

- `emit_event`：task 内 sequence 严格递增（唯一约束兜底并发重试）；
- `event_exists`：按 (task, 类型, 载荷字段) 查重——崩溃重放的幂等发布守卫；
- `set_run` / `fail_run_with_error`：运行状态与 error 事件的成对写入，
  重要状态先持久化再通知（对外推送一律以已落库事件为源）。
"""

from __future__ import annotations

import datetime as dt
import uuid

from sqlalchemy import func, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.infrastructure.db import get_session_factory


def _new_session() -> Session:
    return get_session_factory()()


def emit_event(task_id: str, event_type: str, *, run_id: str | None = None,
               payload: dict | None = None,
               dedup_key: str | None = None) -> None:
    """追加事件；task 内 sequence 严格递增（唯一约束兜底并发）。

    F3/问题 6：dedup_key 是应用级去重键（完成事件=终态类型），数据库唯一
    约束 (task_id, event_type, dedup_key) 是最终防线。唯一冲突时读取并
    复用已提交的同键事件（直接返回，不换序号重插）；无键事件仍按序号
    冲突重试各占其位——先查后写从来不是并发保护，约束才是。
    """
    from app.modules.runtime_models import RunEvent

    session = _new_session()
    try:
        for _attempt in range(3):
            seq = (session.execute(
                select(func.max(RunEvent.sequence)).where(RunEvent.task_id == task_id)
            ).scalar_one() or 0) + 1
            try:
                session.add(RunEvent(
                    id=uuid.uuid4().hex, task_id=task_id, run_id=run_id,
                    sequence=seq, event_type=event_type, payload=payload,
                    dedup_key=dedup_key,
                ))
                session.commit()
                return
            except IntegrityError:
                session.rollback()  # 回滚开启新快照：能看到并发方已提交的行
                if (dedup_key is not None and session.execute(
                        select(RunEvent.id).where(
                            RunEvent.task_id == task_id,
                            RunEvent.event_type == event_type,
                            RunEvent.dedup_key == dedup_key)
                        ).scalar() is not None):
                    return  # 同键事件已提交：读取并复用，不再插入
        raise RuntimeError("emit_event 序号冲突重试耗尽")
    finally:
        session.close()


def event_exists(task_id: str, event_type: str, **match: str) -> bool:
    """同 (task, 类型, 载荷字段值) 的事件是否已存在——崩溃重放的幂等发布守卫。"""
    from app.modules.runtime_models import RunEvent

    session = _new_session()
    try:
        conditions = [RunEvent.task_id == task_id, RunEvent.event_type == event_type]
        for key, value in match.items():
            conditions.append(
                func.json_unquote(func.json_extract(RunEvent.payload, f"$.{key}"))
                == str(value)
            )
        found = session.execute(
            select(func.count()).select_from(RunEvent).where(*conditions)
        ).scalar_one()
        return found > 0
    finally:
        session.close()


def set_run(run_id: str, *, status: str | None = None, output: dict | None = None,
            error: dict | None = None, finished: bool = False) -> None:
    from app.modules.runtime_models import Run

    values: dict = {}
    if status is not None:
        values["status"] = status
    if output is not None:
        values["output"] = output
    if error is not None:
        values["error"] = error
    if finished:
        values["finished_at"] = dt.datetime.utcnow()
    session = _new_session()
    try:
        session.execute(update(Run).where(Run.id == run_id).values(**values))
        session.commit()
    finally:
        session.close()


def fail_run_with_error(session: Session, run_id: str, *, code: str,
                        payload: dict | None = None) -> None:
    """持锁事务内把运行终态失败并幂等发布 error 事件（不提交，由调用方统一提交）。"""
    from app.modules.runtime_models import Run, RunEvent

    body = {"code": code, **(payload or {})}
    seq = (session.execute(
        select(RunEvent.sequence).where(RunEvent.task_id == run_id)
        .order_by(RunEvent.sequence.desc()).limit(1)
    ).scalar() or 0) + 1
    session.execute(
        Run.__table__.update().where(Run.id == run_id).values(
            status="failed", error=body, finished_at=dt.datetime.utcnow())
    )
    if not event_exists(run_id, "error", **body):
        session.add(RunEvent(
            id=uuid.uuid4().hex, task_id=run_id, run_id=run_id,
            sequence=seq, event_type="error", payload=body,
            dedup_key=code,  # F3/问题 6：失败终态事件按错误码幂等（约束兜底）
        ))
