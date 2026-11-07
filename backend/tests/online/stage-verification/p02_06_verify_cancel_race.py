"""P02-06 在线验收：重复/冲突回答、取消与回答并发、取消后旧问题失效、终态不可继续。

- 取消：waiting_user → cancelled，open 问题 → cancelled，queued 恢复任务作废；
- 取消后：旧问题回答被拒（失效）、重复取消幂等、终态不可 resume；
- 已回答问题阻断取消（答案已形成有效结果），succeeded 终态不可取消；
- 竞态 A：双线程同时 accept 与 cancel（真实行锁串行化）——恰有一个有效结果；
  若回答先落地，恢复任务随后执行成功（回答获胜全链路）；
- 竞态 B：回答被接受且任务已领取后取消到达 → 取消被拒、恢复照常执行成功；
  已取消运行上的恢复任务 → execute 返回 cancelled 无事可做。
"""

import pathlib
import sys
import threading

ROOT = pathlib.Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / "backend"))
sys.path.insert(0, str(ROOT / "backend" / "tests"))
import atexit  # noqa: E402

from actor_harness import ensure_actor_pair  # noqa: E402

ID_A, ID_B, _cleanup_actors = ensure_actor_pair("p0206v")
atexit.register(_cleanup_actors)


from sqlalchemy import delete, select  # noqa: E402

from app.infrastructure.checkpointer import build_checkpointer_from_settings  # noqa: E402
from app.infrastructure.db import get_session_factory  # noqa: E402
from app.modules import minimal_flow as flow  # noqa: E402
from app.modules import scheduler  # noqa: E402
from app.modules.answers import (  # noqa: E402
    AnswerRejected,
    accept_answer,
    cancel_run,
    execute_resume_job,
)
from app.modules.jobs_models import Job  # noqa: E402
from app.modules.runtime_models import Run, RunEvent, RunStep, UserQuestion  # noqa: E402

results: list[tuple[str, bool, str]] = []


def record(name: str, ok: bool, detail: str):
    results.append((name, ok, detail))


