"""P02-03 最小运行器：查询 30 号订单 → ask_user 选明细或摘要 → 查询或直接输出。

- 图节点同步执行（Worker 线程模型），工具调用经 `asyncio.run(run_query_database(...))`
  走 P01-04 唯一入口（actor 授权在内编译）；
- 每个节点落 run_steps（run_id+node_id+order_index 唯一，重放更新不重复插入），
  生命周期落 run_events（task 内 sequence 单调递增）；
- ask_user 前先幂等建 UserQuestion（run_id+node_id+sequence_no 唯一），interrupt 载荷
  与问题行对账；resume 后节点整体重放，查回同一问题并把答案写回该行；
- 运行内容快照：Run.inputs 固定入参 + content_hash 锁定流程版本。

对外状态机与事件名与 docs/contracts/runtime.md 一致：
queued→running→waiting_user→running→succeeded；事件 run_started/run_step_updated/
user_question/user_question_resolved/run_finished/error。
"""

from __future__ import annotations

import asyncio
import datetime as dt
import hashlib
import uuid
from typing import TypedDict

from sqlalchemy import select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from langgraph.graph import END, START, StateGraph
from langgraph.types import interrupt

from app.infrastructure.db import get_session_factory

FLOW_VERSION = "minimal-order-flow/v1"
FLOW_CONTENT_HASH = hashlib.sha256(FLOW_VERSION.encode()).hexdigest()

ASK_NODE = "ask-detail"
ASK_QUESTION = "需要订单明细还是摘要？"
ASK_CHOICES = ("details", "summary")


class FlowState(TypedDict, total=False):
    run_id: str
    order_id: int
    actor_user: str
    order: dict | None
    details: list[dict] | None
    choice: str | None
    final: dict | None


# ---------------------------------------------------------------- DB 记录辅助


def _new_session() -> Session:
    return get_session_factory()()


def _next_index(session: Session, run_id: str) -> int:
    from sqlalchemy import func

    from app.modules.runtime_models import RunStep

    cur = session.execute(
        select(func.max(RunStep.order_index)).where(RunStep.run_id == run_id)
    ).scalar_one()
    return (cur or 0) + 1


def record_step(
    run_id: str,
    node_id: str,
    node_type: str,
    status: str,
    *,
    output_summary: str | None = None,
    error: dict | None = None,
) -> None:
    """记录/更新步骤结果。

    绑定规则：同 (run, node) 已有 status=running 的行 → 原地更新（interrupt 后的节点
    重放是同一次执行的延续，不新增行）；否则插入新行（真正的重复执行各占一行）。
    """
    from app.modules.runtime_models import RunStep

    session = _new_session()
    try:
        existing = session.execute(
            select(RunStep).where(
                RunStep.run_id == run_id, RunStep.node_id == node_id,
                RunStep.status == "running")
            .order_by(RunStep.order_index.desc()).limit(1)
        ).scalar_one_or_none()
        if existing is None:
            session.add(RunStep(
                id=uuid.uuid4().hex, run_id=run_id, node_id=node_id, node_type=node_type,
                status=status, order_index=_next_index(session, run_id),
                output_summary=output_summary, error=error,
                started_at=dt.datetime.utcnow(),
                finished_at=dt.datetime.utcnow() if status in ("succeeded", "failed") else None,
            ))
        else:
            session.execute(
                update(RunStep)
                .where(RunStep.id == existing.id)
                .values(status=status, output_summary=output_summary, error=error,
                        finished_at=dt.datetime.utcnow()
                        if status in ("succeeded", "failed") else None)
            )
        session.commit()
    finally:
        session.close()


def emit_event(task_id: str, event_type: str, *, run_id: str | None = None,
               payload: dict | None = None) -> None:
    """追加事件；task 内 sequence 严格递增（唯一约束兜底并发）。"""
    from sqlalchemy import func

    from app.modules.runtime_models import RunEvent

    session = _new_session()
    try:
        for attempt in range(3):
            seq = (session.execute(
                select(func.max(RunEvent.sequence)).where(RunEvent.task_id == task_id)
            ).scalar_one() or 0) + 1
            try:
                session.add(RunEvent(
                    id=uuid.uuid4().hex, task_id=task_id, run_id=run_id,
                    sequence=seq, event_type=event_type, payload=payload,
                ))
                session.commit()
                return
            except IntegrityError:
                session.rollback()  # 并发序号冲突：重算
        raise RuntimeError("emit_event 序号冲突重试耗尽")
    finally:
        session.close()


