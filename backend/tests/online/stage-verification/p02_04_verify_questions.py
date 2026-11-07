"""P02-04 在线验收：稳定 question_id 与重放不重复提问。

- 列齐备：question_id=run:node:seq 稳定；node_id/sequence_no/owner/kind/question_text/
  options/response_schema/snapshot_hash/interrupt_id/status 全部落库；
- 重放场景：问题行与 user_question 事件已写、但 checkpoint 在 interrupt 提交前丢失
  （delete_thread 模拟），Worker 重跑 start_run —— 必须查回同一问题：
  仍恰一条问题行、question_id 不变、user_question 事件不重复、再次 waiting_user；
- 重放后作答仍可完成（问题行 open→answered 一次）。
"""

import pathlib
import sys

ROOT = pathlib.Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / "backend"))
sys.path.insert(0, str(ROOT / "backend" / "tests"))
import atexit  # noqa: E402

from actor_harness import ensure_actor_pair  # noqa: E402

ID_A, ID_B, _cleanup_actors = ensure_actor_pair("p0204v")
atexit.register(_cleanup_actors)


from sqlalchemy import delete, select  # noqa: E402

from app.infrastructure.checkpointer import build_checkpointer_from_settings  # noqa: E402
from app.infrastructure.db import get_session_factory  # noqa: E402
from app.modules import minimal_flow as flow  # noqa: E402
from app.modules.runtime_models import Run, RunEvent, RunStep, UserQuestion  # noqa: E402

results: list[tuple[str, bool, str]] = []


def record(name: str, ok: bool, detail: str) -> None:
    results.append((name, ok, detail))


def main() -> int:
    saver = build_checkpointer_from_settings()
    factory = get_session_factory()
    rid = None
    try:
        rid = flow.create_run(order_id=30, actor_user=ID_A)
        first = flow.start_run(saver, run_id=rid)
        qid = flow.question_id_for(rid)

        session = factory()
        try:
            q = session.execute(select(UserQuestion).where(UserQuestion.id == qid)).scalar_one()
            record("q:columns_complete",
                   q.node_id == flow.ASK_NODE and q.sequence_no == 1
                   and q.owner_user_id == ID_A and q.kind == "choice"
                   and q.question_text == "需要订单明细还是摘要？"
                   and q.options == {"choices": ["details", "summary"]}
                   and q.response_schema == {"type": "string", "enum": ["details", "summary"]}
                   and q.snapshot_hash == flow.FLOW_CONTENT_HASH
                   and q.interrupt_id == "ask-detail:1" and q.status == "open",
                   f"node={q.node_id} seq={q.sequence_no} status={q.status} schema={'ok' if q.response_schema else '-'}")
        finally:
            session.close()

        # ---------- 模拟 checkpoint 在 interrupt 提交前丢失，Worker 重跑 ----------
        saver.delete_thread(f"run-{rid}")
        replay = flow.start_run(saver, run_id=rid)

        session = factory()
        try:
            rows = session.execute(
                select(UserQuestion).where(UserQuestion.run_id == rid)
            ).scalars().all()
            q_events = session.execute(
                select(RunEvent.sequence).where(
                    RunEvent.task_id == rid, RunEvent.event_type == "user_question")
            ).scalars().all()
            started_events = session.execute(
                select(RunEvent.sequence).where(
                    RunEvent.task_id == rid, RunEvent.event_type == "run_started")
            ).scalars().all()
            run = session.execute(select(Run).where(Run.id == rid)).scalar_one()
        finally:
            session.close()

        record("replay:single_question_same_id",
               replay["status"] == "waiting_user"
               and len(rows) == 1 and rows[0].id == qid and rows[0].status == "open",
               f"status={replay['status']} questions={len(rows)} id_match={rows[0].id == qid if rows else False}")
        record("replay:question_event_not_duplicated",
               len(q_events) == 1 and len(started_events) == 2,
               f"user_question_events={len(q_events)} run_started_events={len(started_events)}")
        record("replay:interrupt_payload_consistent",
               replay["question"]["question_id"] == qid and replay["interrupt_count"] == 1,
               f"interrupts={replay.get('interrupt_count')}")

        # ---------- 重放后作答仍完成 ----------
        done = flow.resume_run(saver, run_id=rid, answer="summary")
        session = factory()
        try:
            q = session.execute(select(UserQuestion).where(UserQuestion.id == qid)).scalar_one()
            qrows = session.execute(
                select(UserQuestion).where(UserQuestion.run_id == rid)
            ).scalars().all()
        finally:
            session.close()
        record("replay:answer_completes_once",
               done["status"] == "succeeded" and done["output"]["mode"] == "summary"
               and q.status == "answered" and q.answer == {"value": "summary"}
               and len(qrows) == 1,
               f"run={done['status']} q={q.status} questions={len(qrows)}")
    finally:
        if rid is not None:
            session = factory()
            try:
                session.execute(delete(RunStep).where(RunStep.run_id == rid))
                session.execute(delete(RunEvent).where(RunEvent.task_id == rid))
                session.execute(delete(UserQuestion).where(UserQuestion.run_id == rid))
                session.execute(delete(Run).where(Run.id == rid))
                session.commit()
            finally:
                session.close()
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
