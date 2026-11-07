"""Worker 执行循环：领取 → 执行 → 完成；等待用户时不占用执行槽。

- run_workflow：执行到 ask-user 的 interrupt 即任务完成（Run=waiting_user 已落库），
  等待完全持久化在问题行 + checkpoint 里，Worker 不持租约轮询、不发起任何模型/工具
  请求；恢复时由 accept_answer 产生新的 resume_run 任务；
- resume_run：按 P02-05 语义执行恢复（含 running 崩溃窗口的 checkpoint 对账）；
- conversation_run / conversation_resume（P05-03）：对话任务的 agent 图执行与
  答案恢复，语义同上（ask_user 中断 → waiting_user；答案经 accept 落库后入队恢复）；
- skill_run / skill_resume（P06-08/09）：技能固定流程的编译图执行与答案恢复，
  语义同上；运行自带内容快照，不依赖技能表存活；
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
    from app.modules.skills import runner as skill_runner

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
    if job.kind == "skill_run":
        return skill_runner.execute_skill_run_job(saver, session, job)
    if job.kind == "skill_resume":
        outcome = skill_runner.execute_skill_resume_job(saver, session, job)
        return {"resume_outcome": outcome, "run_id": payload["run_id"]}
    raise ValueError(f"未知任务类型: {job.kind}")


def _converge_orphaned_run(session: Session, run_id: str | None, error: str) -> None:
    """终态失败的任务若留下未收敛的运行（queued/running），收敛为 failed。

    执行器异常逃逸（实现缺陷或基础设施故障）时运行可能停在 running——
    不收敛会永久占用会话串行窗口（P05-05 真实链路实测发现）。
    waiting_user 不在此收敛：其恢复路径是答案幂等重放，不是任务重试。
    """
    from app.modules.runtime.records import fail_run_with_error
    from app.modules.runtime_models import Run

    if not run_id:
        return
    run = session.get(Run, run_id)
    if run is None or run.status not in ("queued", "running"):
        return
    fail_run_with_error(session, run.id, code="worker_job_failed",
                        payload={"detail": error[:180]})
    session.commit()


def reconcile_run_finished_events(*, limit: int = 10) -> list[str]:
    """补账：终态（succeeded/cancelled）运行缺 run_finished 事件时回填（P05 验收）。

    终态落库与 run_finished 发布不在同一事务（重要状态先持久化、再通知），
    进程强杀落在两者之间会永久丢失该事件——客户端从事件推导终态，
    刷新后过程组停在非终态显示。Worker 空闲时对账补写（幂等，status
    以运行行为准）。failed 不补：失败收敛的 error 事件与终态同事务落库。
    """
    from sqlalchemy import exists as sa_exists, select

    from app.modules.runtime.records import emit_event
    from app.modules.runtime_models import Run, RunEvent

    session = get_session_factory()()
    try:
        rows = session.execute(
            select(Run.id, Run.status)
            .where(Run.status.in_(("succeeded", "cancelled")))
            .where(~sa_exists(select(RunEvent.id).where(
                RunEvent.task_id == Run.id,
                RunEvent.event_type == "run_finished")))
            .order_by(Run.created_at)
            .limit(limit)
        ).all()
    finally:
        session.close()
    for run_id, status in rows:
        # F3/问题 6：与正常完成路径共用终态去重键——查后写窗口被并发补发
        # 穿过时，唯一约束兜底、冲突方复用已提交事件（不换序号重插）
        emit_event(run_id, "run_finished", run_id=run_id,
                   payload={"status": status}, dedup_key=status)
    return [run_id for run_id, _ in rows]


def run_worker_once(saver, worker_id: str, *, lease_seconds: int = 60,
                    session: Session | None = None) -> dict:
    """领取并执行一个任务；无任务返回 idle。等待用户的运行不阻塞本函数。"""
    own = session is None
    session = session or get_session_factory()()
    try:
        job = claim_next_job(session, worker_id, lease_seconds=lease_seconds)
        if job is None:
            return {"status": "idle"}
        # 领取后立即固化标识字段：失败路径的 rollback() 会使实例过期，行若已被
        # 外部删除（清库/重置竞态，P06 演示 worker 实测撞过），过期实例的属性
        # 刷新会抛 ObjectDeletedError 逃逸出错误处理、杀死 Worker 循环。
        job_id, ownership, kind = job.id, job.ownership, job.kind
        run_id = job.run_id
        try:
            outcome = execute_job(saver, session, job)
        except Exception as exc:
            session.rollback()  # 执行器可能留下失败事务，释放前先清理
            disposition = release_or_fail(session, job_id, worker_id, ownership,
                                          error=repr(exc))
            if disposition == "failed":
                _converge_orphaned_run(session, run_id, repr(exc))
            return {"status": "error", "job_id": job_id, "kind": kind,
                    "disposition": disposition, "error": repr(exc)}
        done = complete_job(session, job_id, worker_id, ownership)
        return {"status": "done" if done else "lost", "job_id": job_id,
                "kind": kind, "outcome": outcome}
    finally:
        if own:
            session.close()