def event_exists(task_id: str, event_type: str, **match: str) -> bool:
    """同 (task, 类型, 载荷字段值) 的事件是否已存在——崩溃重放的幂等发布守卫。"""
    from sqlalchemy import func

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


def question_id_for(run_id: str, sequence_no: int = 1) -> str:
    return f"{run_id}:{ASK_NODE}:{sequence_no}"


def ensure_question(
    run_id: str, *, owner_user_id: str, sequence_no: int = 1,
) -> tuple[str, bool]:
    """幂等建问题行；返回 (question_id, 新建?)。重放查回同一问题，不生成重复。"""
    from app.modules.runtime_models import UserQuestion

    qid = question_id_for(run_id, sequence_no)
    session = _new_session()
    try:
        try:
            session.add(UserQuestion(
                id=qid, run_id=run_id, node_id=ASK_NODE, sequence_no=sequence_no,
                owner_user_id=owner_user_id, kind="choice",
                question_text=ASK_QUESTION,
                options={"choices": list(ASK_CHOICES)},
                response_schema={"type": "string", "enum": list(ASK_CHOICES)},
                snapshot_hash=FLOW_CONTENT_HASH,
                interrupt_id=f"{ASK_NODE}:{sequence_no}",
                status="open",
            ))
            session.commit()
            return qid, True
        except IntegrityError:
            session.rollback()
            existing = session.execute(
                select(UserQuestion).where(UserQuestion.id == qid)
            ).scalar_one_or_none()
            if existing is None:
                raise
            return qid, False
    finally:
        session.close()


def mark_question_answered(question_id: str, answer_value: str) -> None:
    from app.modules.runtime_models import UserQuestion

    session = _new_session()
    try:
        session.execute(
            update(UserQuestion)
            .where(UserQuestion.id == question_id, UserQuestion.status == "open")
            .values(status="answered", answer={"value": answer_value},
                    answered_at=dt.datetime.utcnow())
        )
        session.commit()
    finally:
        session.close()


def load_question(question_id: str):
    from app.modules.runtime_models import UserQuestion

    session = _new_session()
    try:
        return session.execute(
            select(UserQuestion).where(UserQuestion.id == question_id)
        ).scalar_one_or_none()
    finally:
        session.close()


# ---------------------------------------------------------------- 工具调用


def _query(resource: str, filters: list[dict], fields: list[str], actor_user: str):
    from app.modules.tools.authorization import get_actor_scope
    from app.modules.tools.query_database import (
        QueryDatabaseInput,
        run_query_database,
    )

    result = asyncio.run(run_query_database(
        QueryDatabaseInput(datasource="demo-business", resource=resource,
                           filters=filters, fields=fields),
        actor=get_actor_scope(actor_user),
    ))
    return result


# ---------------------------------------------------------------- 图节点


def load_order(state: FlowState) -> FlowState:
    run_id = state["run_id"]
    record_step(run_id, "load-order", "tool", "running")
    orders = _query("orders", [{"field": "id", "op": "eq", "value": state["order_id"]}],
                    ["id", "customer_id", "order_date"], state["actor_user"])
    if orders.status != "ok" or not orders.data:
        record_step(run_id, "load-order", "tool", "succeeded",
                    output_summary=f"orders status={orders.status} rows=0")
        return {"order": None}
    order = orders.data[0]
    customers = _query("customers", [{"field": "id", "op": "eq", "value": order["customer_id"]}],
                       ["id", "company"], state["actor_user"])
    company = customers.data[0]["company"] if customers.status == "ok" and customers.data else None
    record_step(run_id, "load-order", "tool", "succeeded",
                output_summary=f"order={order['id']} customer_id={order['customer_id']} company={company}")
    return {"order": {**order, "company": company}}


