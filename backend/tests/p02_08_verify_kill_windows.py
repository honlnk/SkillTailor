"""P02-08 在线验收：强制终止并重启 Worker，覆盖关键窗口。

以真实子进程执行 Worker/答案接受，父进程在指定时刻 TerminateProcess 强杀，
再用新进程接管，断言最终状态一致（对账收敛、幂等、不重复）：

- 窗口一（start 执行中强杀，偏移扫描 0.2s~2.4s）：覆盖查询完成前后、问题创建
  前后、checkpoint 提交前后、waiting 落库前后。接管后：waiting_user、问题恰一行
  open、user_question 恰一条；随后回答→恢复→成功全链路；
- 窗口二（答案接受事务中强杀，20ms~250ms）：原子性——要么问题 open 且无恢复任务，
  要么问题 answered 且恰一个任务，绝不出现半提交；随后收敛到成功；
- 窗口三（resume 执行中强杀，0.1s~0.9s）：覆盖 interrupt 消费前后、load-details
  中途、final 落库前后。接管对账后：succeeded、输出正确、run_finished 恰一次、
  user_question_resolved 恰一次。
"""

import pathlib
import subprocess
import sys
import time

ROOT = pathlib.Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "backend"))
sys.path.insert(0, str(ROOT / "backend" / "tests"))
import atexit  # noqa: E402

from actor_harness import ensure_actor_pair  # noqa: E402

ID_A, ID_B, _cleanup_actors = ensure_actor_pair("p0208v")
atexit.register(_cleanup_actors)


from sqlalchemy import delete, func, select  # noqa: E402

from app.infrastructure.checkpointer import build_checkpointer_from_settings  # noqa: E402
from app.infrastructure.db import get_session_factory  # noqa: E402
from app.modules import minimal_flow as flow  # noqa: E402
from app.modules.answers import accept_answer  # noqa: E402
from app.modules.jobs_models import Job  # noqa: E402
from app.modules.runtime_models import Run, RunEvent, RunStep, UserQuestion  # noqa: E402
from app.modules.worker import enqueue_run  # noqa: E402

HERE = pathlib.Path(__file__).resolve().parent
HARNESS = HERE / "p02_08_worker_proc.py"
EXPECTED_ITEMS = [{"product": "Northwind Traders Beer", "quantity": 100},
                  {"product": "Northwind Traders Dried Plums", "quantity": 30}]

results: list[tuple[str, bool, str]] = []


def record(name: str, ok: bool, detail: str):
    results.append((name, ok, detail))
    print(f"  {'PASS' if ok else 'FAIL'}  {name}  [{detail}]", flush=True)


def col(session, stmt):
    return session.execute(stmt).scalar_one()


def purge_all(factory, saver) -> tuple[int, int]:
    run_ids = []
    s = factory()
    try:
        run_ids = list(s.execute(
            select(Run.id).where(Run.kind == "workflow_run")).scalars())
        for rid in run_ids:
            s.execute(delete(RunStep).where(RunStep.run_id == rid))
            s.execute(delete(RunEvent).where(RunEvent.task_id == rid))
            s.execute(delete(UserQuestion).where(UserQuestion.run_id == rid))
            s.execute(delete(Job).where(Job.run_id == rid))
        s.execute(delete(Run).where(Run.kind == "workflow_run"))
        s.commit()
    finally:
        s.close()
    cur = saver.conn.cursor()
    cur.execute("SELECT DISTINCT thread_id FROM checkpoints WHERE thread_id LIKE 'run-%'")
    threads = [r[0] for r in cur.fetchall()]
    cur.close()
    for t in threads:
        saver.delete_thread(t)
    return len(run_ids), len(threads)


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


def spawn_harness(*argv) -> subprocess.Popen:
    proc = subprocess.Popen(
        [sys.executable, str(HARNESS), *argv],
        stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True,
    )
    line = proc.stdout.readline().strip()
    if line != "MARK ready":
        proc.kill()
        raise RuntimeError(f"harness 未就绪: {line!r}")
    return proc


def finish_harness(proc, timeout: float = 45) -> list[str]:
    try:
        out, _ = proc.communicate(timeout=timeout)
    except subprocess.TimeoutExpired:
        proc.kill()
        out, _ = proc.communicate()
        return ["TIMEOUT"]
    return [ln.strip() for ln in out.splitlines() if ln.strip()]


