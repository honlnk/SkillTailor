"""P02-02 在线验收：MySQL 任务领取、租约、续租、失效接管与所有权保护（真实 MySQL、双连接）。

场景（worker-a / worker-b 为两个独立连接，模拟两个 Worker 进程）：
- 幂等入队：同 idempotency_key 两次只产生一个任务；
- 领取互斥：a 领取后（租约新鲜）b 再领取拿不到；
- 续租：持有者续租成功且租约被推后；非持有者续租被拒；
- 失效接管：租约过期后 b 接管（ownership+1、attempt+1）；此后 a 的完成/续租写入全部被拒
  （旧 Worker 不能覆盖新 Worker 状态）；b 的写入成功；
- FIFO：两个过期任务按 created_at 顺序被领取；
- 并发领取：两个连接在重叠事务里抢同一批任务，每个任务恰被领取一次；
- 失败处置：attempt 未达上限回 queued 可被重领，达上限进 failed 终态。

用后即删（按本次运行的 idempotency_key 前缀清理），不污染任务表。
"""

import pathlib
import sys
import threading
import uuid

ROOT = pathlib.Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "backend"))

from sqlalchemy import delete, select, text, update  # noqa: E402

from app.infrastructure.db import get_session_factory  # noqa: E402
from app.modules.jobs_models import Job  # noqa: E402
from app.modules import scheduler  # noqa: E402

results: list[tuple[str, bool, str]] = []


def record(name: str, ok: bool, detail: str) -> None:
    results.append((name, ok, detail))


