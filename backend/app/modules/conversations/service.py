"""P05-03 会话服务：建会话、提交消息（同会话任务串行）、接受问题答案、停止任务。

- 提交在会话行锁内完成四件事（同一事务一次提交）：写 user 消息、建
  kind=conversation_task 的 Run（queued）、首条消息命名会话、入队
  conversation_run 任务（幂等键 convrun:{run_id}）；
- 串行规则：会话存在非终态运行（queued/running/waiting_user）即拒绝新提交
  （ConversationBusy）——等待回答时在输入框里打字提交是"下一轮对话"而非答案，
  不会误答问题；答案只能经 accept_conversation_answer 提交；
- 答案接受与 P02-05 同语义：行锁问题行 → 归属/状态/choices 校验 → 问题置
  answered + conversation_resume 任务入队，同一事务提交；同答案重复=幂等成功，
  不同答案=冲突。P03-05：提交答案前复查执行上下文（停用/授权收回即拒绝）。
- 停止（P05-07）：与答案接受以相同顺序加锁（先问题行、后运行行），竞态串行化
  后恰有一方生效。waiting_user/queued 直接终态 cancelled（开放问题失效、
  未领取任务作废）；running 只落取消请求（cancel_requested_at），由执行器在
  节点边界收敛 cancelled——返回 stopping。取消传播：未终态子运行
  （parent_task_id 指向本任务）一并按同规则处理。
"""

from __future__ import annotations

import datetime as dt
import json
import uuid

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.infrastructure.errors import AppError, NotFoundError, ValidationAppError
from app.modules import answers
from app.modules.answers import answer_value_equal
from app.modules.conversations.models import Conversation, ConversationMessage
from app.modules.jobs_models import Job
from app.modules.ownership import ensure_owned
from app.modules.runtime_models import Run, RunEvent, UserQuestion
from app.modules.runtime.records import question_action_summary
from app.modules.scheduler import enqueue_job_in_tx
from app.modules.tools.authorization import get_actor_scope, require_actor_scope

CONVERSATION_RUN_KIND = "conversation_task"
CONVERSATION_RUN_JOB = "conversation_run"
CONVERSATION_RESUME_JOB = "conversation_resume"

ACTIVE_RUN_STATUSES = ("queued", "running", "waiting_user")
TERMINAL_RUN_STATUSES = ("succeeded", "cancelled", "failed")


class ConversationBusy(AppError):
    """同一会话存在进行中的任务，不能提交下一轮。"""

    status_code = 409
    code = "conversation_busy"


class AnswerRejected(AppError):
    """问题/运行状态不允许接受该答案。"""

    status_code = 400
    code = "answer_rejected"


class AnswerConflict(AppError):
    """同一问题提交了不同的答案。"""

    status_code = 409
    code = "answer_conflict"


class StopRejected(AppError):
    """运行状态不允许停止（已以其他方式结束）。"""

    status_code = 400
    code = "stop_rejected"


def create_conversation(session: Session, *, owner_user_id: str,
                        title: str | None = None) -> Conversation:
    """建会话；执行上下文不可解析（停用/无授权）即拒绝。"""
    require_actor_scope(owner_user_id)
    conversation = Conversation(
        id=uuid.uuid4().hex, owner_user_id=owner_user_id, title=title)
    session.add(conversation)
    session.commit()
    return conversation


def load_conversation(session: Session, conversation_id: str, *,
                      owner_user_id: str, for_update: bool = False) -> Conversation:
    query = select(Conversation).where(Conversation.id == conversation_id)
    if for_update:
        query = query.with_for_update()
    conversation = session.execute(query).scalar_one_or_none()
    if conversation is None:
        raise NotFoundError("会话不存在")
    ensure_owned(
        owner_user_id=conversation.owner_user_id, actor_user_id=owner_user_id,
        what="会话", exc_factory=AnswerRejected,
    )
    return conversation


