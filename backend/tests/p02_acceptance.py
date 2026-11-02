"""P02 阶段验收汇总：四条验收标准的端到端实证。

1. 同一运行重启后由原用户回答并继续；重复答案只接受一次（不同答案=冲突）；
   ——执行与恢复分别在不同子进程完成（真实进程边界），答案由原用户提交；
2. 等待期间无模型请求——Worker 空转轮询窗口内零工具查询（最小流程不含模型调用，
   等待期间图不执行任何节点）；
3. 取消和回答竞态只形成一个有效结果——双线程真实行锁竞态；
4. 租约失效后恢复——持有人消失，租约到期后新 Worker 接管并恢复完成。
"""

import pathlib
import subprocess
import sys
import threading
import time

ROOT = pathlib.Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "backend"))
sys.path.insert(0, str(ROOT / "backend" / "tests"))
import atexit  # noqa: E402

from actor_harness import ensure_actor_pair  # noqa: E402

ID_A, ID_B, _cleanup_actors = ensure_actor_pair("p02accv")
atexit.register(_cleanup_actors)


from sqlalchemy import delete, func, select  # noqa: E402

from app.infrastructure.checkpointer import build_checkpointer_from_settings  # noqa: E402
from app.infrastructure.db import get_session_factory  # noqa: E402
from app.modules import minimal_flow as flow  # noqa: E402
from app.modules.answers import (  # noqa: E402
    AnswerConflict,
    AnswerRejected,
    accept_answer,
    cancel_run,
)
from app.modules.jobs_models import Job  # noqa: E402
from app.modules.runtime_models import Run, RunEvent, RunStep, UserQuestion  # noqa: E402
from app.modules.scheduler import claim_next_job  # noqa: E402
from app.modules.worker import enqueue_run, run_worker_once  # noqa: E402

HERE = pathlib.Path(__file__).resolve().parent
HARNESS = HERE / "p02_08_worker_proc.py"
EXPECTED_ITEMS = [{"product": "Northwind Traders Beer", "quantity": 100},
                  {"product": "Northwind Traders Dried Plums", "quantity": 30}]

results: list[tuple[str, bool, str]] = []


def record(name: str, ok: bool, detail: str):
    results.append((name, ok, detail))


def col(session, stmt):
    return session.execute(stmt).scalar_one()


def run_harness(*argv) -> list[str]:
    proc = subprocess.Popen(
        [sys.executable, str(HARNESS), *argv],
        stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True,
    )
    out, _ = proc.communicate(timeout=60)
    return [ln.strip() for ln in out.splitlines() if ln.strip()]


def cleanup_run(factory, saver, rid):
    s = factory()
    try:
        s.execute(delete(RunStep).where(RunStep.run_id == rid))
        s.execute(delete(RunEvent).where(RunEvent.task_id == rid))
        s.execute(delete(UserQuestion).where(UserQuestion.run_id == rid))
        s.execute(delete(Job).where(Job.run_id == rid))
        s.execute(delete(Run).where(Run.id == rid))
        s.commit()
    finally:
        s.close()
    saver.delete_thread(f"run-{rid}")


