"""P02-03 在线验收：最小 LangGraph 全链路（真实 MySQL checkpoint + 真实 DB2Rest 查询）。

场景：
- A 发起 30 号订单查询 → 停在 ask_user（waiting_user），问题行/步骤/事件/checkpoint 齐备；
- 回答 details → 恢复到完成，输出客户 Company AA + Beer×100 / Dried Plums×30；
- 另一运行回答 summary → 不查明细直接输出；
- B 发起 30 号订单 → 不提问直接完成（not_found，授权在工具入口强制）；
- 运行内容快照：Run.inputs + content_hash 固定；步骤与事件可回读。
"""

import pathlib
import sys
import uuid

ROOT = pathlib.Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "backend"))
sys.path.insert(0, str(ROOT / "backend" / "tests"))
import atexit  # noqa: E402

from actor_harness import ensure_actor_pair  # noqa: E402

ID_A, ID_B, _cleanup_actors = ensure_actor_pair("p0203v")
atexit.register(_cleanup_actors)


from sqlalchemy import delete, select  # noqa: E402

from app.infrastructure.checkpointer import build_checkpointer_from_settings  # noqa: E402
from app.infrastructure.db import get_session_factory  # noqa: E402
from app.modules import minimal_flow as flow  # noqa: E402
from app.modules.runtime_models import Run, RunEvent, RunStep, UserQuestion  # noqa: E402

results: list[tuple[str, bool, str]] = []


def record(name: str, ok: bool, detail: str) -> None:
    results.append((name, ok, detail))