def submit_message(session: Session, *, conversation_id: str, owner_user_id: str,
                   content: str) -> dict:
    """提交一轮对话：串行校验 + user 消息 + conversation_task 运行 + 执行任务入队。

    拒绝（含串行冲突）即回滚：会话行锁不泄漏给调用方，避免阻塞后续任务。
    """
    try:
        return _submit_message(session, conversation_id=conversation_id,
                               owner_user_id=owner_user_id, content=content)
    except AppError:
        session.rollback()
        raise


def _submit_message(session: Session, *, conversation_id: str, owner_user_id: str,
                    content: str) -> dict:
    text = (content or "").strip()
    if not text:
        raise ValidationAppError("消息内容不能为空")
    require_actor_scope(owner_user_id)

    conversation = load_conversation(session, conversation_id,
                                     owner_user_id=owner_user_id, for_update=True)
    # 只认 conversation_task 本身占会话；子运行（run_workflow 发起）虽带
    # conversation_id 血缘，但由父任务管辖，不构成会话级串行约束（P06-10）。
    active = session.execute(
        select(Run).where(
            Run.conversation_id == conversation_id,
            Run.kind == CONVERSATION_RUN_KIND,
            Run.status.in_(ACTIVE_RUN_STATUSES),
        ).order_by(Run.created_at.desc()).limit(1)
    ).scalar_one_or_none()
    if active is not None:
        raise ConversationBusy(
            "当前对话任务仍在进行中，完成或停止后再提交下一轮",
            detail=f"run_status={active.status}")

    run_id = uuid.uuid4().hex
    session.add(Run(
        id=run_id, kind=CONVERSATION_RUN_KIND, status="queued", mode="formal",
        owner_user_id=owner_user_id, conversation_id=conversation_id,
        inputs={"conversation_id": conversation_id, "user_text": text},
    ))
    session.flush()  # Run 先落（消息的 run_id 外键依赖它存在）
    message = ConversationMessage(
        conversation_id=conversation_id, role="user", content=text, run_id=run_id)
    session.add(message)
    session.flush()  # 取自增 id 作为返回凭据
    if conversation.title is None:
        conversation.title = text[:50]
    job = enqueue_job_in_tx(
        session,
        kind=CONVERSATION_RUN_JOB,
        payload=json.dumps({"run_id": run_id, "conversation_id": conversation_id},
                           ensure_ascii=False),
        run_id=run_id,
        idempotency_key=f"convrun:{run_id}",
    )
    session.commit()
    return {"conversation_id": conversation_id, "run_id": run_id,
            "message_id": message.id, "job_id": job.id}


def list_messages(session: Session, conversation_id: str, *,
                  owner_user_id: str) -> list[ConversationMessage]:
    load_conversation_owned(session, conversation_id, owner_user_id=owner_user_id)
    return list(session.execute(
        select(ConversationMessage)
        .where(ConversationMessage.conversation_id == conversation_id)
        .order_by(ConversationMessage.id)
    ).scalars())


def accept_conversation_answer(session: Session, *, conversation_id: str,
                               question_id: str, owner_user_id: str,
                               answer) -> dict:
    """接受对话问题的答案：问题 answered + 恢复任务入队，同一事务提交。

    答案只经本入口生效——普通消息提交（含输入框草稿内容）不构成答案。
    非接受路径（重复/拒绝/冲突）即回滚：问题与运行行锁立刻释放，
    恢复任务随后要更新运行行，持锁返回会把它阻塞到锁等待超时。
    """
    try:
        return _accept_conversation_answer(
            session, conversation_id=conversation_id, question_id=question_id,
            owner_user_id=owner_user_id, answer=answer)
    except AppError:
        session.rollback()
        raise


