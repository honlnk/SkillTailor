"""P02-07 在线验收：等待用户时释放执行槽、等待期间零外部请求、Worker 异常退出后重新领取。

- 槽位释放：run_workflow 执行到 waiting_user 后任务即完成（无 running 任务、无租约），
  等待完全持久化在问题行 + checkpoint；
- 等待期间零请求：Worker 轮询空闲期间不发起任何工具/模型请求（计数器实测；
  最小流程本身不含模型调用，等待期间图不执行任何节点）；
- 异常退出重领：任务被领取后持有人"消失"（不完成），租约失效后由新 Worker 接管，
  图从头幂等重放——问题恰一行、事件恰一条，随后回答→恢复→成功全链路走通；
- 崩溃窗口对账（确定性构造）：running+interrupt 未消费 → 幂等重放 resume；
  running+图已完成未落库 → 收敛 succeeded（图停在 load-details 中途的窗口由
  P02-08 真实进程 kill 扫描覆盖）。
"""

import pathlib
import sys
import time

ROOT = pathlib.Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "backend"))
sys.path.insert(0, str(ROOT / "backend" / "tests"))
import atexit  # noqa: E402

from actor_harness import ensure_actor_pair  # noqa: E402

ID_A, ID_B, _cleanup_actors = ensure_actor_pair("p0207v")
atexit.register(_cleanup_actors)


from sqlalchemy import delete, func, select  # noqa: E402

from app.infrastructure.checkpointer import build_checkpointer_from_settings  # noqa: E402
from app.infrastructure.db import get_session_factory  # noqa: E402
from app.modules import minimal_flow as flow  # noqa: E402
from app.modules.answers import accept_answer  # noqa: E402
from app.modules.jobs_models import Job  # noqa: E402
from app.modules.runtime_models import Run, RunEvent, RunStep, UserQuestion  # noqa: E402
from app.modules.worker import enqueue_run, run_worker_once  # noqa: E402

results: list[tuple[str, bool, str]] = []


def record(name: str, ok: bool, detail: str):
    results.append((name, ok, detail))


def col(session, stmt):
    return session.execute(stmt).scalar_one()