def ask_user(state: FlowState) -> FlowState:
    run_id = state["run_id"]
    record_step(run_id, ASK_NODE, "ask_user", "running")
    qid, created = ensure_question(run_id, owner_user_id=state["actor_user"])
    if created or not event_exists(run_id, "user_question", question_id=qid):
        emit_event(run_id, "user_question", run_id=run_id, payload={
            "question_id": qid, "node_id": ASK_NODE, "question": ASK_QUESTION,
            "options": {"choices": list(ASK_CHOICES)},
        })
    answer = interrupt({"question_id": qid, "question": ASK_QUESTION,
                        "choices": list(ASK_CHOICES)})
    if not isinstance(answer, str) or answer not in ASK_CHOICES:
        record_step(run_id, ASK_NODE, "ask_user", "failed",
                    error={"code": "invalid_answer", "detail": repr(answer)})
        raise ValueError(f"无效的回答: {answer!r}")
    mark_question_answered(qid, answer)
    if not event_exists(run_id, "user_question_resolved", question_id=qid):
        emit_event(run_id, "user_question_resolved", run_id=run_id, payload={
            "question_id": qid, "answer": {"value": answer},
        })
    record_step(run_id, ASK_NODE, "ask_user", "succeeded",
                output_summary=f"answer={answer}")
    return {"choice": answer}


def route_after_ask(state: FlowState) -> str:
    if state.get("order") is None:
        return "build-output"
    if state.get("choice") == "details":
        return "load-details"
    return "build-output"


def load_details(state: FlowState) -> FlowState:
    run_id = state["run_id"]
    record_step(run_id, "load-details", "tool", "running")
    order = state["order"]
    details = _query("order_details",
                     [{"field": "order_id", "op": "eq", "value": order["id"]}],
                     ["product_id", "quantity"], state["actor_user"])
    rows = details.data if details.status == "ok" else []
    product_ids = sorted({row["product_id"] for row in rows})
    names: dict[int, str] = {}
    if product_ids:
        products = _query("products", [{"field": "id", "op": "in", "value": product_ids}],
                          ["id", "product_name"], state["actor_user"])
        if products.status == "ok":
            names = {row["id"]: row["product_name"] for row in products.data}
    items = [{"product": names.get(row["product_id"]), "quantity": row["quantity"]}
             for row in rows]
    record_step(run_id, "load-details", "tool", "succeeded",
                output_summary=f"rows={len(items)}")
    return {"details": items}


def build_output(state: FlowState) -> FlowState:
    run_id = state["run_id"]
    order = state.get("order")
    if order is None:
        final = {"mode": "not_found", "order_id": state["order_id"],
                 "message": "订单不存在或无权查看"}
    elif state.get("choice") == "details":
        items = state.get("details") or []
        final = {
            "mode": "details", "order_id": order["id"], "customer": order.get("company"),
            "order_date": order.get("order_date"),
            "items": [{"product": i["product"], "quantity": int(i["quantity"])} for i in items],
        }
    else:
        final = {
            "mode": "summary", "order_id": order["id"], "customer": order.get("company"),
            "order_date": order.get("order_date"),
        }
    record_step(run_id, "build-output", "output", "succeeded",
                output_summary=f"mode={final['mode']}")
    return {"final": final}


def build_flow(saver):
    g = StateGraph(FlowState)
    g.add_node("load-order", load_order)
    g.add_node("ask-user", ask_user)
    g.add_node("load-details", load_details)
    g.add_node("build-output", build_output)
    g.add_edge(START, "load-order")
    g.add_conditional_edges(
        "load-order",
        lambda s: "ask-user" if s.get("order") is not None else "build-output",
        {"ask-user": "ask-user", "build-output": "build-output"},
    )
    g.add_conditional_edges("ask-user", route_after_ask,
                            {"load-details": "load-details", "build-output": "build-output"})
    g.add_edge("load-details", "build-output")
    g.add_edge("build-output", END)
    return g.compile(checkpointer=saver)


# ---------------------------------------------------------------- 运行器