def _accept_conversation_answer(session: Session, *, conversation_id: str,
                                question_id: str, owner_user_id: str,
                                answer) -> dict:
    from app.modules.answers import guard_answer_size

    question = session.execute(
        select(UserQuestion).where(UserQuestion.id == question_id).with_for_update()
    ).scalar_one_or_none()
    if question is None:
        raise AnswerRejected("问题不存在")
    if get_actor_scope(owner_user_id) is None:
        raise AnswerRejected("账号已停用或授权已收回，不能提交答案")
    ensure_owned(
        owner_user_id=question.owner_user_id, actor_user_id=owner_user_id,
        what="问题", exc_factory=AnswerRejected,
    )

    run = session.execute(
        select(Run).where(Run.id == question.run_id).with_for_update()
    ).scalar_one()
    if run.conversation_id != conversation_id:
        raise AnswerRejected("问题不属于该会话")
    ensure_owned(
        owner_user_id=run.owner_user_id, actor_user_id=owner_user_id,
        what="运行", exc_factory=AnswerRejected,
    )

    # F4/决策 8：历史确认问题缺动作快照——同意没有可执行依据，只读口径
    # 拒绝（拒绝/停止不受影响）。不能借新界面获得执行权限。
    if (question.kind == "confirmation" and answer is True
            and not question.action):
        raise AnswerRejected(
            "该确认问题缺少动作快照（历史数据），无法执行确认；可拒绝或停止运行")
    # F4/问题 22：受限 JSON 值统一大小守卫（文本 2000，结构化 8K）
    try:
        guard_answer_size(answer)
    except ValueError as exc:
        raise AnswerRejected(str(exc)) from None

    if run.kind != CONVERSATION_RUN_KIND:
        # 对话内 run_workflow 子技能运行的问题（P06-10）：运行记录页与对话内
        # 表单都提交到会话答案端点，但恢复必须走技能通道——skill_resume 在
        # 技能图/线程（skill-run-*）上重放，误入对话恢复会在空线程上以
        # invalid_interrupt 失败（P07 验收实测发现）。答案按原始类型交技能侧
        # 按声明校验（F4：字符串不再隐式转型）；确认题在此先做布尔校验，
        # 并把技能侧异常映射为本层错误类（HTTP 统一 400/409 信封）。
        from app.modules.skills.runner import accept_skill_answer

        if question.kind == "confirmation" and not isinstance(answer, bool):
            raise AnswerRejected("确认答案必须是布尔值（true/false）")
        try:
            return accept_skill_answer(
                session, run_id=run.id, question_id=question_id,
                owner_user_id=owner_user_id, answer=answer)
        except answers.AnswerConflict as exc:
            raise AnswerConflict(str(exc)) from None
        except answers.AnswerRejected as exc:
            raise AnswerRejected(str(exc)) from None

    # 对话本体问题（text/choice + F4 共享确认 confirmation）：按声明校验
    if question.kind == "confirmation":
        if not isinstance(answer, bool):
            raise AnswerRejected("确认答案必须是布尔值（true/false）")
        value = answer
    else:
        if not isinstance(answer, str):
            raise AnswerRejected("答案必须是字符串")
        value = answer.strip()
        choices = ((question.options or {}).get("choices")) if question.options else None
        if choices:
            if value not in choices:
                raise AnswerRejected(f"答案必须是 {choices} 之一")
        elif not value:
            raise AnswerRejected("答案不能为空")

    if question.status == "answered":
        same = answer_value_equal((question.answer or {}).get("value"), value)
        session.rollback()  # 只读判定：立即释放问题/运行行锁
        if same:
            return {"status": "duplicate", "question_id": question_id}
        raise AnswerConflict("该问题已用不同答案回答")
    if question.status != "open":
        raise AnswerRejected(f"问题状态 {question.status} 不可接受答案")
    if run.status != "waiting_user":
        raise AnswerRejected(f"运行状态 {run.status} 不可接受答案")

    session.execute(
        UserQuestion.__table__.update()
        .where(UserQuestion.id == question_id)
        .values(status="answered", answer={"value": value},
                answered_at=dt.datetime.utcnow())
    )
    job = enqueue_job_in_tx(
        session,
        kind=CONVERSATION_RESUME_JOB,
        payload=json.dumps(
            {"run_id": run.id, "question_id": question_id, "answer": value},
            ensure_ascii=False),
        run_id=run.id,
        idempotency_key=f"convresume:{question_id}",
    )
    session.commit()
    return {"status": "accepted", "question_id": question_id, "job_id": job.id}