def main() -> int:
    saver = build_checkpointer_from_settings()
    factory = get_session_factory()
    run_ids: list[str] = []

    # 计数器：等待期间不允许出现任何工具查询（图不执行节点）
    orig_query = flow._query
    query_calls = {"n": 0}

    def counting_query(resource, filters, fields, actor_user):
        query_calls["n"] += 1
        return orig_query(resource, filters, fields, actor_user)

    flow._query = counting_query

    try:
        # ---------- 等待用户：任务完成即释放执行槽 ----------
        rid = enqueue_run(order_id=30, actor_user=ID_A)
        run_ids.append(rid)
        res1 = run_worker_once(saver, "worker-a", lease_seconds=60)
        s = factory()
        job_status = col(s, select(Job.status).where(Job.run_id == rid))
        job_lease = col(s, select(Job.lease_expires_at).where(Job.run_id == rid))
        run_status = col(s, select(Run.status).where(Run.id == rid))
        q_status = col(s, select(UserQuestion.status)
                       .where(UserQuestion.run_id == rid))
        record("slot:job_completes_at_waiting",
               res1["status"] == "done" and res1["outcome"]["status"] == "waiting_user"
               and job_status == "succeeded" and job_lease is None
               and run_status == "waiting_user" and q_status == "open",
               f"worker={res1['status']}/{res1['outcome']['status']} "
               f"job={job_status} lease={job_lease} run={run_status} q={q_status}")
        s.close()

        # ---------- 等待期间：Worker 轮询零任务、零外部请求 ----------
        idle_polls = 0
        before = query_calls["n"]
        for _ in range(5):
            r = run_worker_once(saver, "worker-a", lease_seconds=60)
            if r["status"] == "idle":
                idle_polls += 1
            time.sleep(0.2)
        s = factory()
        still_waiting = col(s, select(Run.status).where(Run.id == rid))
        s.close()
        record("slot:no_requests_while_waiting",
               idle_polls == 5 and query_calls["n"] == before
               and still_waiting == "waiting_user",
               f"idle_polls={idle_polls}/5 queries_during={query_calls['n'] - before} "
               f"run={still_waiting}")

        # ---------- Worker 异常退出（持有人消失）→ 租约失效后接管 ----------
        rid2 = enqueue_run(order_id=30, actor_user=ID_A)
        run_ids.append(rid2)
        s = factory()
        abandoned = None
        from app.modules.scheduler import claim_next_job
        abandoned = claim_next_job(s, "worker-dead", lease_seconds=2)
        s.close()  # 不完成、不续租：等价于持进程崩溃后的数据库视角
        record("crash:job_abandoned_running",
               abandoned is not None and abandoned.run_id == rid2,
               f"claimed run={abandoned.run_id if abandoned else None}")
        time.sleep(2.5)  # 等租约过期
        res2 = run_worker_once(saver, "worker-b", lease_seconds=60)
        s = factory()
        job2_attempt = col(s, select(Job.attempt).where(Job.run_id == rid2))
        job2_status = col(s, select(Job.status).where(Job.run_id == rid2))
        run2_status = col(s, select(Run.status).where(Run.id == rid2))
        q2_rows = col(s, select(func.count()).select_from(UserQuestion)
                      .where(UserQuestion.run_id == rid2))
        q2_status = col(s, select(UserQuestion.status)
                        .where(UserQuestion.run_id == rid2))
        uq_events = col(s, select(func.count()).select_from(RunEvent)
                        .where(RunEvent.task_id == rid2,
                               RunEvent.event_type == "user_question"))
        s.close()
        record("crash:reclaimed_and_replayed_idempotent",
               res2["status"] == "done" and res2["outcome"]["status"] == "waiting_user"
               and job2_attempt == 2 and job2_status == "succeeded"
               and run2_status == "waiting_user" and q2_rows == 1
               and q2_status == "open" and uq_events == 1,
               f"worker={res2['status']}/{res2['outcome'].get('status')} "
               f"attempt={job2_attempt} job={job2_status} run={run2_status} "
               f"q_rows={q2_rows}/{q2_status} user_question_events={uq_events}")

        # ---------- 回答 → 恢复任务执行 → 成功（全链路经 Worker）----------
        qid2 = flow.question_id_for(rid2)
        s = factory()
        accepted = accept_answer(s, run_id=rid2, question_id=qid2,
                                 owner_user_id=ID_A, answer="details")
        s.close()
        res3 = run_worker_once(saver, "worker-b", lease_seconds=60)
        s = factory()
        run3_status = col(s, select(Run.status).where(Run.id == rid2))
        run3_output = col(s, select(Run.output).where(Run.id == rid2))
        q3_status = col(s, select(UserQuestion.status)
                        .where(UserQuestion.run_id == rid2))
        rf_events = col(s, select(func.count()).select_from(RunEvent)
                        .where(RunEvent.task_id == rid2,
                               RunEvent.event_type == "run_finished",
                               RunEvent.payload.op("->>")("$.status") == "succeeded"))
        s.close()
        expected_items = [{"product": "Northwind Traders Beer", "quantity": 100},
                          {"product": "Northwind Traders Dried Plums", "quantity": 30}]
        record("crash:answer_then_resume_succeeds",
               accepted["status"] == "accepted"
               and res3["status"] == "done"
               and res3["outcome"]["resume_outcome"] == "executed"
               and run3_status == "succeeded"
               and run3_output.get("customer") == "Company AA"
               and run3_output.get("items") == expected_items
               and q3_status == "answered" and rf_events == 1,
               f"accept={accepted['status']} resume={res3['outcome']} "
               f"run={run3_status} customer={run3_output.get('customer')} "
               f"items={len(run3_output.get('items') or [])} q={q3_status} "
               f"run_finished={rf_events}")

        # ---------- 对账窗口 A：running + interrupt 未消费 → 幂等重放 ----------
        ridA = enqueue_run(order_id=30, actor_user=ID_A)
        run_ids.append(ridA)
        run_worker_once(saver, "worker-a", lease_seconds=60)
        qidA = flow.question_id_for(ridA)
        s = factory()
        accept_answer(s, run_id=ridA, question_id=qidA,
                      owner_user_id=ID_A, answer="summary")
        s.close()
        flow.set_run(ridA, status="running")  # 模拟恢复执行置 running 后即崩溃
        resA = run_worker_once(saver, "worker-c", lease_seconds=60)
        s = factory()
        runA = col(s, select(Run.status).where(Run.id == ridA))
        outA = col(s, select(Run.output).where(Run.id == ridA))
        rfA = col(s, select(func.count()).select_from(RunEvent)
                  .where(RunEvent.task_id == ridA,
                         RunEvent.event_type == "run_finished",
                         RunEvent.payload.op("->>")("$.status") == "succeeded"))
        s.close()
        record("reconcile:running_pending_replays_resume",
               resA["outcome"]["resume_outcome"] == "executed"
               and runA == "succeeded" and outA.get("mode") == "summary" and rfA == 1,
               f"resume={resA['outcome']} run={runA} mode={outA.get('mode')} "
               f"run_finished={rfA}")

        # ---------- 对账窗口 B：running + 图已完成未落库 → 收敛 succeeded ----------
        ridB = enqueue_run(order_id=30, actor_user=ID_A)
        run_ids.append(ridB)
        run_worker_once(saver, "worker-a", lease_seconds=60)
        qidB = flow.question_id_for(ridB)
        s = factory()
        accept_answer(s, run_id=ridB, question_id=qidB,
                      owner_user_id=ID_A, answer="summary")
        s.close()
        # 直接用图 API 消费 interrupt 并跑完（绕过 resume_run 的状态落库），
        # 模拟"图已完成、崩溃于状态落库前"的窗口
        from langgraph.types import Command
        app = flow.build_flow(saver)
        app.invoke(Command(resume="summary"), flow._thread_config(ridB))
        flow.set_run(ridB, status="running")
        resB = run_worker_once(saver, "worker-c", lease_seconds=60)
        s = factory()
        runB = col(s, select(Run.status).where(Run.id == ridB))
        outB = col(s, select(Run.output).where(Run.id == ridB))
        rfB = col(s, select(func.count()).select_from(RunEvent)
                  .where(RunEvent.task_id == ridB,
                         RunEvent.event_type == "run_finished",
                         RunEvent.payload.op("->>")("$.status") == "succeeded"))
        s.close()
        record("reconcile:running_final_converges_succeeded",
               resB["outcome"]["resume_outcome"] == "executed"
               and runB == "succeeded" and outB.get("mode") == "summary" and rfB == 1,
               f"resume={resB['outcome']} run={runB} mode={outB.get('mode')} "
               f"run_finished={rfB}")
    finally:
        flow._query = orig_query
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
