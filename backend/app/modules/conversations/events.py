"""P05-04 事件信封与 SSE 流：已落库 run_events 是唯一事实源。

- 信封字段与 docs/contracts/runtime.md §3 一致：event_id/sequence/task_id/
  run_id/type/occurred_at/payload——顺序、任务、运行、类型、时间齐备；
- 重连游标 = 任务内 sequence（SSE id 行），服务端补发 sequence > 游标的事件，
  不重复；重要状态先持久化再通知——流只发布已提交的事件行；
- 流在运行进入 waiting_user/终态且事件排空后收线：等待用户即执行槽释放
  （P02-07/08 语义），本轮不再有新事件，客户端接受答案或提交下一轮后
  重新订阅同一运行/新运行。waiting 收线时重发最近的问题事件——重连
  （游标已越过该事件）的客户端据此识别收线，不误报连接中断。
"""

from __future__ import annotations

import json
import time
from collections.abc import Iterator

from sqlalchemy import select

from app.infrastructure.db import session_scope
from app.infrastructure.limits import load_limits
from app.modules.runtime_models import Run, RunEvent

# P10-08：心跳、轮询与事件批量上限统一声明在 infrastructure/limits。
_EVENT_LIMITS = load_limits()[0].event
POLL_INTERVAL_SECONDS = _EVENT_LIMITS.poll_interval_seconds
HEARTBEAT_SECONDS = _EVENT_LIMITS.heartbeat_seconds
BATCH_LIMIT = _EVENT_LIMITS.batch_limit
TERMINAL_STATUSES = ("succeeded", "failed", "cancelled")
# 收尾事件：其后再无本执行阶段的事件，可作为收线依据
CLOSING_EVENT_TYPES = ("run_finished", "error", "task_finished")


def event_envelope(event: RunEvent) -> dict:
    """运行事件 → 契约信封。"""
    return {
        "event_id": event.id,
        "sequence": event.sequence,
        "task_id": event.task_id,
        "run_id": event.run_id,
        "type": event.event_type,
        "occurred_at": (event.occurred_at.isoformat()
                        if event.occurred_at else None),
        "payload": event.payload,
    }


def sse_chunk(envelope: dict) -> str:
    """信封 → SSE 帧：id 行即重连游标（Last-Event-ID）。"""
    data = json.dumps(envelope, ensure_ascii=False, separators=(",", ":"))
    return f"id: {envelope['sequence']}\nevent: {envelope['type']}\ndata: {data}\n\n"


def stream_run_events(run_id: str, *, owner_user_id: str,
                      after: int = 0) -> Iterator[str]:
    """运行事件流：先按游标补发，再轮询新事件直至本轮收线条件。

    收线规则（先持久化再通知的落库顺序决定）：
    - waiting_user：问题事件先于状态落库，状态可见时事件必已排空——排空即收线；
    - 终态：状态提交与收尾事件（run_finished/error）是两个事务，之间存在
      窗口——必须等到收尾事件已下发才收线，否则会漏发最后一个事件。
    """
    # retry 提示 + 首帧立即下发：连接一建立客户端就有字节可读
    yield "retry: 3000\n\n"
    cursor = after
    seen_closing_event = False
    last_beat = time.monotonic()
    while True:
        end_wait = end_terminal = False
        closing_replay = None
        with session_scope() as session:
            run = session.execute(
                select(Run).where(Run.id == run_id)
            ).scalar_one_or_none()
            if run is None or run.owner_user_id != owner_user_id:
                return  # 运行消失或不再归属：收线（入口已先行校验，兜底）
            events = list(session.execute(
                select(RunEvent)
                .where(RunEvent.task_id == run_id,
                       RunEvent.sequence > cursor)
                .order_by(RunEvent.sequence)
                .limit(BATCH_LIMIT)
            ).scalars())
            for event in events:
                envelope = event_envelope(event)
                cursor = envelope["sequence"]
                yield sse_chunk(envelope)
                last_beat = time.monotonic()
                if envelope["type"] in CLOSING_EVENT_TYPES:
                    seen_closing_event = True
            if len(events) < BATCH_LIMIT:  # 本轮已排空
                end_wait = run.status == "waiting_user"
                end_terminal = (run.status in TERMINAL_STATUSES
                                and seen_closing_event)
                if end_wait:
                    # 重连/游标补发场景：本连接可能没经过问题事件（游标已越过），
                    # 客户端无从得知这是收线而非断连。收线前重发最近的问题事件
                    # 作为收线标记——信封带 sequence，客户端按序去重不重复入列。
                    question = session.execute(
                        select(RunEvent)
                        .where(RunEvent.task_id == run_id,
                               RunEvent.event_type == "user_question")
                        .order_by(RunEvent.sequence.desc())
                        .limit(1)
                    ).scalar_one_or_none()
                    if question is not None:
                        closing_replay = event_envelope(question)
        if end_wait or end_terminal:
            if closing_replay is not None:
                yield sse_chunk(closing_replay)
            return
        if time.monotonic() - last_beat >= HEARTBEAT_SECONDS:
            # 具名心跳帧（P10-02/A18）：注释帧对 EventSource 不可见，客户端
            # 无法据此发现连接半开死亡（代理吞掉断连时 onerror 永不触发，
            # 实测页面停在"执行中"直到手动刷新）。具名事件客户端可监听，
            # 帧静默超时即主动放弃死连接重连。不带 id——不进 Last-Event-ID
            # 游标，与领域事件互不干扰。
            yield "event: heartbeat\ndata: {}\n\n"
            last_beat = time.monotonic()
        time.sleep(POLL_INTERVAL_SECONDS)
