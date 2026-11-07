"""P02-05 在线验收：同一事务接受答案+恢复任务、窗口重试不重复推进、有效 interrupt 才可恢复。

- accept_answer：问题 answered 与 resume_run 任务同事务落库（一次提交后两者同时可见），
  幂等键 resume:{question_id}；同答案重复提交=幂等成功（不产生第二个任务）；
  不同答案=冲突拒绝；他人问题/非 waiting_user 运行/非法答案=拒绝；
- Worker 执行恢复任务：claim → execute → 完成（Company AA 明细）；
- 窗口重试：执行已把 Run 推进到 succeeded 但任务未 complete（模拟崩溃）→ 任务重排队
  再领取执行 → already_done，不重复推进；
- fail-closed：答案已接受但 checkpoint 丢失 → execute 判 invalid_interrupt，
  Run 置 failed（error.invalid_interrupt）+ error 事件，任务终态失败，不伪造成功。
"""

import pathlib
import sys

ROOT = pathlib.Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / "backend"))
sys.path.insert(0, str(ROOT / "backend" / "tests"))
import atexit  # noqa: E402

from actor_harness import ensure_actor_pair  # noqa: E402

ID_A, ID_B, _cleanup_actors = ensure_actor_pair("p0205v")
atexit.register(_cleanup_actors)


from sqlalchemy import delete, select  # noqa: E402

from app.infrastructure.checkpointer import build_checkpointer_from_settings  # noqa: E402
from app.infrastructure.db import get_session_factory  # noqa: E402
from app.modules import minimal_flow as flow  # noqa: E402
from app.modules.answers import (  # noqa: E402
    AnswerConflict,
    AnswerRejected,
    accept_answer,
    execute_resume_job,
)
from app.modules.jobs_models import Job  # noqa: E402
from app.modules.runtime_models import Run, RunEvent, RunStep, UserQuestion  # noqa: E402
from app.modules import scheduler  # noqa: E402

results: list[tuple[str, bool, str]] = []


def record(name: str, ok: bool, detail: str) -> None:
    results.append((name, ok, detail))