def _question_payload(qid: str) -> dict:
    return {"question_id": qid, "node_id": ASK_NODE, "question": ASK_QUESTION,
            "options": {"choices": list(ASK_CHOICES)}}


def _thread_config(run_id: str) -> dict:
    return {"configurable": {"thread_id": f"run-{run_id}"}}


def pending_interrupt(app, run_id: str, question_id: str):
    """读取 checkpoint 待恢复项；返回匹配 question 的 interrupt，否则 None。"""
    snapshot = app.get_state(_thread_config(run_id))
    if not snapshot.next:
        return None
    for task in snapshot.tasks:
        for i in (task.interrupts or []):
            payload = getattr(i, "value", None)
            if isinstance(payload, dict) and payload.get("question_id") == question_id:
                return i
    return None


def read_final(saver, run_id: str) -> dict | None:
    """从 checkpoint 读最终输出（图已跑完但 Run 未落库的崩溃窗口对账用）。"""
    app = build_flow(saver)
    snapshot = app.get_state(_thread_config(run_id))
    return (snapshot.values or {}).get("final")


def finalize_run(run_id: str, final: dict) -> None:
    """收敛为 succeeded（幂等：run_finished 只发一次）。"""
    set_run(run_id, status="succeeded", output=final, finished=True)
    if not event_exists(run_id, "run_finished", status="succeeded"):
        emit_event(run_id, "run_finished", run_id=run_id,
                   payload={"status": "succeeded"})


def continue_run(saver, *, run_id: str) -> dict:
    """从 checkpoint 续跑到完成（resume 中途崩溃：答案已消费、图停在中途）。"""
    app = build_flow(saver)
    config = _thread_config(run_id)
    app.invoke(None, config)
    final = (app.get_state(config).values or {}).get("final")
    if final is None:
        raise RuntimeError("续跑未产出 final")
    finalize_run(run_id, final)
    return {"run_id": run_id, "status": "succeeded", "output": final}


def fail_run_with_error(session: Session, run_id: str, *, code: str,
                        payload: dict | None = None) -> None:
    """持锁事务内把运行终态失败并幂等发布 error 事件（不提交，由调用方统一提交）。

    P02-05 invalid_interrupt 与 P03-05 执行上下文复查共用；事件按
    (task, error, code+关键字段) 查重，崩溃重放不重复发布。
    """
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
        ))


def create_run(*, order_id: int, actor_user: str) -> str:
    from app.modules.runtime_models import Run
    from app.modules.tools.authorization import require_actor_scope

    require_actor_scope(actor_user)  # P03-05：新请求入口复查（停用/无授权即拒绝建运行）
    run_id = uuid.uuid4().hex
    session = _new_session()
    try:
        session.add(Run(
            id=run_id, kind="workflow_run", status="queued", mode="formal",
            owner_user_id=actor_user,
            inputs={"flow": FLOW_VERSION, "order_id": order_id, "actor_user": actor_user},
            content_hash=FLOW_CONTENT_HASH,
        ))
        session.commit()
    finally:
        session.close()
    return run_id


