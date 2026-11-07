"""P02-08 测试子进程：单次 Worker 执行 / 答案接受，供父进程在关键窗口强制终止。

stdout 只输出 MARK 行（父进程据此同步）；结构化日志走 stderr。
用法：
  python p02_08_worker_proc.py job --run RUN_ID [--lease 2] [--wait-for 10]
  python p02_08_worker_proc.py accept --run RUN_ID --question QID [--answer details]
"""

import argparse
import pathlib
import sys
import time

ROOT = pathlib.Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

from app.infrastructure.checkpointer import build_checkpointer_from_settings  # noqa: E402
from app.infrastructure.db import get_session_factory  # noqa: E402
from app.modules.answers import AnswerConflict, accept_answer  # noqa: E402
from app.modules.scheduler import claim_next_job, complete_job, release_or_fail  # noqa: E402
from app.modules.worker import execute_job  # noqa: E402


def mark(msg: str) -> None:
    print(msg, flush=True)


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("mode", choices=["job", "accept"])
    parser.add_argument("--run")
    parser.add_argument("--lease", type=int, default=2)
    parser.add_argument("--wait-for", type=int, default=10)
    parser.add_argument("--question")
    parser.add_argument("--answer", default="details")
    parser.add_argument("--owner", default=None,
                    help="真实用户 id（P03-04 起无默认测试身份）")
    args = parser.parse_args()

    saver = build_checkpointer_from_settings()
    factory = get_session_factory()
    mark("MARK ready")

    if args.mode == "accept":
        session = factory()
        try:
            result = accept_answer(session, run_id=args.run,
                                   question_id=args.question,
                                   owner_user_id=args.owner, answer=args.answer)
            mark(f"MARK accept {result['status']}")
            return 0
        except AnswerConflict:
            mark("MARK accept conflict")
            return 0
        finally:
            session.close()

    deadline = time.time() + args.wait_for
    worker_id = f"proc-{int(time.time() * 1000) % 100000}"
    while time.time() < deadline:
        session = factory()
        job = claim_next_job(session, worker_id, lease_seconds=args.lease)
        session.close()
        if job is None:
            time.sleep(0.15)
            continue
        if args.run and job.run_id != args.run:
            mark(f"MARK wrongrun {job.run_id}")
            return 2
        mark(f"MARK claimed {job.id} {job.kind} attempt={job.attempt}")
        exec_session = factory()
        try:
            outcome = execute_job(saver, exec_session, job)
        except Exception as exc:
            release_or_fail(exec_session, job.id, worker_id, job.ownership,
                            error=repr(exc))
            mark(f"MARK execerror {exc!r}")
            return 1
        finally:
            exec_session.close()
        done_session = factory()
        try:
            ok = complete_job(done_session, job.id, worker_id, job.ownership)
        finally:
            done_session.close()
        outcome_status = outcome.get("status") or outcome.get("resume_outcome")
        mark(f"MARK {'done' if ok else 'lost'} {outcome_status}")
        return 0
    mark("MARK idle")
    return 3


if __name__ == "__main__":
    raise SystemExit(main())
