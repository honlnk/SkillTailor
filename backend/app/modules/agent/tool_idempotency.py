"""F3/问题 13 + R2.2：写工具调用结果记录——重放复用与参数冲突关闭式拒绝。

同批 interrupt（ask_user / 子运行等待）会整节点重放 tools 批次（langgraph
节点重放语义），批内位于 interrupt 之前的写工具被再次执行。旧实现忽略
调用标识：删除重放报 not_found、存修订重放报「没有可保存的草稿」、安装
重放被「已安装」拒绝（第二次错误冒充首次结果）、续传重放产生重复共享
版本（真重复业务写）。

本模块以（父运行, 工具调用 ID）唯一的结果记录收敛：

- 业务副作用与结果记录同一事务提交（`business(session)` 抛异常则两者
  一起回滚，失败不落记录，重放可再执行）；
- 重放按记录查回：参数哈希一致返回首次结果；不一致关闭式冲突
  （ToolCallConflict + tool_call_conflict 审计事件，事件按调用去重）；
- 数据库唯一约束 (run_id, call_id) 是最终防线：并发同调用同时提交时，
  后提交方整体回滚（业务写一并撤销）后读取并复用先提交方结果；
- 首次执行/复用状态由同一幂等结果（RecordedWriteOutcome.replayed）可靠
  传回（R2.2）：调用方不得再独立预查「是否已有记录」来决定额度消耗或
  成果事件——预查与提交之间存在竞态，双 Worker 会各自得出「首次」结论；
- 只读工具不入本表（调用方自行判断），允许重复执行。
"""

from __future__ import annotations

import datetime as dt
import hashlib
import json
import uuid
from collections.abc import Callable
from dataclasses import dataclass

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.infrastructure.db import get_session_factory


class ToolCallConflict(Exception):
    """同一调用标识携带了与首次执行不同的参数——关闭式拒绝重放。"""


@dataclass(frozen=True)
class RecordedWriteOutcome:
    """一次写工具调用的幂等结果（R2.2）。

    result：业务结果字典（首次执行返回业务写结果，复用返回已提交结果）；
    replayed：True=复用已提交的首次结果（本调用未执行任何业务写、未消耗
    额度、不发成果事件）；False=本次为首次执行。与结果来自同一次读取/
    同一事务，并发输家经唯一约束回滚后也会拿到 replayed=True。
    """

    result: dict
    replayed: bool


def canonical_arguments_hash(arguments: str) -> str:
    """规范化参数哈希：解析 JSON 后 sort_keys 序列化再 sha256。

    参数只落哈希不落原文（save_draft 的完整文件内容等不入第二份存储）；
    非法 JSON 按原文哈希（执行器在进入本模块前已完成解析，此处只是兜底）。
    """
    try:
        canonical = json.dumps(json.loads(arguments or "{}"), sort_keys=True,
                               ensure_ascii=False, separators=(",", ":"))
    except (json.JSONDecodeError, TypeError):
        canonical = arguments or ""
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def _find_record(session: Session, run_id: str, call_id: str):
    from app.modules.runtime_models import ToolCallResult

    return session.execute(
        select(ToolCallResult).where(ToolCallResult.run_id == run_id,
                                     ToolCallResult.call_id == call_id)
    ).scalar_one_or_none()


def _reuse(existing, run_id: str, tool_name: str, call_id: str,
           digest: str) -> dict:
    """参数哈希一致复用首次结果；不一致关闭式冲突并留审计事件。"""
    if existing.arguments_hash != digest:
        _audit_conflict(run_id, tool_name, call_id,
                        existing.arguments_hash, digest)
        raise ToolCallConflict(
            f"工具调用 {call_id} 已用不同参数执行过，拒绝重放")
    return dict(existing.result or {})


def reuse_recorded_result(run_id: str, tool_name: str, arguments: str,
                          call_id: str) -> dict | None:
    """重放快路径（R2.1）：已有首次结果则校验参数哈希后返回，无记录返回 None。

    供「先做昂贵或有冲突敏感预检」的执行器在预检之前调用——首次已提交的
    结果必须先于预检返回，否则「新建共享成功→崩溃→接管重放」会被重放时
    的同名唯一冲突挡住，首次成功永远回不去。并发首次执行的最终收敛仍由
    execute_recorded_write 的唯一约束兜底，这里只是加速重放、不改语义。
    """
    if not call_id:
        return None
    digest = canonical_arguments_hash(arguments)
    session = get_session_factory()()
    try:
        existing = _find_record(session, run_id, call_id)
        if existing is None:
            return None
        return _reuse(existing, run_id, tool_name, call_id, digest)
    finally:
        session.rollback()
        session.close()


def _audit_conflict(run_id: str, tool_name: str, call_id: str,
                    stored_hash: str, replayed_hash: str) -> None:
    """参数冲突审计：同一调用只留一条（事件按调用标识去重）。"""
    from app.modules.runtime.records import emit_event

    emit_event(run_id, "tool_call_conflict", run_id=run_id, payload={
        "tool": tool_name, "call_id": call_id,
        "stored_hash": stored_hash, "replayed_hash": replayed_hash,
    }, dedup_key=f"tool_call_conflict:{call_id}")


def execute_recorded_write(
    run_id: str, tool_name: str, arguments: str, call_id: str,
    business: Callable[[Session], dict],
) -> RecordedWriteOutcome:
    """执行一次写工具调用；副作用与结果记录同一事务提交。

    business：在传入会话上执行业务写并返回结果字典（抛异常=调用失败，
    整体回滚不留记录）。重放语义见模块说明；唯一约束冲突的并发双方由
    先提交者获胜，后到者复用其结果（replayed=True）。额度守卫等"只在
    真实执行时消耗"的逻辑应放进 business——重放不会调用它（R2.2）。
    """
    from app.modules.runtime_models import ToolCallResult

    if not call_id:
        # 模型未给调用标识（合成 id 由循环层兜底生成，这里只是防御）：
        # 无法按调用幂等，退化为直接执行（不记录，与旧实现等价）
        session = get_session_factory()()
        try:
            result = business(session)
            session.commit()
            return RecordedWriteOutcome(result, False)
        finally:
            session.close()

    digest = canonical_arguments_hash(arguments)

    session = get_session_factory()()
    try:
        existing = _find_record(session, run_id, call_id)
        if existing is not None:
            session.rollback()  # 只读判定：释放快照再进入写事务
            return RecordedWriteOutcome(
                _reuse(existing, run_id, tool_name, call_id, digest), True)
        result = business(session)
        session.add(ToolCallResult(
            id=uuid.uuid4().hex, run_id=run_id, call_id=call_id,
            tool_name=tool_name, arguments_hash=digest, result=result,
            completed_at=dt.datetime.utcnow(),
        ))
        session.commit()
        return RecordedWriteOutcome(result, False)
    except IntegrityError:
        # 并发同调用先提交（唯一约束兜底）：本方业务写已随回滚撤销，
        # 重新读取先提交方记录——参数一致复用其结果（replayed=True），
        # 不一致关闭式冲突
        session.rollback()
        existing = _find_record(session, run_id, call_id)
        if existing is not None:
            return RecordedWriteOutcome(
                _reuse(existing, run_id, tool_name, call_id, digest), True)
        raise
    finally:
        session.close()