def start_run(saver, *, run_id: str) -> dict:
    """执行到 interrupt（waiting_user）或直接完成（订单不可见时）。

    幂等且可崩溃恢复：先按 Run 状态与 checkpoint 实际进度对账——
    - 终态：直接回放结果，不再执行；
    - checkpoint 已停在 ask-user 的 interrupt：收敛 waiting_user，不重复执行图；
    - 图已完成但状态未落库：收敛 succeeded；
    - 问题已被回答（推进权在 resume 任务）：本任务无事可做；
    - 其余（全新执行，或图停在提问前的中途）：从头执行，节点幂等（P02-04）。
    """
    from app.modules.runtime_models import Run, UserQuestion

    app = build_flow(saver)
    qid = question_id_for(run_id)
    session = _new_session()
    try:
        run = session.execute(
            select(Run).where(Run.id == run_id).with_for_update()
        ).scalar_one()
        inputs = run.inputs
        if run.status in ("succeeded", "cancelled", "failed"):
            result = {"run_id": run_id, "status": run.status, "output": run.output,
                      "replayed": True}
            session.commit()
            return result
        if pending_interrupt(app, run_id, qid) is not None:
            session.execute(
                update(Run).where(Run.id == run_id).values(status="waiting_user")
            )
            session.commit()
            return {"run_id": run_id, "status": "waiting_user",
                    "question": _question_payload(qid), "interrupt_count": 1,
                    "recovered": True}
        final = read_final(saver, run_id)
        if final is not None:
            session.commit()
            finalize_run(run_id, final)
            return {"run_id": run_id, "status": "succeeded", "output": final,
                    "recovered": True}
        question = session.execute(
            select(UserQuestion).where(UserQuestion.run_id == run_id)
        ).scalars().first()
        if question is not None and question.status in ("answered", "cancelled"):
            # 答案已形成有效结果：推进权在 resume 任务，本任务不再介入图执行。
            result = {"run_id": run_id, "status": run.status, "noop": True}
            session.commit()
            return result
        # P03-05：新执行前复查执行上下文——账号停用或授权收回即终态失败，
        # 不执行图、不伪造结果（已 waiting 的问题由 accept/resume 侧复查冻结/失败）
        from app.modules.tools.authorization import get_actor_scope

        if get_actor_scope(inputs["actor_user"]) is None:
            fail_run_with_error(session, run_id, code="actor_unavailable")
            session.commit()
            return {"run_id": run_id, "status": "failed",
                    "error": {"code": "actor_unavailable"}}
        session.execute(
            update(Run).where(Run.id == run_id).values(status="running")
        )
        session.commit()
    finally:
        session.close()

    emit_event(run_id, "run_started", run_id=run_id,
               payload={"flow": FLOW_VERSION, "order_id": inputs["order_id"]})
    config = _thread_config(run_id)
    state = FlowState(run_id=run_id, order_id=inputs["order_id"], actor_user=inputs["actor_user"])
    app.invoke(state, config)

    snapshot = app.get_state(config)
    if snapshot.next:  # 停在 ask-user 的 interrupt
        question = load_question(qid)
        interrupts = [i for t in snapshot.tasks for i in (t.interrupts or [])]
        if interrupts and interrupts[0].value.get("question_id") != qid:
            raise RuntimeError("interrupt 载荷与问题行不一致")
        if question is None:
            raise RuntimeError("停在 interrupt 但问题行缺失")
        set_run(run_id, status="waiting_user")
        return {"run_id": run_id, "status": "waiting_user",
                "question": _question_payload(qid),
                "interrupt_count": len(interrupts)}

    # 未提问直接完成（订单不可见 → not_found）
    final = snapshot.values.get("final") or {}
    finalize_run(run_id, final)
    return {"run_id": run_id, "status": "succeeded", "output": final}


def resume_run(saver, *, run_id: str, answer: str) -> dict:
    """提交答案并执行到完成。

    仅 waiting_user 可直接恢复；running 仅在 checkpoint 仍有待恢复 interrupt 时
    合法（恢复执行中途崩溃后的幂等重放，由 execute_resume_job 对账后调用）；
    终态一律拒绝。
    """
    from langgraph.types import Command

    from app.modules.runtime_models import Run

    if answer not in ASK_CHOICES:
        raise ValueError(f"回答必须是 {ASK_CHOICES} 之一")
    session = _new_session()
    try:
        run = session.execute(select(Run).where(Run.id == run_id)).scalar_one()
    finally:
        session.close()
    if run.status == "running":
        app = build_flow(saver)
        if pending_interrupt(app, run_id, question_id_for(run_id)) is None:
            raise RuntimeError("运行状态 running 且无待恢复 interrupt，不可恢复")
    elif run.status != "waiting_user":
        raise RuntimeError(f"运行状态 {run.status} 不可恢复")

    set_run(run_id, status="running")
    app = build_flow(saver)
    config = _thread_config(run_id)
    app.invoke(Command(resume=answer), config)

    final = (app.get_state(config).values or {}).get("final") or {}
    finalize_run(run_id, final)
    return {"run_id": run_id, "status": "succeeded", "output": final}