def main() -> int:
    saver = build_checkpointer_from_settings()
    factory = get_session_factory()
    run_ids: list[str] = []
    open_sessions = []

    def new_session():
        s = factory()
        open_sessions.append(s)
        return s

    def settle(s):
        """结束当前事务快照后再读取（REPEATABLE READ 下避免读到旧状态）。"""
        s.commit()

    def drain_sessions():
        for s in open_sessions:
            try:
                s.rollback()
            except Exception:
                pass
            try:
                s.close()
            except Exception:
                pass
        open_sessions.clear()

    try:
        # ---------- 取消基础语义 ----------
        rid = flow.create_run(order_id=30, actor_user=ID_A)
        run_ids.append(rid)
        flow.start_run(saver, run_id=rid)
        qid = flow.question_id_for(rid)
        session = new_session()
        cancelled = cancel_run(session, run_id=rid, owner_user_id=ID_A)
        q = session.execute(select(UserQuestion).where(UserQuestion.id == qid)).scalar_one()
        run = session.execute(select(Run).where(Run.id == rid)).scalar_one()
        record("cancel:run_and_question_invalidated",
               cancelled["status"] == "cancelled" and run.status == "cancelled"
               and q.status == "cancelled",
               f"cancel={cancelled['status']} run={run.status} question={q.status}")

        try:
            accept_answer(session, run_id=rid, question_id=qid,
                          owner_user_id=ID_A, answer="details")
            record("cancel:old_question_answer_rejected", False, "未拒绝")
        except AnswerRejected:
            record("cancel:old_question_answer_rejected", True, "AnswerRejected")
        session.rollback()

        dup_cancel = cancel_run(session, run_id=rid, owner_user_id=ID_A)
        record("cancel:duplicate_idempotent", dup_cancel["status"] == "duplicate",
               f"status={dup_cancel['status']}")

        try:
            flow.resume_run(saver, run_id=rid, answer="details")
            record("cancel:terminal_not_resumable", False, "终态未被拒绝")
        except RuntimeError:
            record("cancel:terminal_not_resumable", True, "RuntimeError")
        session.rollback()

        # ---------- 已成功运行：不可取消（问题已 answered 也阻断取消）----------
        rid_ok = flow.create_run(order_id=30, actor_user=ID_A)
        run_ids.append(rid_ok)
        flow.start_run(saver, run_id=rid_ok)
        qid_ok = flow.question_id_for(rid_ok)
        session = new_session()
        accept_answer(session, run_id=rid_ok, question_id=qid_ok,
                      owner_user_id=ID_A, answer="summary")
        job_ok = scheduler.claim_next_job(session, "worker-1", lease_seconds=120)
        assert job_ok.run_id == rid_ok, f"领取到了其他运行的任务: {job_ok.run_id}"
        execute_resume_job(saver, session, job_ok)
        scheduler.complete_job(session, job_ok.id, "worker-1", job_ok.ownership)
        settle(session)
        run_ok_status = session.execute(
            select(Run.status).where(Run.id == rid_ok)).scalar_one()
        record("cancel:resume_executed_before_cancel_check",
               run_ok_status == "succeeded", f"run={run_ok_status}")
        try:
            cancel_run(session, run_id=rid_ok, owner_user_id=ID_A)
            record("cancel:answered_question_blocks_cancel", False, "未拒绝")
        except AnswerRejected:
            record("cancel:answered_question_blocks_cancel", True, "AnswerRejected")
        session.rollback()

        # ---------- 竞态 A：取消与回答同时（真实行锁）----------
        ridc = flow.create_run(order_id=30, actor_user=ID_A)
        run_ids.append(ridc)
        flow.start_run(saver, run_id=ridc)
        qidc = flow.question_id_for(ridc)
        sa, sb = new_session(), new_session()
        outcome: dict[str, str | None] = {"accept": None, "cancel": None}
        errors: list[str] = []
        barrier = threading.Barrier(2)

        def do_accept():
            try:
                barrier.wait(timeout=5)
                r = accept_answer(sa, run_id=ridc, question_id=qidc,
                                  owner_user_id=ID_A, answer="details")
                outcome["accept"] = r["status"]
            except AnswerRejected:
                outcome["accept"] = "rejected"
            except Exception as exc:
                errors.append(f"accept: {exc!r}")

        def do_cancel():
            try:
                barrier.wait(timeout=5)
                r = cancel_run(sb, run_id=ridc, owner_user_id=ID_A)
                outcome["cancel"] = r["status"]
            except AnswerRejected:
                outcome["cancel"] = "rejected"
            except Exception as exc:
                errors.append(f"cancel: {exc!r}")

        ta = threading.Thread(target=do_accept)
        tb = threading.Thread(target=do_cancel)
        ta.start(); tb.start(); ta.join(); tb.join()
        for s in (sa, sb):
            s.rollback()
        session = new_session()
        settle(session)
        run_c = session.execute(select(Run).where(Run.id == ridc)).scalar_one()
        q_c = session.execute(select(UserQuestion).where(UserQuestion.id == qidc)).scalar_one()
        record("race:exactly_one_effect",
               not errors and len([v for v in outcome.values() if v not in (None, "rejected")]) == 1
               and ((outcome["cancel"] == "cancelled" and run_c.status == "cancelled"
                     and q_c.status == "cancelled")
                    or (outcome["accept"] == "accepted" and q_c.status == "answered")),
               f"outcome={outcome} run={run_c.status} q={q_c.status}"
               + (f" errors={errors}" if errors else ""))

        if q_c.status == "answered":
            # 回答获胜：恢复任务入队，Worker 领取执行 → 运行成功（清空队列再进入下一段）
            job_c = scheduler.claim_next_job(session, "worker-1", lease_seconds=120)
            assert job_c is not None and job_c.run_id == ridc, \
                f"队列异常: {None if job_c is None else job_c.run_id}"
            outcome_exec = execute_resume_job(saver, session, job_c)
            scheduler.complete_job(session, job_c.id, "worker-1", job_c.ownership)
            settle(session)
            run_c2_status = session.execute(
                select(Run.status).where(Run.id == ridc)).scalar_one()
            record("race:answer_wins_resume_completes",
                   outcome_exec == "executed" and run_c2_status == "succeeded",
                   f"execute={outcome_exec} run={run_c2_status}")
        session.rollback()

        # ---------- 竞态 B1：回答已被接受、任务已领取，取消到达 ----------
        ridb = flow.create_run(order_id=30, actor_user=ID_A)
        run_ids.append(ridb)
        flow.start_run(saver, run_id=ridb)
        qidb = flow.question_id_for(ridb)
        session = new_session()
        accepted_b = accept_answer(session, run_id=ridb, question_id=qidb,
                                   owner_user_id=ID_A, answer="details")
        job_b = scheduler.claim_next_job(session, "worker-1", lease_seconds=120)
        assert job_b.run_id == ridb, f"领取到了其他运行的任务: {job_b.run_id}"
        cancel_rejected = False
        try:
            cancel_run(session, run_id=ridb, owner_user_id=ID_A)
        except AnswerRejected:
            cancel_rejected = True
        session.rollback()
        outcome_b = execute_resume_job(saver, session, job_b)
        scheduler.complete_job(session, job_b.id, "worker-1", job_b.ownership)
        settle(session)
        run_b_status = session.execute(
            select(Run.status).where(Run.id == ridb)).scalar_one()
        record("race:cancel_after_accept_rejected_resume_wins",
               accepted_b["status"] == "accepted" and cancel_rejected
               and outcome_b == "executed" and run_b_status == "succeeded",
               f"accept={accepted_b['status']} cancel_rejected={cancel_rejected} "
               f"execute={outcome_b} run={run_b_status}")

        # ---------- 竞态 B2：已取消运行上的（已领取）恢复任务 → 无事可做 ----------
        ridb2 = flow.create_run(order_id=30, actor_user=ID_A)
        run_ids.append(ridb2)
        flow.start_run(saver, run_id=ridb2)
        qidb2 = flow.question_id_for(ridb2)
        session = new_session()
        cancel_b2 = cancel_run(session, run_id=ridb2, owner_user_id=ID_A)
        session.rollback()
        # 模拟"取消前已被领取"的恢复任务：直接入队一个指向已取消运行的 resume 任务
        scheduler.enqueue_job(
            session,
            kind="resume_run",
            payload=__import__("json").dumps(
                {"run_id": ridb2, "question_id": qidb2, "answer": "details"}),
            run_id=ridb2,
            idempotency_key=f"resume-test:{ridb2}",
        )
        job_b2 = scheduler.claim_next_job(session, "worker-1", lease_seconds=120)
        assert job_b2 is not None and job_b2.run_id == ridb2, \
            f"队列异常: {None if job_b2 is None else job_b2.run_id}"
        outcome_b2 = execute_resume_job(saver, session, job_b2)
        scheduler.complete_job(session, job_b2.id, "worker-1", job_b2.ownership)
        settle(session)
        run_b2_status = session.execute(
            select(Run.status).where(Run.id == ridb2)).scalar_one()
        record("race:cancelled_run_resume_job_noop",
               cancel_b2["status"] == "cancelled" and outcome_b2 == "cancelled"
               and run_b2_status == "cancelled",
               f"cancel={cancel_b2['status']} execute={outcome_b2} run={run_b2_status}")
        session.rollback()
    finally:
        drain_sessions()
        s = factory()
        try:
            for rid in run_ids:
                s.execute(delete(RunStep).where(RunStep.run_id == rid))
                s.execute(delete(RunEvent).where(RunEvent.task_id == rid))
                s.execute(delete(UserQuestion).where(UserQuestion.run_id == rid))
                s.execute(delete(Job).where(Job.run_id == rid))
                s.execute(delete(Run).where(Run.id == rid))
            s.commit()
        finally:
            s.close()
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