def kill_at(proc, offset: float) -> list[str]:
    time.sleep(offset)
    proc.kill()
    out, _ = proc.communicate(timeout=10)
    return [ln.strip() for ln in out.splitlines() if ln.strip()]


def counts(factory, rid: str) -> dict:
    s = factory()
    try:
        s.commit()
        return {
            "run": col(s, select(Run.status).where(Run.id == rid)),
            "output": col(s, select(Run.output).where(Run.id == rid)),
            "q_rows": col(s, select(func.count()).select_from(UserQuestion)
                          .where(UserQuestion.run_id == rid)),
            "q_status": col(s, select(UserQuestion.status)
                            .where(UserQuestion.run_id == rid)),
            "q_answer": col(s, select(UserQuestion.answer)
                            .where(UserQuestion.run_id == rid)),
            "uq": col(s, select(func.count()).select_from(RunEvent)
                      .where(RunEvent.task_id == rid,
                             RunEvent.event_type == "user_question")),
            "resolved": col(s, select(func.count()).select_from(RunEvent)
                            .where(RunEvent.task_id == rid,
                                   RunEvent.event_type == "user_question_resolved")),
            "rf_ok": col(s, select(func.count()).select_from(RunEvent)
                         .where(RunEvent.task_id == rid,
                                RunEvent.event_type == "run_finished",
                                RunEvent.payload.op("->>")("$.status") == "succeeded")),
            "jobs_open": col(s, select(func.count()).select_from(Job)
                             .where(Job.run_id == rid,
                                    Job.status.in_(["queued", "running"]))),
            "jobs_total": col(s, select(func.count()).select_from(Job)
                              .where(Job.run_id == rid)),
            "resume_jobs": col(s, select(func.count()).select_from(Job)
                               .where(Job.run_id == rid, Job.kind == "resume_run")),
        }
    finally:
        s.close()


def drive_to_waiting(factory, saver, rid: str, detail: dict) -> bool:
    """新进程执行 run_workflow 到 waiting_user（供后续窗口测试的稳定起点）。"""
    proc = spawn_harness("job", "--run", rid, "--lease", "30", "--wait-for", "10")
    lines = finish_harness(proc)
    st = counts(factory, rid)
    ok = st["run"] == "waiting_user" and st["q_rows"] == 1 and st["q_status"] == "open"
    detail["waiting_lines"] = lines
    return ok