# ---------------------------------------------------------------- 停止（P05-07）


def _next_sequence(session: Session, task_id: str) -> int:
    return (session.execute(
        select(func.max(RunEvent.sequence)).where(RunEvent.task_id == task_id)
    ).scalar_one() or 0) + 1


def _cancel_locked_run(session: Session, run: Run) -> str:
    """取消已持行锁的非终态运行：按状态直接终态或落取消请求。

    返回 cancelled（已终态取消）或 stopping（running 已落请求，等节点边界收敛）。
    等待问题失效、未领取任务作废、run_finished(cancelled) 先落库再返回——
    对外推送一律以已落库事件为源。
    """
    if run.status == "cancelled":
        return "cancelled"  # 重复停止幂等
    if run.status in ("succeeded", "failed"):
        raise StopRejected(f"运行已结束（{run.status}），不能停止")
    if run.status == "running":
        # 执行器持有图执行权：只落请求，节点边界（含恢复点）收敛 cancelled。
        # 竞态关闭：若执行器正要转入 waiting_user，_after_invoke 会复查本列。
        run.cancel_requested_at = dt.datetime.utcnow()
        session.commit()
        return "stopping"
    # queued / waiting_user：无执行器持权，事务内直接终态
    session.execute(
        UserQuestion.__table__.update()
        .where(UserQuestion.run_id == run.id, UserQuestion.status == "open")
        .values(status="cancelled")
    )
    session.execute(
        Job.__table__.update()
        .where(Job.run_id == run.id, Job.status == "queued")
        .values(status="cancelled", lease_expires_at=None)
    )
    session.execute(
        Run.__table__.update().where(Run.id == run.id).values(
            status="cancelled", cancel_requested_at=dt.datetime.utcnow(),
            waiting_on_run_id=None,  # 终态不再等待任何子运行（P06-10）
            finished_at=dt.datetime.utcnow())
    )
    session.add(RunEvent(
        id=uuid.uuid4().hex, task_id=run.id, run_id=run.id,
        sequence=_next_sequence(session, run.id),
        event_type="run_finished", payload={"status": "cancelled"},
        dedup_key="cancelled",  # F3/问题 6：完成事件去重键（约束兜底）
    ))
    session.commit()
    return "cancelled"


def _cancel_child_runs(session: Session, parent_run: Run) -> dict[str, str]:
    """取消传播：parent_task_id 指向本任务的未终态子运行一并处理。

    返回 {run_id: cancelled|stopping}。子运行按同规则处理：waiting_user/queued
    直接终态，running 落请求。深度优先（子运行不会再有子运行的环——
    建链时校验，此处只做终止传播不做环检测）。
    """
    outcomes: dict[str, str] = {}
    children = session.execute(
        select(Run).where(
            Run.parent_task_id == parent_run.id,
            Run.status.in_(ACTIVE_RUN_STATUSES),
        ).order_by(Run.created_at)
    ).scalars().all()
    for child in children:
        locked = session.execute(
            select(Run).where(Run.id == child.id).with_for_update()
        ).scalar_one()
        if locked.status in TERMINAL_RUN_STATUSES:
            continue  # 与查询间竞态：以持锁读到的状态为准
        outcomes[locked.id] = _cancel_locked_run(session, locked)
    return outcomes


