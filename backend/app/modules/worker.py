"""Worker 执行循环：领取 → 执行 → 完成；等待用户时不占用执行槽。

- run_workflow：执行到 ask-user 的 interrupt 即任务完成（Run=waiting_user 已落库），
  等待完全持久化在问题行 + checkpoint 里，Worker 不持租约轮询、不发起任何模型/工具
  请求；恢复时由 accept_answer 产生新的 resume_run 任务；
- resume_run：按 P02-05 语义执行恢复（含 running 崩溃窗口的 checkpoint 对账）；
- conversation_run / conversation_resume（P05-03）：对话任务的 agent 图执行与
  答案恢复，语义同上（ask_user 中断 → waiting_user；答案经 accept 落库后入队恢复）；
- 执行异常：release_or_fail 按 attempt 重排队；Worker 进程崩溃后任务随租约失效被
  其他 Worker 接管（P02-02），图执行与问题/事件写入均幂等（P02-03/04）。
"""

from __future__ import annotations

import json

from sqlalchemy.orm import Session

from app.infrastructure.db import get_session_factory
from app.modules import minimal_flow as flow
from app.modules.answers import execute_resume_job
from app.modules.scheduler import (
    claim_next_job,
    complete_job,
    enqueue_job,
    release_or_fail,
)


def enqueue_run(*, order_id: int, actor_user: str) -> str:
    """创建运行并入队执行任务（幂等键 run:{run_id}）。"""
    run_id = flow.create_run(order_id=order_id, actor_user=actor_user)
    session = get_session_factory()()
    try:
        enqueue_job(
            session,
            kind="run_workflow",
            payload=json.dumps(
                {"run_id": run_id, "order_id": order_id, "actor_user": actor_user},
                ensure_ascii=False),
            run_id=run_id,
            idempotency_key=f"run:{run_id}",
        )
    finally:
        session.close()
    return run_id


def execute_job(saver, session: Session, job) -> dict:
    """按任务类型分发执行。"""
    from app.modules.conversations import agent_runner

    payload = json.loads(job.payload)
    if job.kind == "run_workflow":
        return flow.start_run(saver, run_id=payload["run_id"])
    if job.kind == "resume_run":
        outcome = execute_resume_job(saver, session, job)
        return {"resume_outcome": outcome, "run_id": payload["run_id"]}
    if job.kind == "conversation_run":
        return agent_runner.start_conversation_run(saver, session, payload["run_id"])
    if job.kind == "conversation_resume":
        outcome = agent_runner.execute_conversation_resume_job(saver, session, job)
        return {"resume_outcome": outcome, "run_id": payload["run_id"]}
    raise ValueError(f"未知任务类型: {job.kind}")


def _converge_orphaned_run(session: Session, job, error: str) -> None:
    """终态失败的任务若留下未收敛的运行（queued/running），收敛为 failed。

    执行器异常逃逸（实现缺陷或基础设施故障）时运行可能停在 running——
    不收敛会永久占用会话串行窗口（P05-05 真实链路实测发现）。
    waiting_user 不在此收敛：其恢复路径是答案幂等重放，不是任务重试。
    """
    from app.modules.runtime.records import fail_run_with_error
    from app.modules.runtime_models import Run

    if not job.run_id:
        return
    run = session.get(Run, job.run_id)
    if run is None or run.status not in ("queued", "running"):
        return
    fail_run_with_error(session, run.id, code="worker_job_failed",
                        payload={"detail": error[:180]})
    session.commit()


def run_worker_once(saver, worker_id: str, *, lease_seconds: int = 60,
                    session: Session | None = None) -> dict:
    """领取并执行一个任务；无任务返回 idle。等待用户的运行不阻塞本函数。"""
    own = session is None
    session = session or get_session_factory()()
    try:
        job = claim_next_job(session, worker_id, lease_seconds=lease_seconds)
        if job is None:
            return {"status": "idle"}
        try:
            outcome = execute_job(saver, session, job)
        except Exception as exc:
            session.rollback()  # 执行器可能留下失败事务，释放前先清理
            disposition = release_or_fail(session, job.id, worker_id, job.ownership,
                                          error=repr(exc))
            if disposition == "failed":
                _converge_orphaned_run(session, job, repr(exc))
            return {"status": "error", "job_id": job.id, "kind": job.kind,
                    "disposition": disposition, "error": repr(exc)}
        done = complete_job(session, job.id, worker_id, job.ownership)
        return {"status": "done" if done else "lost", "job_id": job.id,
                "kind": job.kind, "outcome": outcome}
    finally:
        if own:
            session.close()