def main() -> int:
    saver = build_checkpointer_from_settings()
    factory = get_session_factory()
    purged = purge_all(factory, saver)
    print(f"purged: {purged[0]} runs, {purged[1]} threads", flush=True)

    try:
        # ================= 窗口一：start 执行中强杀 =================
        for offset in (0.2, 0.5, 0.8, 1.1, 1.5, 1.9, 2.4):
            rid = enqueue_run(order_id=30, actor_user=ID_A)
            try:
                victim = spawn_harness("job", "--run", rid, "--lease", "2")
                kill_lines = kill_at(victim, offset)
                time.sleep(2.6)  # 等租约失效
                takeover = spawn_harness("job", "--run", rid, "--lease", "30",
                                         "--wait-for", "10")
                over_lines = finish_harness(takeover)
                st = counts(factory, rid)
                base_ok = (st["run"] == "waiting_user" and st["q_rows"] == 1
                           and st["q_status"] == "open" and st["uq"] == 1
                           and st["jobs_open"] == 0)
                if not base_ok:
                    record(f"killstart:{offset}s", False,
                           f"takeover={over_lines} kill={kill_lines} st={st}")
                    continue
                # 回答（父进程）→ 恢复（新进程）→ 成功
                qid = flow.question_id_for(rid)
                s = factory()
                accepted = accept_answer(s, run_id=rid, question_id=qid,
                                         owner_user_id=ID_A, answer="details")
                s.close()
                resumer = spawn_harness("job", "--run", rid, "--lease", "30",
                                        "--wait-for", "10")
                res_lines = finish_harness(resumer)
                st2 = counts(factory, rid)
                ok = (accepted["status"] == "accepted"
                      and st2["run"] == "succeeded"
                      and (st2["output"] or {}).get("items") == EXPECTED_ITEMS
                      and st2["q_status"] == "answered"
                      and st2["rf_ok"] == 1 and st2["resolved"] == 1
                      and st2["jobs_open"] == 0)
                record(f"killstart:{offset}s", ok,
                       f"takeover={over_lines[-1] if over_lines else '-'} "
                       f"resume={res_lines[-1] if res_lines else '-'} "
                       f"final={st2['run']}")
            finally:
                cleanup_run(factory, saver, rid)

        # ================= 窗口二：答案接受事务中强杀 =================
        for offset in (0.02, 0.05, 0.08, 0.15, 0.25):
            rid = enqueue_run(order_id=30, actor_user=ID_A)
            try:
                detail: dict = {}
                if not drive_to_waiting(factory, saver, rid, detail):
                    record(f"killaccept:{offset}s", False, "准备 waiting 失败")
                    continue
                qid = flow.question_id_for(rid)
                victim = spawn_harness("accept", "--run", rid, "--question", qid,
                                       "--answer", "details")
                kill_at(victim, offset)
                st = counts(factory, rid)
                atomic = ((st["q_status"] == "open" and st["resume_jobs"] == 0)
                          or (st["q_status"] == "answered" and st["resume_jobs"] == 1))
                if not atomic:
                    record(f"killaccept:{offset}s", False,
                           f"半提交状态: q={st['q_status']} resume_jobs={st['resume_jobs']}")
                    continue
                # 收敛：未接受则父进程接受；然后恢复到成功
                if st["q_status"] == "open":
                    s = factory()
                    accepted = accept_answer(s, run_id=rid, question_id=qid,
                                             owner_user_id=ID_A, answer="details")
                    s.close()
                    reacc = accepted["status"]
                else:
                    reacc = "already-answered"
                resumer = spawn_harness("job", "--run", rid, "--lease", "30",
                                        "--wait-for", "10")
                res_lines = finish_harness(resumer)
                st2 = counts(factory, rid)
                ok = (st2["run"] == "succeeded"
                      and (st2["output"] or {}).get("items") == EXPECTED_ITEMS
                      and st2["q_rows"] == 1 and st2["q_answer"] == {"value": "details"}
                      and st2["rf_ok"] == 1 and st2["resolved"] == 1
                      and st2["jobs_open"] == 0 and st2["resume_jobs"] == 1)
                record(f"killaccept:{offset}s", ok,
                       f"after_kill=q/{st['q_status']} reaccept={reacc} "
                       f"resume={res_lines[-1] if res_lines else '-'} "
                       f"final={st2['run']}")
            finally:
                cleanup_run(factory, saver, rid)

        # ================= 窗口三：resume 执行中强杀 =================
        for offset in (0.1, 0.3, 0.5, 0.7, 0.9):
            rid = enqueue_run(order_id=30, actor_user=ID_A)
            try:
                detail = {}
                if not drive_to_waiting(factory, saver, rid, detail):
                    record(f"killresume:{offset}s", False, "准备 waiting 失败")
                    continue
                qid = flow.question_id_for(rid)
                s = factory()
                accepted = accept_answer(s, run_id=rid, question_id=qid,
                                         owner_user_id=ID_A, answer="details")
                s.close()
                if accepted["status"] != "accepted":
                    record(f"killresume:{offset}s", False,
                           f"接受异常 {accepted}")
                    continue
                victim = spawn_harness("job", "--run", rid, "--lease", "2")
                kill_lines = kill_at(victim, offset)
                time.sleep(2.6)
                takeover = spawn_harness("job", "--run", rid, "--lease", "30",
                                         "--wait-for", "10")
                over_lines = finish_harness(takeover)
                st = counts(factory, rid)
                ok = (st["run"] == "succeeded"
                      and (st["output"] or {}).get("items") == EXPECTED_ITEMS
                      and st["q_status"] == "answered"
                      and st["rf_ok"] == 1 and st["resolved"] == 1 and st["uq"] == 1
                      and st["jobs_open"] == 0)
                record(f"killresume:{offset}s", ok,
                       f"kill={kill_lines[-1] if kill_lines else '-'} "
                       f"takeover={over_lines[-1] if over_lines else '-'} "
                       f"final={st['run']}")
            finally:
                cleanup_run(factory, saver, rid)
    finally:
        saver.conn.close()

    passed = sum(1 for _, ok, _ in results if ok)
    total = len(results)
    print(f"\nRESULT: {'PASS' if passed == total else 'FAIL'} {passed}/{total}")
    return 0 if passed == total else 1


if __name__ == "__main__":
    raise SystemExit(main())
