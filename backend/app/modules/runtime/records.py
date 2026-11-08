"""运行/事件的通用落库辅助（P05-03 起与 minimal_flow 共用）。

- `emit_event`：task 内 sequence 严格递增（唯一约束兜底并发重试）；
- `event_exists`：按 (task, 类型, 载荷字段) 查重——崩溃重放的幂等发布守卫；
- `set_run` / `fail_run_with_error`：运行状态与 error 事件的成对写入，
  重要状态先持久化再通知（对外推送一律以已落库事件为源）；
- `question_action_summary`：确认动作的安全摘要（F4/R-01）——动作名、
  绑定参数与内容哈希，三个暴露面（快照/详情/事件）共用同一结构。
"""

from __future__ import annotations

import datetime as dt
import hashlib
import json
import uuid

from sqlalchemy import func, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.infrastructure.db import get_session_factory


def _new_session() -> Session:
    return get_session_factory()()


def question_action_summary(action: dict | None) -> dict | None:
    """确认动作的安全摘要：{name, params, content_hash}（F4/R-01）。

    content_hash 绑定动作名与绑定后参数——用户核对的就是将要执行的；
    执行侧以问题行快照为准，界面摘要与执行内容用同一哈希对账。
    """
    if not action:
        return None
    name = action.get("name")
    params = action.get("params") or {}
    digest = hashlib.sha256(json.dumps(
        {"name": name, "params": params}, sort_keys=True,
        ensure_ascii=False).encode("utf-8")).hexdigest()
    return {"name": name, "params": params, "content_hash": digest}


NO_ANSWER = object()  # 哨兵：问题行无答案（未问 / 未答 / 已取消）


def question_row_answer(question_id: str | None):
    """读问题行的答案值；无答案（未问/未答/已取消）返回 NO_ANSWER。

    F4/同批多 interrupt 修复：langgraph 的恢复值按 interrupt 调用序匹配，
    恢复入口先 update_state（段时钟重置，P05-07）会重置任务 scratchpad，
    历史轮次已消费的恢复值随之丢失、后续轮次的值错位送到批内第一个
    interrupt 调用点——同批两次及以上 interrupt 的运行会错答案甚至死锁。
    因此 agent 工具等待用户输入一律以问题行为事实源（DB 驱动），
    interrupt 只作暂停信号，返回值不参与答案判定。
    """
    if not question_id:
        return NO_ANSWER
    from app.modules.runtime_models import UserQuestion

    session = _new_session()
    try:
        row = session.get(UserQuestion, question_id)
        if row is not None and row.status == "answered":
            value = (row.answer or {}).get("value")
            if value is not None:
                return value
        return NO_ANSWER
    finally:
        session.close()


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
    """同 (task, 类型, 载荷字段值) 的事件是否已存在——崩溃重放的幂等发布守卫。

    载荷字段提取按方言取等价表达式：MySQL 的 JSON_EXTRACT 对字符串返回
    带引号 JSON，需 JSON_UNQUOTE；SQLite 的 json_extract 对字符串标量本就
    返回未引号文本（R2.5 起支持离线测试环境，MySQL 语义不变）。
    """
    from app.modules.runtime_models import RunEvent

    session = _new_session()
    try:
        mysql = session.get_bind().dialect.name == "mysql"
        conditions = [RunEvent.task_id == task_id, RunEvent.event_type == event_type]
        for key, value in match.items():
            extracted = func.json_extract(RunEvent.payload, f"$.{key}")
            if mysql:
                extracted = func.json_unquote(extracted)
            conditions.append(extracted == str(value))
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