def main() -> int:
    saver = build_checkpointer_from_settings()
    factory = get_session_factory()
    run_ids: list[str] = []
    orig_query = flow._query
    query_calls = {"n": 0}

    def counting_query(resource, filters, fields, actor_user):
        query_calls["n"] += 1
        return orig_query(resource, filters, fields, actor_user)

    flow._query = counting_query
    try:
        # ============ 1. 重启后原用户回答并继续；重复答案只接受一次 ============
        rid = enqueue_run(order_id=30, actor_user=ID_A)
        run_ids.append(rid)
        # 执行 Worker = 子进程 A（进程边界）
        lines_a = run_harness("job", "--run", rid, "--lease", "30", "--wait-for", "10")
        s = factory()
        st1_run = col(s, select(Run.status).where(Run.id == rid))
        st1_q = col(s, select(UserQuestion.status).where(UserQuestion.run_id == rid))
        s.close()
        # 原用户回答（父进程 = "服务重启"后的另一进程）
        qid = flow.question_id_for(rid)
        s = factory()
        accepted = accept_answer(s, run_id=rid, question_id=qid,
                                 owner_user_id=ID_A, answer="details")
        s.close()
        # 恢复 Worker = 子进程 B（又一进程边界）
        lines_b = run_harness("job", "--run", rid, "--lease", "30", "--wait-for", "10")
        s = factory()
        st2_run = col(s, select(Run.status).where(Run.id == rid))
        st2_out = col(s, select(Run.output).where(Run.id == rid))
        st2_jobs = col(s, select(func.count()).select_from(Job)
                       .where(Job.run_id == rid, Job.kind == "resume_run"))
        s.close()
        # 重复答案：同答案=幂等；不同答案=冲突
        s = factory()
        dup = accept_answer(s, run_id=rid, question_id=qid,
                            owner_user_id=ID_A, answer="details")
        s.close()
        s = factory()
        conflict = None
        try:
            accept_answer(s, run_id=rid, question_id=qid,
                          owner_user_id=ID_A, answer="summary")
        except AnswerConflict:
            conflict = "conflict"
        s.rollback()
        s.close()
        record("accept:restart_answer_continue_and_duplicate_once",
               st1_run == "waiting_user" and st1_q == "open"
               and accepted["status"] == "accepted"
               and lines_a[-1] == "MARK done waiting_user"
               and lines_b[-1] == "MARK done executed"
               and st2_run == "succeeded"
               and (st2_out or {}).get("items") == EXPECTED_ITEMS
               and dup["status"] == "duplicate" and st2_jobs == 1
               and conflict == "conflict",
               f"exec={lines_a[-1]} resume={lines_b[-1]} final={st2_run} "
               f"items={len((st2_out or {}).get('items') or [])} "
               f"dup={dup['status']} conflict={conflict} resume_jobs={st2_jobs}")

        # ============ 2. 等待期间无模型请求 ============
        rid2 = enqueue_run(order_id=30, actor_user=ID_A)
        run_ids.append(rid2)
        run_worker_once(saver, "acc-worker", lease_seconds=60)
        idle = 0
        before = query_calls["n"]
        for _ in range(5):
            r = run_worker_once(saver, "acc-worker", lease_seconds=60)
            if r["status"] == "idle":
                idle += 1
            time.sleep(0.2)
        s = factory()
        st3_run = col(s, select(Run.status).where(Run.id == rid2))
        st3_jobs_open = col(s, select(func.count()).select_from(Job)
                            .where(Job.run_id == rid2,
                                   Job.status.in_(["queued", "running"])))
        s.close()
        record("accept:no_requests_while_waiting",
               idle == 5 and query_calls["n"] == before
               and st3_run == "waiting_user" and st3_jobs_open == 0,
               f"idle_polls={idle}/5 queries_during={query_calls['n'] - before} "
               f"run={st3_run} open_jobs={st3_jobs_open}")

        # ============ 3. 取消与回答竞态只形成一个有效结果 ============
        rid3 = enqueue_run(order_id=30, actor_user=ID_A)
        run_ids.append(rid3)
        run_worker_once(saver, "race-worker", lease_seconds=60)
        qid3 = flow.question_id_for(rid3)
        sa, sb = factory(), factory()
        outcome = {"accept": None, "cancel": None}
        errs: list[str] = []
        barrier = threading.Barrier(2)

        def do_accept():
            try:
                barrier.wait(timeout=5)
                r = accept_answer(sa, run_id=rid3, question_id=qid3,
                                  owner_user_id=ID_A, answer="summary")
                outcome["accept"] = r["status"]
            except AnswerRejected:
                outcome["accept"] = "rejected"
            except Exception as exc:
                errs.append(f"accept:{exc!r}")

        def do_cancel():
            try:
                barrier.wait(timeout=5)
                r = cancel_run(sb, run_id=rid3, owner_user_id=ID_A)
                outcome["cancel"] = r["status"]
            except Exception as exc:
                outcome["cancel"] = "rejected"

        ta = threading.Thread(target=do_accept)
        tb = threading.Thread(target=do_cancel)
        ta.start(); tb.start(); ta.join(); tb.join()
        for sess in (sa, sb):
            sess.rollback()
            sess.close()
        s = factory()
        s.commit()
        st4_run = col(s, select(Run.status).where(Run.id == rid3))
        st4_q = col(s, select(UserQuestion.status).where(UserQuestion.run_id == rid3))
        s.close()
        record("accept:cancel_answer_race_single_outcome",
               not errs
               and len([v for v in outcome.values() if v not in (None, "rejected")]) == 1
               and ((outcome["cancel"] == "cancelled" and st4_run == "cancelled"
                     and st4_q == "cancelled")
                    or (outcome["accept"] == "accepted" and st4_q == "answered")),
               f"outcome={outcome} run={st4_run} q={st4_q}"
               + (f" errors={errs}" if errs else ""))
        # 竞态跑赢方若是回答：补一个恢复进程收尾，保证清理前队列干净
        s = factory()
        if st4_q == "answered":
            s.close()
            run_harness("job", "--run", rid3, "--lease", "30", "--wait-for", "10")
        else:
            s.close()

        # ============ 4. 租约失效后恢复 ============
        rid4 = enqueue_run(order_id=30, actor_user=ID_A)
        run_ids.append(rid4)
        s = factory()
        abandoned = claim_next_job(s, "dead-worker", lease_seconds=2)
        s.close()
        time.sleep(2.5)
        res4 = run_worker_once(saver, "lease-worker", lease_seconds=60)
        qid4 = flow.question_id_for(rid4)
        s = factory()
        accept_answer(s, run_id=rid4, question_id=qid4,
                      owner_user_id=ID_A, answer="details")
        s.close()
        res5 = run_worker_once(saver, "lease-worker", lease_seconds=60)
        s = factory()
        st5_run = col(s, select(Run.status).where(Run.id == rid4))
        st5_out = col(s, select(Run.output).where(Run.id == rid4))
        st5_attempt = col(s, select(func.max(Job.attempt)).where(
            Job.run_id == rid4, Job.kind == "run_workflow"))
        s.close()
        record("accept:lease_expiry_recovery",
               abandoned is not None and abandoned.run_id == rid4
               and res4["outcome"]["status"] == "waiting_user"
               and res5["outcome"]["resume_outcome"] == "executed"
               and st5_run == "succeeded"
               and (st5_out or {}).get("items") == EXPECTED_ITEMS
               and st5_attempt == 2,
               f"takeover={res4['outcome']['status']} resume={res5['outcome']} "
               f"final={st5_run} attempt={st5_attempt}")
    finally:
        flow._query = orig_query
        for rid in run_ids:
            cleanup_run(factory, saver, rid)
        saver.conn.close()

    passed = sum(1 for _, ok, _ in results if ok)
    total = len(results)
    print(f"\nRESULT: {'PASS' if passed == total else 'FAIL'} {passed}/{total}")
    for name, ok, detail in results:
        print(f"  {'PASS' if ok else 'FAIL'}  {name}  [{detail}]")
    return 0 if passed == total else 1


if __name__ == "__main__":
    raise SystemExit(main())
