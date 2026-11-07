"""P02-05 答案接受与恢复执行：同一应用事务、窗口重试与对账、有效 interrupt 校验。

- `accept_answer`：行锁问题行 → 校验归属/状态/答案规范 → 问题置 answered + 写入
  resume_run 恢复任务（幂等键 resume:{question_id}）**同一事务一次提交**；
  同答案重复提交=幂等成功不产生第二个任务；不同答案=冲突拒绝。
  P03-05：接受/取消前复查执行上下文（get_actor_scope）——账号停用或授权收回
  即拒绝（AnswerRejected），等待中的运行保持可恢复（冻结而非销毁）。
- `execute_resume_job`：Worker 侧执行恢复任务。只有"有效 interrupt"才恢复：
  checkpoint 存在、停在 ask 节点、待恢复 interrupt 的问题与目标任务一致；
  Run 已 succeeded=任务效果已达成（重复提交不重复推进，直接完成）；
  interrupt 失效（checkpoint 丢失/无待恢复项/问题不匹配）= fail-closed：
  Run 置 failed + error 事件，任务终态失败，不伪造成功。
  P03-05：恢复执行前复查执行上下文——停用/授权收回后不能借 checkpoint 继续，
  Run 置 failed + error=actor_unavailable（同 invalid_interrupt 的 fail-closed 语义）。
"""

from __future__ import annotations

import datetime as dt
import json
import uuid

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.modules import minimal_flow as flow
from app.modules.jobs_models import Job
from app.modules.ownership import ensure_owned
from app.modules.runtime_models import Run, RunEvent, UserQuestion
from app.modules.scheduler import enqueue_job_in_tx
from app.modules.tools.authorization import get_actor_scope

CHOICES = flow.ASK_CHOICES

# 答案值上限（F4/问题 22）：文本沿用 2000 字符；结构化值按序列化后长度限幅
ANSWER_TEXT_MAX_CHARS = 2000
ANSWER_JSON_MAX_CHARS = 8192


class AnswerConflict(Exception):
    """同一问题提交了不同的答案。"""


class AnswerRejected(Exception):
    """问题/运行状态不允许接受该答案。"""


def answer_value_equal(a, b) -> bool:
    """答案值等价判定（F4/决策 6）：布尔与数字是不同值（True != 1）。"""
    if isinstance(a, bool) != isinstance(b, bool):
        return False
    return a == b


def guard_answer_size(answer) -> None:
    """受限 JSON 答案的统一大小守卫（conversations.service 与 skills.runner 共用）。"""
    import json as _json

    if isinstance(answer, str):
        if len(answer) > ANSWER_TEXT_MAX_CHARS:
            raise ValueError(f"答案长度超过 {ANSWER_TEXT_MAX_CHARS} 字符上限")
        return
    try:
        text = _json.dumps(answer, ensure_ascii=False)
    except (TypeError, ValueError):
        raise ValueError("答案必须是合法 JSON 值") from None
    if len(text) > ANSWER_JSON_MAX_CHARS:
        raise ValueError(f"答案内容超过 {ANSWER_JSON_MAX_CHARS} 字符上限")


def load_run(session: Session, run_id: str) -> Run:
    return session.execute(select(Run).where(Run.id == run_id)).scalar_one()