def main() -> int:
    saver = build_checkpointer_from_settings()
    factory = get_session_factory()
    run_ids: list[str] = []
    try:
        session = factory()

        # ---------- 正常窗口：接受 → Worker 执行 ----------
        rid = flow.create_run(order_id=30, actor_user=ID_A)
        run_ids.append(rid)
        flow.start_run(saver, run_id=rid)
        qid = flow.question_id_for(rid)

        accepted = accept_answer(session, run_id=rid, question_id=qid,
                                 owner_user_id=ID_A, answer="details")
        jobs = session.execute(
            select(Job).where(Job.run_id == rid)
        ).scalars().all()
        record("accept:answer_and_job_same_commit",
               accepted["status"] == "accepted" and len(jobs) == 1
               and jobs[0].kind == "resume_run" and jobs[0].status == "queued"
               and jobs[0].idempotency_key == f"resume:{qid}",
               f"status={accepted['status']} jobs={len(jobs)}")

        q = session.execute(select(UserQuestion).where(UserQuestion.id == qid)).scalar_one()
        record("accept:question_answered", q.status == "answered" and q.answer == {"value": "details"},
               f"status={q.status}")

        # ---------- 重复/冲突/越权/非法 ----------
        dup = accept_answer(session, run_id=rid, question_id=qid,
                            owner_user_id=ID_A, answer="details")
        jobs = session.execute(select(Job).where(Job.run_id == rid)).scalars().all()
        record("accept:duplicate_idempotent",
               dup["status"] == "duplicate" and len(jobs) == 1,
               f"status={dup['status']} jobs={len(jobs)}")
        try:
            accept_answer(session, run_id=rid, question_id=qid,
                          owner_user_id=ID_A, answer="summary")
            record("accept:conflict_rejected", False, "未拒绝")
        except AnswerConflict:
            record("accept:conflict_rejected", True, "AnswerConflict")
        try:
            accept_answer(session, run_id=rid, question_id=qid,
                          owner_user_id=ID_B, answer="summary")
            record("accept:foreign_owner_rejected", False, "未拒绝")
        except AnswerRejected:
            record("accept:foreign_owner_rejected", True, "AnswerRejected")

        rid_queued = flow.create_run(order_id=30, actor_user=ID_A)
        run_ids.append(rid_queued)
        try:
            accept_answer(session, run_id=rid_queued, question_id=qid,
                          owner_user_id=ID_A, answer="summary")
            record("accept:non_waiting_run_rejected", False, "未拒绝")
        except AnswerRejected:
            record("accept:non_waiting_run_rejected", True, "AnswerRejected")

        # ---------- Worker 执行恢复任务 ----------
        job = scheduler.claim_next_job(session, "worker-1", lease_seconds=120)
        outcome = execute_resume_job(saver, session, job)
        session.commit()  # 结束当前快照：Run 行由 runner 的独立会话更新
        run = session.execute(select(Run).where(Run.id == rid)).scalar_one()
        items = {i["product"]: i["quantity"] for i in (run.output or {}).get("items", [])}
        record("worker:resume_executes_to_success",
               outcome == "executed" and run.status == "succeeded"
               and run.output.get("customer") == "Company AA"
               and items.get("Northwind Traders Beer") == 100
               and items.get("Northwind Traders Dried Plums") == 30,
               f"outcome={outcome} status={run.status} items={items}")
        record("worker:job_completed",
               scheduler.complete_job(session, job.id, "worker-1", job.ownership),
               "complete ok")

        # ---------- 窗口重试：运行已成功但任务未 complete（模拟崩溃）----------
        rid2 = flow.create_run(order_id=30, actor_user=ID_A)
        run_ids.append(rid2)
        flow.start_run(saver, run_id=rid2)
        qid2 = flow.question_id_for(rid2)
        accept_answer(session, run_id=rid2, question_id=qid2,
                      owner_user_id=ID_A, answer="summary")
        job2 = scheduler.claim_next_job(session, "worker-1", lease_seconds=120)
        out2 = execute_resume_job(saver, session, job2)  # 运行推进到 succeeded
        # 崩溃：不 complete，直接失败处置（attempt=1 < 3 → 重排队）
        requeued = scheduler.release_or_fail(session, job2.id, "worker-1", job2.ownership,
                                             error="crash after resume")
        job2b = scheduler.claim_next_job(session, "worker-2", lease_seconds=120)
        out2b = execute_resume_job(saver, session, job2b)
        run2 = session.execute(select(Run).where(Run.id == rid2)).scalar_one()
        finished_events = session.execute(
            select(RunEvent.sequence).where(RunEvent.task_id == rid2,
                                            RunEvent.event_type == "run_finished")
        ).scalars().all()
        record("retry:already_done_no_double_advance",
               out2 == "executed" and requeued == "requeued" and out2b == "already_done"
               and run2.status == "succeeded" and len(finished_events) == 1,
               f"outcomes={out2}/{requeued}/{out2b} run={run2.status} finished_events={len(finished_events)}")

        # ---------- fail-closed：checkpoint 丢失 → invalid_interrupt ----------
        rid3 = flow.create_run(order_id=30, actor_user=ID_A)
        run_ids.append(rid3)
        flow.start_run(saver, run_id=rid3)
        qid3 = flow.question_id_for(rid3)
        accept_answer(session, run_id=rid3, question_id=qid3,
                      owner_user_id=ID_A, answer="details")
        saver.delete_thread(f"run-{rid3}")  # 模拟 checkpoint 丢失（答案已接受的窗口）
        job3 = scheduler.claim_next_job(session, "worker-1", lease_seconds=120)
        out3 = execute_resume_job(saver, session, job3)
        run3 = session.execute(select(Run).where(Run.id == rid3)).scalar_one()
        error_events = session.execute(
            select(RunEvent.payload).where(RunEvent.task_id == rid3,
                                           RunEvent.event_type == "error")
        ).scalars().all()
        record("failclosed:invalid_interrupt_fails_run",
               out3 == "invalid_interrupt" and run3.status == "failed"
               and (run3.error or {}).get("code") == "invalid_interrupt"
               and len(error_events) == 1,
               f"outcome={out3} run={run3.status} error={(run3.error or {}).get('code')}")
        record("failclosed:job_terminal_fail",
               scheduler.fail_job(session, job3.id, "worker-1", job3.ownership, error="invalid_interrupt"),
               "job failed terminally")
        session.close()
    finally:
        session = factory()
        try:
            for rid in run_ids:
                session.execute(delete(RunStep).where(RunStep.run_id == rid))
                session.execute(delete(RunEvent).where(RunEvent.task_id == rid))
                session.execute(delete(UserQuestion).where(UserQuestion.run_id == rid))
                session.execute(delete(Job).where(Job.run_id == rid))
                session.execute(delete(Run).where(Run.id == rid))
            session.commit()
        finally:
            session.close()
        for rid in run_ids:
            saver.delete_thread(f"run-{rid}")
        saver.conn.close()

    passed = sum(1 for _, ok, _ in results if ok)
    total = len(results)
    print(f"\nRESULT: {'PASS' if passed == total else 'FAIL'} {passed}/{total}")
    for name, ok, detail in results:
        print(f"  {'PASS' if ok else 'FAIL'}  {name}  [{detail}]")
    return 0 if passed == total else 1


if __name__ == "__main__":
    raise SystemExit(main())