def stop_conversation(session: Session, *, conversation_id: str,
                      owner_user_id: str) -> dict:
    """停止会话当前任务：取消传播至未终态子运行。

    与 accept_conversation_answer 以相同顺序加锁（先问题行、后运行行），
    取消与回答竞态串行化后恰有一方生效（P02-06 语义在会话层的对应）。
    """
    try:
        return _stop_conversation(session, conversation_id=conversation_id,
                                  owner_user_id=owner_user_id)
    except AppError:
        session.rollback()
        raise


def _stop_conversation(session: Session, *, conversation_id: str,
                       owner_user_id: str) -> dict:
    conversation = load_conversation(session, conversation_id,
                                     owner_user_id=owner_user_id)
    active = _active_run(session, conversation_id)
    if active is None:
        raise StopRejected("会话没有进行中的任务")

    # 锁序与答案接受一致：先该运行的问题行，后运行行。
    # populate_existing：锁定的行状态必须以数据库为准（另一请求可能刚提交
    # 答案），identity map 里的旧对象不可作为判定依据。
    questions = session.execute(
        select(UserQuestion).where(UserQuestion.run_id == active.id)
        .with_for_update().execution_options(populate_existing=True)
    ).scalars().all()
    for q in questions:
        ensure_owned(owner_user_id=q.owner_user_id, actor_user_id=owner_user_id,
                     what="问题", exc_factory=AnswerRejected)
    run = session.execute(
        select(Run).where(Run.id == active.id)
        .with_for_update().execution_options(populate_existing=True)
    ).scalar_one()
    ensure_owned(owner_user_id=run.owner_user_id, actor_user_id=owner_user_id,
                 what="运行", exc_factory=AnswerRejected)
    # F2/问题 2：只把当前仍开放的问题视为可取消对象——历史已答问题不阻止
    # 停止（连续提问/等待子运行都可停）。仅当运行在等答案、开放问题已不存在
    # 而已答问题刚出现（答案已受理、恢复任务排队中）时拒绝：先回答者获胜。
    if (run.status == "waiting_user" and run.waiting_on_run_id is None
            and not any(q.status == "open" for q in questions)
            and any(q.status == "answered" for q in questions)):
        raise StopRejected("答案已提交，运行正在继续，稍后可再停止")

    outcome = _cancel_locked_run(session, run)
    children = _cancel_child_runs(session, run)
    return {"conversation_id": conversation_id, "run_id": run.id,
            "status": outcome, "child_runs": children}


def stop_run(session: Session, *, run_id: str, owner_user_id: str) -> dict:
    """运行级停止（R3.6 运行记录页取消入口）：本人运行，语义与会话停止一致。

    待确认（waiting_user 含开放问题）与等待运行（queued）即时终态取消，
    running 受理为 stopping（节点边界收敛）；确认、拒绝走答案端点，
    取消走本入口，三者语义分离。锁序与 stop_conversation 相同（先问题行、
    后运行行）；取消传播未终态子运行；本运行是子运行且即时终态时入队
    父唤醒（无 Worker 收敛路径，父不能永远等一个已取消的子）。
    """
    try:
        return _stop_run(session, run_id=run_id, owner_user_id=owner_user_id)
    except AppError:
        session.rollback()
        raise