def main() -> int:
    saver = build_checkpointer_from_settings()
    factory = get_session_factory()
    run_ids: list[str] = []
    conn = saver.conn if hasattr(saver, "conn") else None

    try:
        # ---------- A：30 号订单 → waiting_user ----------
        rid = flow.create_run(order_id=30, actor_user=ID_A)
        run_ids.append(rid)
        started = flow.start_run(saver, run_id=rid)
        ok = (started["status"] == "waiting_user"
              and started["question"]["question_id"] == flow.question_id_for(rid)
              and started["question"]["question"] == "需要订单明细还是摘要？"
              and started["interrupt_count"] == 1)
        record("flow:a_order30_waits_with_question", ok,
               f"status={started['status']} interrupts={started.get('interrupt_count')}")

        session = factory()
        try:
            run = session.execute(select(Run).where(Run.id == rid)).scalar_one()
            record("flow:run_row_waiting_user_snapshot",
                   run.status == "waiting_user" and run.content_hash == flow.FLOW_CONTENT_HASH
                   and run.inputs == {"flow": flow.FLOW_VERSION, "order_id": 30,
                                      "actor_user": ID_A},
                   f"status={run.status} content_hash={'ok' if run.content_hash == flow.FLOW_CONTENT_HASH else 'mismatch'}")

            question = session.execute(
                select(UserQuestion).where(UserQuestion.id == flow.question_id_for(rid))
            ).scalar_one()
            record("flow:question_row_open",
                   question.status == "open" and question.owner_user_id == ID_A
                   and question.node_id == flow.ASK_NODE and question.sequence_no == 1,
                   f"status={question.status} node={question.node_id}")

            steps = session.execute(
                select(RunStep.node_id, RunStep.status).where(RunStep.run_id == rid)
                .order_by(RunStep.order_index)
            ).all()
            record("flow:steps_recorded",
                   [s[0] for s in steps] == ["load-order", "ask-detail"]
                   and all(s[1] == "succeeded" for s in steps if s[0] == "load-order"),
                   f"steps={[(s[0], s[1]) for s in steps]}")

            events = session.execute(
                select(RunEvent.event_type).where(RunEvent.task_id == rid)
                .order_by(RunEvent.sequence)
            ).scalars().all()
            record("flow:events_recorded",
                   events == ["run_started", "user_question"],
                   f"events={events}")
        finally:
            session.close()

        # checkpoint 已持久化（跨进程可恢复在 P02-01 已证，此处验证存在性）
        with conn.cursor() as cur:
            cur.execute("SELECT COUNT(*) FROM checkpoints WHERE thread_id = %s", (f"run-{rid}",))
            ck_rows = cur.fetchone()[0]
        record("flow:checkpoint_persisted", ck_rows >= 1, f"rows={ck_rows}")

        # ---------- A：回答 details → 完成 ----------
        done = flow.resume_run(saver, run_id=rid, answer="details")
        items = {i["product"]: i["quantity"] for i in done["output"].get("items", [])}
        ok = (done["status"] == "succeeded"
              and done["output"]["mode"] == "details"
              and done["output"]["customer"] == "Company AA"
              and items.get("Northwind Traders Beer") == 100
              and items.get("Northwind Traders Dried Plums") == 30)
        record("flow:details_answer_completes", ok, f"customer={done['output'].get('customer')} items={items}")

        session = factory()
        try:
            run = session.execute(select(Run).where(Run.id == rid)).scalar_one()
            question = session.execute(
                select(UserQuestion).where(UserQuestion.id == flow.question_id_for(rid))
            ).scalar_one()
            steps = session.execute(
                select(RunStep.node_id).where(RunStep.run_id == rid).order_by(RunStep.order_index)
            ).scalars().all()
            events = session.execute(
                select(RunEvent.event_type).where(RunEvent.task_id == rid)
                .order_by(RunEvent.sequence)
            ).scalars().all()
            record("flow:final_state_recorded",
                   run.status == "succeeded" and run.finished_at is not None
                   and question.status == "answered" and question.answer == {"value": "details"}
                   and steps == ["load-order", "ask-detail", "load-details", "build-output"]
                   and events == ["run_started", "user_question", "user_question_resolved",
                                  "run_finished"],
                   f"status={run.status} q={question.status} steps={steps} events={events}")
        finally:
            session.close()

        # ---------- A：summary 模式不查明细 ----------
        rid2 = flow.create_run(order_id=30, actor_user=ID_A)
        run_ids.append(rid2)
        flow.start_run(saver, run_id=rid2)
        done2 = flow.resume_run(saver, run_id=rid2, answer="summary")
        session = factory()
        try:
            steps2 = session.execute(
                select(RunStep.node_id).where(RunStep.run_id == rid2).order_by(RunStep.order_index)
            ).scalars().all()
        finally:
            session.close()
        record("flow:summary_skips_details",
               done2["status"] == "succeeded" and done2["output"]["mode"] == "summary"
               and done2["output"]["customer"] == "Company AA"
               and "load-details" not in steps2,
               f"mode={done2['output'].get('mode')} steps={steps2}")

        # ---------- B：30 号订单 → 授权在工具入口拦截 → not_found ----------
        rid3 = flow.create_run(order_id=30, actor_user=ID_B)
        run_ids.append(rid3)
        done3 = flow.start_run(saver, run_id=rid3)
        record("flow:b_order30_not_found_no_question",
               done3["status"] == "succeeded" and done3["output"].get("mode") == "not_found",
               f"status={done3['status']} output={done3['output'].get('mode')}")
        session = factory()
        try:
            qcount = len(session.execute(
                select(UserQuestion.id).where(UserQuestion.run_id == rid3)
            ).scalars().all())
        finally:
            session.close()
        record("flow:b_no_question_created", qcount == 0, f"questions={qcount}")

        # ---------- 无效回答被拒（P02-06 展开竞态，此处校验入口） ----------
        rid4 = flow.create_run(order_id=30, actor_user=ID_A)
        run_ids.append(rid4)
        flow.start_run(saver, run_id=rid4)
        try:
            flow.resume_run(saver, run_id=rid4, answer="everything")
            record("flow:invalid_answer_rejected", False, "未拒绝")
        except ValueError:
            record("flow:invalid_answer_rejected", True, "ValueError")
        # 状态仍是 waiting_user（可重新回答）
        session = factory()
        try:
            status = session.execute(select(Run.status).where(Run.id == rid4)).scalar_one()
        finally:
            session.close()
        record("flow:invalid_answer_keeps_waiting", status == "waiting_user", f"status={status}")
    finally:
        # 清理本次运行的 DB 行与 checkpoint
        session = factory()
        try:
            for rid in run_ids:
                session.execute(delete(RunStep).where(RunStep.run_id == rid))
                session.execute(delete(RunEvent).where(RunEvent.task_id == rid))
                session.execute(delete(UserQuestion).where(UserQuestion.run_id == rid))
                session.execute(delete(Run).where(Run.id == rid))
            session.commit()
        finally:
            session.close()
        for rid in run_ids:
            saver.delete_thread(f"run-{rid}")
        if conn is not None:
            conn.close()

    passed = sum(1 for _, ok, _ in results if ok)
    total = len(results)
    print(f"\nRESULT: {'PASS' if passed == total else 'FAIL'} {passed}/{total}")
    for name, ok, detail in results:
        print(f"  {'PASS' if ok else 'FAIL'}  {name}  [{detail}]")
    return 0 if passed == total else 1


if __name__ == "__main__":
    raise SystemExit(main())