def accept_answer(
    session: Session,
    *,
    run_id: str,
    question_id: str,
    owner_user_id: str,
    answer: str,
) -> dict:
    """接受答案：问题置 answered + 恢复任务入队，同一事务提交。"""
    question = session.execute(
        select(UserQuestion).where(UserQuestion.id == question_id).with_for_update()
    ).scalar_one_or_none()
    if question is None:
        raise AnswerRejected("问题不存在")
    if question.run_id != run_id:
        raise AnswerRejected("问题不属于该运行")
    ensure_owned(
        owner_user_id=question.owner_user_id, actor_user_id=owner_user_id,
        what="问题", exc_factory=AnswerRejected,
    )
    # P03-05：提交答案前复查执行上下文——停用/授权收回即拒绝，问题保持 open，
    # 重新启用后同一运行仍可回答（冻结而非销毁）
    if get_actor_scope(owner_user_id) is None:
        raise AnswerRejected("账号已停用或授权已收回，不能提交答案")
    if answer not in CHOICES:
        raise AnswerRejected(f"答案必须是 {CHOICES} 之一")

    if question.status == "answered":
        if question.answer == {"value": answer}:
            return {"status": "duplicate", "question_id": question_id}
        raise AnswerConflict("该问题已用不同答案回答")

    run = session.execute(select(Run).where(Run.id == run_id).with_for_update()).scalar_one()
    ensure_owned(
        owner_user_id=run.owner_user_id, actor_user_id=owner_user_id,
        what="运行", exc_factory=AnswerRejected,
    )
    if run.status != "waiting_user":
        raise AnswerRejected(f"运行状态 {run.status} 不可接受答案")

    # 同一事务：问题 answered + 恢复任务（幂等键保证重试不重复入队）
    session.execute(
        UserQuestion.__table__.update()
        .where(UserQuestion.id == question_id)
        .values(status="answered", answer={"value": answer},
                answered_at=dt.datetime.utcnow())
    )
    job = enqueue_job_in_tx(
        session,
        kind="resume_run",
        payload=json.dumps({"run_id": run_id, "question_id": question_id, "answer": answer},
                           ensure_ascii=False),
        run_id=run_id,
        idempotency_key=f"resume:{question_id}",
    )
    session.commit()
    return {"status": "accepted", "question_id": question_id, "job_id": job.id}


def cancel_run(session: Session, *, run_id: str, owner_user_id: str) -> dict:
    """取消等待用户的运行：旧问题失效、待执行恢复任务作废、终态不可取消。

    与 accept_answer 以相同顺序加锁（先问题行、后运行行），竞态串行化后恰有一个有效结果：
    - 先取消：问题 open→cancelled，accept 被拒；resume 任务直接置 cancelled 不再被领取；
    - 先回答：问题已 answered，取消被拒（答案已形成有效结果，恢复任务照常执行）。
    """
    questions = session.execute(
        select(UserQuestion).where(UserQuestion.run_id == run_id).with_for_update()
    ).scalars().all()
    if not questions:
        raise AnswerRejected("运行没有可取消的等待问题")
    for q in questions:
        ensure_owned(
            owner_user_id=q.owner_user_id, actor_user_id=owner_user_id,
            what="运行", exc_factory=AnswerRejected,
        )
    # P03-05：取消前复查执行上下文（与 accept 同一冻结语义）
    if get_actor_scope(owner_user_id) is None:
        raise AnswerRejected("账号已停用或授权已收回，不能取消运行")
    # F2/问题 2：只把当前仍开放的问题视为可取消对象——历史已答问题不阻止
    # 取消。开放问题已全部消失而已答问题存在 = 答案刚被受理（恢复任务排队
    # 中），此时取消不再生效（先回答者获胜）。
    if (not any(q.status == "open" for q in questions)
            and any(q.status == "answered" for q in questions)):
        raise AnswerRejected("问题已回答，取消不再生效")

    run = session.execute(select(Run).where(Run.id == run_id).with_for_update()).scalar_one()
    ensure_owned(
        owner_user_id=run.owner_user_id, actor_user_id=owner_user_id,
        what="运行", exc_factory=AnswerRejected,
    )
    if run.status == "cancelled":
        # 首次取消已生效（问题已 cancelled），重复取消幂等返回。
        return {"status": "duplicate"}
    if run.status in ("succeeded", "failed"):
        raise AnswerRejected(f"终态 {run.status} 不可取消")
    if run.status != "waiting_user":
        raise AnswerRejected(f"运行状态 {run.status} 不可取消")

    session.execute(
        UserQuestion.__table__.update()
        .where(UserQuestion.run_id == run_id, UserQuestion.status == "open")
        .values(status="cancelled")
    )
    session.execute(
        Run.__table__.update().where(Run.id == run_id).values(
            status="cancelled", finished_at=dt.datetime.utcnow())
    )
    # 未领取的恢复任务作废（领取中的由 Worker 侧状态校验拒绝）
    session.execute(
        Job.__table__.update()
        .where(Job.run_id == run_id, Job.status == "queued")
        .values(status="cancelled", lease_expires_at=None)
    )
    seq = (session.execute(
        select(RunEvent.sequence).where(RunEvent.task_id == run_id)
        .order_by(RunEvent.sequence.desc()).limit(1)
    ).scalar() or 0) + 1
    session.add(RunEvent(
        id=uuid.uuid4().hex, task_id=run_id, run_id=run_id, sequence=seq,
        event_type="run_finished", payload={"status": "cancelled"},
        dedup_key="cancelled",  # F3/问题 6：完成事件去重键（约束兜底）
    ))
    session.commit()
    if run.parent_task_id:
        # P06-11：直接取消子运行（ask 暂停窗口）→ 幂等唤醒等待中的父任务；
        # 函数级导入避免 answers ↔ skills.runner 循环依赖。
        from app.modules.skills.runner import child_result_envelope, wake_parent
        wake_parent(run.parent_task_id, child_result_envelope(run_id))
    return {"status": "cancelled"}