def _stop_run(session: Session, *, run_id: str, owner_user_id: str) -> dict:
    # 锁序与 accept/stop 一致：先该运行的问题行，后运行行；populate_existing
    # 保证锁定的行以数据库为准（另一请求可能刚提交答案）。
    questions = session.execute(
        select(UserQuestion).where(UserQuestion.run_id == run_id)
        .with_for_update().execution_options(populate_existing=True)
    ).scalars().all()
    run = session.execute(
        select(Run).where(Run.id == run_id)
        .with_for_update().execution_options(populate_existing=True)
    ).scalar_one_or_none()
    if run is None or run.owner_user_id != owner_user_id:
        raise NotFoundError("运行不存在")
    for q in questions:
        ensure_owned(owner_user_id=q.owner_user_id, actor_user_id=owner_user_id,
                     what="问题", exc_factory=AnswerRejected)
    # 与 stop_conversation 同窗口拒绝：答案已受理、恢复任务排队中，先答者获胜
    if (run.status == "waiting_user" and run.waiting_on_run_id is None
            and not any(q.status == "open" for q in questions)
            and any(q.status == "answered" for q in questions)):
        raise StopRejected("答案已提交，运行正在继续，稍后可再停止")
    parent_id = run.parent_task_id
    outcome = _cancel_locked_run(session, run)
    children = _cancel_child_runs(session, run)
    if parent_id and outcome == "cancelled":
        # 即时终态没有 Worker 收敛路径：父唤醒在这里入队（幂等键防重复）。
        # running → stopping 的收敛由 _finalize_cancelled 负责父唤醒。
        from app.modules.skills import runner as skill_runner

        skill_runner.wake_parent(parent_id, skill_runner.child_result_envelope(run_id))
    return {"run_id": run_id, "status": outcome, "child_runs": children}


# ---------------------------------------------------------------- 读取与快照（P05-04）


def load_conversation_owned(session: Session, conversation_id: str, *,
                            owner_user_id: str) -> Conversation:
    """读取用归属校验：不存在与他人会话同样 404，不泄露存在性。"""
    conversation = session.execute(
        select(Conversation).where(Conversation.id == conversation_id)
    ).scalar_one_or_none()
    if conversation is None or conversation.owner_user_id != owner_user_id:
        raise NotFoundError("会话不存在")
    return conversation


def load_run_owned(session: Session, run_id: str, *,
                   owner_user_id: str) -> Run:
    """读取用归属校验：不存在与他人运行同样 404。"""
    run = session.execute(
        select(Run).where(Run.id == run_id)
    ).scalar_one_or_none()
    if run is None or run.owner_user_id != owner_user_id:
        raise NotFoundError("运行不存在")
    return run


def run_summary(run: Run) -> dict:
    return {
        "run_id": run.id, "conversation_id": run.conversation_id,
        "kind": run.kind, "status": run.status,
        "error": run.error, "output": run.output,
        "created_at": run.created_at.isoformat() if run.created_at else None,
        "finished_at": run.finished_at.isoformat() if run.finished_at else None,
    }


def question_summary(question: UserQuestion) -> dict:
    return {
        "question_id": question.id, "run_id": question.run_id,
        "node_id": question.node_id, "kind": question.kind,
        "question": question.question_text, "options": question.options,
        "response_schema": question.response_schema,
        "action": question_action_summary(question.action),  # F4/R-01
        "status": question.status,
    }


def _active_run(session: Session, conversation_id: str) -> Run | None:
    """会话的当前对话任务；子运行不在此列（由父任务管辖，P06-10）。"""
    return session.execute(
        select(Run).where(
            Run.conversation_id == conversation_id,
            Run.kind == CONVERSATION_RUN_KIND,
            Run.status.in_(ACTIVE_RUN_STATUSES),
        ).order_by(Run.created_at.desc()).limit(1)
    ).scalar_one_or_none()