def main() -> int:
    factory = get_session_factory()
    run_key = f"p02-02-{uuid.uuid4().hex[:8]}"

    sa = factory()
    sb = factory()
    try:
        # ---------- 幂等入队 ----------
        key1 = f"{run_key}-1"
        j1 = scheduler.enqueue_job(sa, kind="advance_conversation", payload="{}",
                                   idempotency_key=key1)
        dup = scheduler.enqueue_job(sb, kind="advance_conversation", payload="{}",
                                    idempotency_key=key1)
        record("enqueue:idempotent_same_key_single_row", j1.id == dup.id and dup.attempt == 0,
               f"job={j1.id[:8]} same={j1.id == dup.id}")

        # ---------- 领取互斥 ----------
        claimed = scheduler.claim_next_job(sa, "worker-a", lease_seconds=120)
        record("claim:first_worker_gets_job",
               claimed is not None and claimed.id == j1.id and claimed.claimed_by == "worker-a"
               and claimed.ownership == 1 and claimed.attempt == 1
               and claimed.status == "running" and claimed.lease_expires_at is not None,
               f"ownership={claimed.ownership if claimed else '-'} attempt={claimed.attempt if claimed else '-'}")
        none_for_b = scheduler.claim_next_job(sb, "worker-b", lease_seconds=120)
        record("claim:fresh_lease_blocks_second_worker", none_for_b is None,
               f"second_claim={'None' if none_for_b is None else none_for_b.id[:8]}")

        # ---------- 续租 ----------
        before = sa.execute(select(Job.lease_expires_at).where(Job.id == j1.id)).scalar_one()
        ok_renew = scheduler.renew_lease(sa, j1.id, "worker-a", 1, lease_seconds=300)
        after = sa.execute(select(Job.lease_expires_at).where(Job.id == j1.id)).scalar_one()
        record("renew:holder_extends_lease",
               ok_renew and after is not None and before is not None and after > before,
               f"{before} -> {after}")
        record("renew:non_holder_rejected",
               not scheduler.renew_lease(sb, j1.id, "worker-b", 1, lease_seconds=300),
               "worker-b renew rowcount=0")

        # ---------- 失效接管 + 所有权保护 ----------
        # 直接把租约改到过去模拟时间流逝（测试专用，等价于租约到期）
        sa.execute(update(Job).where(Job.id == j1.id).values(lease_expires_at=text("'2020-01-01 00:00:00'")))
        sa.commit()
        taken = scheduler.claim_next_job(sb, "worker-b", lease_seconds=120)
        record("takeover:expired_lease_reclaimed_by_b",
               taken is not None and taken.id == j1.id and taken.claimed_by == "worker-b"
               and taken.ownership == 2 and taken.attempt == 2,
               f"ownership={taken.ownership if taken else '-'} attempt={taken.attempt if taken else '-'}")
        record("ownership:old_worker_complete_rejected",
               not scheduler.complete_job(sa, j1.id, "worker-a", 1),
               "stale complete rowcount=0")
        record("ownership:old_worker_renew_rejected",
               not scheduler.renew_lease(sa, j1.id, "worker-a", 1, lease_seconds=60),
               "stale renew rowcount=0")
        record("ownership:old_worker_fail_rejected",
               not scheduler.fail_job(sa, j1.id, "worker-a", 1, error="stale"),
               "stale fail rowcount=0")
        record("ownership:new_worker_write_accepted",
               scheduler.complete_job(sb, j1.id, "worker-b", 2),
               "current holder complete ok")

        # ---------- FIFO ----------
        ka, kb = f"{run_key}-fifo-a", f"{run_key}-fifo-b"
        scheduler.enqueue_job(sa, kind="advance_run", payload="{}", idempotency_key=ka)
        scheduler.enqueue_job(sa, kind="advance_run", payload="{}", idempotency_key=kb)
        first = scheduler.claim_next_job(sb, "worker-b", lease_seconds=120)
        second = scheduler.claim_next_job(sb, "worker-b", lease_seconds=120)
        order_ok = first is not None and second is not None and first.id != second.id \
            and (first.created_at, first.id) <= (second.created_at, second.id)
        record("claim:fifo_order", order_ok,
               f"first={first.id[:8] if first else '-'} second={second.id[:8] if second else '-'}")

        # ---------- 并发领取：重叠事务，每个任务恰被领取一次 ----------
        keys = [f"{run_key}-conc-{i}" for i in range(4)]
        for k in keys:
            scheduler.enqueue_job(sa, kind="notify_parent", payload="{}", idempotency_key=k)
        got: dict[str, list[str]] = {"a": [], "b": []}
        errors: list[str] = []
        barrier = threading.Barrier(2)

        def compete(side: str, session) -> None:
            try:
                barrier.wait(timeout=5)
                for _ in range(40):
                    if len(got["a"]) + len(got["b"]) >= 4:
                        return
                    job = scheduler.claim_next_job(session, f"conc-{side}", lease_seconds=300)
                    if job is not None:
                        got[side].append(job.id)
            except Exception as exc:  # 线程内异常不能静默吞掉
                errors.append(f"{side}: {exc!r}")

        ta = threading.Thread(target=compete, args=("a", sa))
        tb = threading.Thread(target=compete, args=("b", sb))
        ta.start(); tb.start(); ta.join(); tb.join()
        all_claimed = got["a"] + got["b"]
        record("claim:concurrent_exactly_once",
               not errors and len(all_claimed) == 4 and len(set(all_claimed)) == 4,
               f"a={len(got['a'])} b={len(got['b'])} unique={len(set(all_claimed))}"
               + (f" errors={errors}" if errors else ""))

        # ---------- 失败处置：重排队与终态（max_attempts=3） ----------
        def attempt_of(job_id: str) -> int:
            return sa.execute(select(Job.attempt).where(Job.id == job_id)).scalar_one()

        kf = f"{run_key}-fail"
        scheduler.enqueue_job(sa, kind="advance_conversation", payload="{}",
                              idempotency_key=kf)
        jf = scheduler.claim_next_job(sa, "worker-a", lease_seconds=60)
        a1 = attempt_of(jf.id)
        r1 = scheduler.release_or_fail(sa, jf.id, "worker-a", jf.ownership, error="boom")
        jf2 = scheduler.claim_next_job(sa, "worker-a", lease_seconds=60)
        a2 = attempt_of(jf2.id)
        r2 = scheduler.release_or_fail(sa, jf2.id, "worker-a", jf2.ownership, error="boom2")
        jf3 = scheduler.claim_next_job(sa, "worker-a", lease_seconds=60)
        a3 = attempt_of(jf3.id)
        r3 = scheduler.release_or_fail(sa, jf3.id, "worker-a", jf3.ownership, error="boom3")
        dead_status = sa.execute(select(Job.status).where(Job.idempotency_key == kf)).scalar_one()
        dead_error = sa.execute(select(Job.last_error).where(Job.idempotency_key == kf)).scalar_one()
        record("fail:requeue_until_max_attempts_then_terminal",
               r1 == "requeued" and r2 == "requeued" and r3 == "failed"
               and (a1, a2, a3) == (1, 2, 3)
               and dead_status == "failed" and dead_error == "boom3",
               f"outcomes={r1}/{r2}/{r3} attempts={a1}/{a2}/{a3}")
    finally:
        # 清理本次运行的全部任务行
        sa.execute(delete(Job).where(Job.idempotency_key.like(f"{run_key}%")))
        sa.commit()
        sa.close()
        sb.close()

    passed = sum(1 for _, ok, _ in results if ok)
    total = len(results)
    print(f"\nRESULT: {'PASS' if passed == total else 'FAIL'} {passed}/{total}")
    for name, ok, detail in results:
        print(f"  {'PASS' if ok else 'FAIL'}  {name}  [{detail}]")
    return 0 if passed == total else 1


if __name__ == "__main__":
    raise SystemExit(main())