def _pending_interrupt(app, run_id: str, question_id: str):
    """读取 checkpoint 待恢复项；返回匹配 question 的 interrupt，否则 None。"""
    return flow.pending_interrupt(app, run_id, question_id)


def execute_resume_job(saver, session: Session, job: Job) -> str:
    """执行 resume_run 任务。

    返回 executed / already_done / cancelled / failed_noop / invalid_interrupt。

    崩溃窗口对账（P02-07/08）：Run 处于 running 说明上次恢复执行被中断——
    按 checkpoint 实际进度收敛：答案未被消费 → 幂等重放 resume；
    图已完成未落库 → 收敛 succeeded；图停在中途 → 从 checkpoint 续跑。
    """
    payload = json.loads(job.payload)
    run_id: str = payload["run_id"]
    question_id: str = payload["question_id"]
    answer: str = payload["answer"]

    run = session.execute(select(Run).where(Run.id == run_id)).scalar_one()
    if run.status == "succeeded":
        return "already_done"  # 上次执行已完成运行（窗口重试），不重复推进
    if run.status == "cancelled":
        return "cancelled"  # 取消已作废该恢复（如任务在取消前已被领取），无事可做
    if run.status == "failed":
        return "failed_noop"  # 已按 invalid_interrupt 终态失败，不再推进

    # P03-05：恢复执行前复查执行上下文——停用/授权收回后不能借 checkpoint 继续：
    # 运行终态失败（error=actor_unavailable），绝不伪造成功，也不静默挂起
    if get_actor_scope(run.owner_user_id) is None:
        flow.fail_run_with_error(session, run_id, code="actor_unavailable",
                                 payload={"question_id": question_id})
        session.commit()
        return "actor_unavailable"

    app = flow.build_flow(saver)
    pending = _pending_interrupt(app, run_id, question_id)

    if run.status == "waiting_user":
        if pending is None:
            # fail-closed：checkpoint 丢失/无待恢复项/问题不匹配 —— 不允许恢复
            flow.fail_run_with_error(session, run_id, code="invalid_interrupt",
                                     payload={"question_id": question_id})
            session.commit()
            return "invalid_interrupt"
        flow.resume_run(saver, run_id=run_id, answer=answer)
        return "executed"

    if run.status != "running":
        raise AnswerRejected(f"运行状态 {run.status} 不可恢复")

    # running：上次恢复执行被中断的窗口 —— 与 checkpoint 对账后收敛
    if pending is not None:
        # 答案未被图消费：幂等重放 resume（节点/事件/落库均幂等）
        flow.resume_run(saver, run_id=run_id, answer=answer)
        return "executed"
    final = flow.read_final(saver, run_id)
    if final is not None:
        # 图已完成、状态未落库：收敛 succeeded
        flow.finalize_run(run_id, final)
        return "executed"
    # 图停在中途（如 load-details 执行中崩溃）：从 checkpoint 续跑到完成
    flow.continue_run(saver, run_id=run_id)
    return "executed"