def list_conversations(session: Session, *, owner_user_id: str) -> list[dict]:
    """会话列表（更新时间倒序）：标题 + 活动运行状态 + 待回答问题数。"""
    conversations = list(session.execute(
        select(Conversation)
        .where(Conversation.owner_user_id == owner_user_id)
        .order_by(Conversation.updated_at.desc())
    ).scalars())
    active_runs = {}
    for conversation in conversations:
        run = _active_run(session, conversation.id)
        if run is not None:
            active_runs[conversation.id] = run
    pending_counts: dict[str, int] = {}
    if active_runs:
        rows = session.execute(
            select(UserQuestion.run_id, func.count())
            .where(UserQuestion.run_id.in_([r.id for r in active_runs.values()]),
                   UserQuestion.status == "open")
            .group_by(UserQuestion.run_id)
        ).all()
        counts = {run_id: count for run_id, count in rows}
        for cid, run in active_runs.items():
            pending_counts[cid] = counts.get(run.id, 0)
    return [
        {
            "conversation_id": c.id, "title": c.title,
            "updated_at": c.updated_at.isoformat() if c.updated_at else None,
            "active_run": ({"run_id": active_runs[c.id].id,
                            "status": active_runs[c.id].status}
                           if c.id in active_runs else None),
            "pending_question_count": pending_counts.get(c.id, 0),
        }
        for c in conversations
    ]


def _run_events_after(session: Session, run_id: str, *, after: int,
                      limit: int = 500) -> list[RunEvent]:
    return list(session.execute(
        select(RunEvent)
        .where(RunEvent.task_id == run_id, RunEvent.sequence > after)
        .order_by(RunEvent.sequence)
        .limit(limit)
    ).scalars())


def _last_sequence(session: Session, run_id: str) -> int:
    return session.execute(
        select(func.max(RunEvent.sequence))
        .where(RunEvent.task_id == run_id)
    ).scalar_one() or 0


def conversation_snapshot(session: Session, *, conversation_id: str,
                          owner_user_id: str) -> dict:
    """快照恢复基线：消息 + 活动运行 + 待答问题 + 事件游标（last_sequence）。

    客户端刷新/重连：先取本快照，再以 active_run.last_sequence 为游标接续
    事件流——已入快照的旧事件不重复消费，快照之后的事件经流补发。
    """
    conversation = load_conversation_owned(
        session, conversation_id, owner_user_id=owner_user_id)
    messages = [
        {"id": m.id, "role": m.role, "content": m.content,
         "run_id": m.run_id,
         "created_at": m.created_at.isoformat() if m.created_at else None}
        for m in list_messages(session, conversation_id,
                               owner_user_id=owner_user_id)
    ]
    run = _active_run(session, conversation_id)
    if run is None:
        return {
            "conversation_id": conversation.id, "title": conversation.title,
            "updated_at": (conversation.updated_at.isoformat()
                           if conversation.updated_at else None),
            "messages": messages, "active_run": None, "open_questions": [],
        }
    # 等待子技能运行（run_workflow）时，子运行的开放问题也要浮出——对话内
    # 表单据此就地作答（P06-10；问题行挂在子运行上，不补则会话卡在
    # waiting_user 却无处可答，P07 验收实测发现）
    question_run_ids = [run.id]
    if run.waiting_on_run_id:
        question_run_ids.append(run.waiting_on_run_id)
    open_questions = [
        question_summary(q) for q in session.execute(
            select(UserQuestion)
            .where(UserQuestion.run_id.in_(question_run_ids),
                   UserQuestion.status == "open")
            .order_by(UserQuestion.sequence_no)
        ).scalars()
    ]
    return {
        "conversation_id": conversation.id, "title": conversation.title,
        "updated_at": (conversation.updated_at.isoformat()
                       if conversation.updated_at else None),
        "messages": messages,
        "active_run": {**run_summary(run),
                       "last_sequence": _last_sequence(session, run.id)},
        "open_questions": open_questions,
    }


def run_events_page(session: Session, *, run_id: str, owner_user_id: str,
                    after: int = 0, limit: int = 500) -> dict:
    """事件游标读取：sequence > after 单调补发，不重复（重连语义）。"""
    run = load_run_owned(session, run_id, owner_user_id=owner_user_id)
    events = _run_events_after(session, run_id, after=after, limit=limit)
    return {
        "run": run_summary(run),
        "events": events,  # 信封映射在 API 层（app.modules.conversations.events）
        "last_sequence": events[-1].sequence if events else after,
        "has_more": len(events) >= limit,
    }
