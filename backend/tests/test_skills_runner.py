"""P06-08/09 技能运行器测试（真实 MySQL + 真实 DB2Rest 网关）。

- 编译执行：合法配置 → LangGraph；工具经 P01-04 唯一入口（真实订单 30 锚点：
  customer 27 / Company AA）；步骤/路径/输入/输出/内容哈希落库；
- 锁定快照：运行自带文件集与版本；改技能（存新修订/删除技能）不影响已启动
  运行；试运行跑草稿快照且不改已保存修订；
- 问题与恢复：ask_user 幂等落问题行、waiting_user、答案只经 accept 生效、
  选择/确认/信息三类；取消复用 answers.cancel_run；
- 诚实失败：网关不可用 → run failed + 错误码回传，不伪造输出；确认动作只
  允许注册的查询工具（unknown_action fail-closed）。
"""

from __future__ import annotations

import json
import uuid

import pytest
from sqlalchemy import delete, select

from app.infrastructure.db import get_session_factory
from langgraph.types import Command

from app.modules.answers import AnswerConflict, AnswerRejected, cancel_run
from app.modules.identity import models as identity_models
from app.modules.identity import service as identity_service
from app.modules.jobs_models import Job
from app.modules.runtime_models import Run, RunEvent, RunStep, UserQuestion
from app.modules.skills import crud, models, runner, storage
from app.modules.worker import run_worker_once

ORDER_ANCHOR = 30          # P01-07 演示数据锚点：Company AA（customer 27）
ORDER_CUSTOMER = 27


# ---------------------------------------------------------------- 工作流样本


def _wf_lookup() -> dict:
    """查订单 → 存在/不存在分支 → 各自输出（覆盖验收的存在/不存在分支）。"""
    return {
        "schema_version": "1.0",
        "id": "order-look",
        "inputs_schema": {
            "type": "object",
            "properties": {"order_id": {"type": "integer", "minimum": 1}},
            "required": ["order_id"],
            "additionalProperties": False,
        },
        "dependencies": [{"tool": "query_database", "contract_version": "1"}],
        "entry": "lookup",
        "nodes": [
            {"id": "lookup", "type": "tool", "tool": "query_database",
             "arguments": {"datasource": "demo-business", "resource": "orders",
                           "filters": [{"field": "id", "op": "eq",
                                        "value": {"ref": "inputs#/order_id"}}],
                           "fields": ["id", "customer_id", "order_date"],
                           "limit": 1},
             "next": "check"},
            {"id": "check", "type": "condition",
             "test": {"op": "exists",
                      "value": {"ref": "steps.lookup#/data/0"}},
             "true": "found", "false": "missing"},
            {"id": "found", "type": "output",
             "value": {"mode": "found",
                       "order": {"ref": "steps.lookup#/data/0"}}},
            {"id": "missing", "type": "output",
             "value": {"mode": "not_found",
                       "order_id": {"ref": "inputs#/order_id"}}},
        ],
    }


def _wf_ask() -> dict:
    """查订单 → 问明细或摘要 → 两条分支（覆盖摘要/明细/等待/取消）。"""
    return {
        "schema_version": "1.0",
        "id": "order-ask",
        "inputs_schema": {
            "type": "object",
            "properties": {"order_id": {"type": "integer", "minimum": 1}},
            "required": ["order_id"],
            "additionalProperties": False,
        },
        "dependencies": [{"tool": "query_database", "contract_version": "1"}],
        "entry": "lookup",
        "nodes": [
            {"id": "lookup", "type": "tool", "tool": "query_database",
             "arguments": {"datasource": "demo-business", "resource": "orders",
                           "filters": [{"field": "id", "op": "eq",
                                        "value": {"ref": "inputs#/order_id"}}],
                           "fields": ["id", "customer_id"], "limit": 1},
             "next": "ask"},
            {"id": "ask", "type": "ask_user", "kind": "selection",
             "question": "需要订单明细还是摘要？",
             "response_schema": {"type": "string",
                                 "enum": ["details", "summary"]},
             "options": [{"value": "details", "label": "明细"},
                         {"value": "summary", "label": "摘要"}],
             "routes": {"details": "details", "summary": "summary"}},
            {"id": "details", "type": "tool", "tool": "query_database",
             "arguments": {"datasource": "demo-business",
                           "resource": "order_details",
                           "filters": [{"field": "order_id", "op": "eq",
                                        "value": {"ref": "steps.lookup#/data/0/id"}}],
                           "fields": ["product_id", "quantity"], "limit": 100},
             "next": "out-details"},
            {"id": "summary", "type": "output",
             "value": {"mode": "summary",
                       "order_id": {"ref": "steps.lookup#/data/0/id"}}},
            {"id": "out-details", "type": "output",
             "value": {"mode": "details",
                       "order_id": {"ref": "steps.lookup#/data/0/id"},
                       "rows": {"ref": "steps.details#/data"}}},
        ],
    }


def _wf_confirm(action_name: str = "query_database") -> dict:
    """确认节点：同意执行注册查询动作，拒绝走 on_reject。"""
    return {
        "schema_version": "1.0",
        "id": "order-confirm",
        "inputs_schema": {
            "type": "object",
            "properties": {"order_id": {"type": "integer", "minimum": 1}},
            "required": ["order_id"],
            "additionalProperties": False,
        },
        "dependencies": [{"tool": "query_database", "contract_version": "1"}],
        "entry": "ask",
        "nodes": [
            {"id": "ask", "type": "ask_user", "kind": "confirmation",
             "question": "确认按订单号查询订单？",
             "response_schema": {"type": "boolean"},
             "action": {"name": action_name,
                        "params": {"datasource": "demo-business",
                                   "resource": "orders",
                                   "filters": [{"field": "id", "op": "eq",
                                                "value": {"ref": "inputs#/order_id"}}],
                                   "fields": ["id"], "limit": 1}},
             "on_accept": "accepted", "on_reject": "rejected"},
            {"id": "accepted", "type": "output", "value": {"confirmed": True}},
            {"id": "rejected", "type": "output", "value": {"confirmed": False}},
        ],
    }


def _files(workflow: dict) -> dict[str, str]:
    return {"SKILL.md": "# 测试技能\n查询订单。",
            "workflow.json": json.dumps(workflow, ensure_ascii=False)}


# ---------------------------------------------------------------- fixture


@pytest.fixture()
def env():
    """技能所有者（客户范围含订单 30 锚点）+ 他人；真实网关查询。"""
    session = get_session_factory()()
    prefix = f"t-p608-{uuid.uuid4().hex[:8]}"
    owner, _ = identity_service.create_user(
        session, actor_role="admin", username=f"{prefix}-owner",
        password="t-P608-pw-abcdef-123456", display_name="P06-08 所有者",
        customer_ids=[1, 3, 4, 27])
    other, _ = identity_service.create_user(
        session, actor_role="admin", username=f"{prefix}-other",
        password="t-P608-pw-abcdef-123456", display_name="P06-08 他人",
        customer_ids=[6, 7, 8])
    session.commit()
    yield {"session": session, "owner": owner.id, "other": other.id}

    session.rollback()
    run_ids = [r.id for r in session.execute(
        select(Run).where(Run.owner_user_id.in_((owner.id, other.id)))).scalars()]
    for table, column in ((RunEvent, "task_id"), (UserQuestion, "run_id"),
                          (RunStep, "run_id"), (Job, "run_id")):
        if run_ids:
            session.execute(delete(table).where(getattr(table, column).in_(run_ids)))
    if run_ids:
        session.execute(delete(Run).where(Run.id.in_(run_ids)))
    for table in (models.SkillFile, models.SkillRevision, models.Skill):
        session.execute(delete(table))
    for user in (other.id, owner.id):
        session.execute(
            delete(identity_models.UserCustomerScope).where(
                identity_models.UserCustomerScope.user_id == user))
        session.execute(
            delete(identity_models.AuthSession).where(
                identity_models.AuthSession.user_id == user))
        session.execute(
            delete(identity_models.User).where(
                identity_models.User.id == user))
    session.commit()
    session.close()


@pytest.fixture()
def saver():
    from app.infrastructure.checkpointer import build_checkpointer_from_settings

    return build_checkpointer_from_settings()


def _drain(saver, session, *, limit: int = 10) -> list[dict]:
    """把队列跑空（真实 Worker 领取路径）。"""
    outcomes = []
    for _ in range(limit):
        outcome = run_worker_once(saver, f"test-{uuid.uuid4().hex[:8]}",
                                  lease_seconds=60)
        if outcome["status"] == "idle":
            break
        outcomes.append(outcome)
    session.commit()
    session.expire_all()
    return outcomes


def _skill(env, workflow: dict):
    session = env["session"]
    skill, revision = storage.create_skill(
        session, owner_user_id=env["owner"], name=f"技能-{uuid.uuid4().hex[:6]}",
        files=_files(workflow))
    session.commit()
    return skill, revision


def _start(env, skill, inputs, mode="formal") -> Run:
    session = env["session"]
    run = runner.create_skill_run(
        session, actor_user_id=env["owner"], skill_id=skill.id,
        inputs=inputs, mode=mode)
    session.commit()
    return run


def _reload(env, run_id) -> Run:
    session = env["session"]
    session.expire_all()
    return session.get(Run, run_id)


def _steps(env, run_id) -> list[RunStep]:
    return runner.list_run_steps(env["session"], run_id=run_id)


# ---------------------------------------------------------------- 正式运行


def test_formal_run_found_and_not_found(env, saver):
    skill, revision = _skill(env, _wf_lookup())

    run = _start(env, skill, {"order_id": ORDER_ANCHOR})
    assert run.kind == "skill_run" and run.mode == "formal"
    assert run.skill_revision_id == revision.id
    assert run.content_hash == revision.content_hash
    _drain(saver, env["session"])
    run = _reload(env, run.id)
    assert run.status == "succeeded"
    assert run.output["mode"] == "found"
    assert run.output["order"]["id"] == ORDER_ANCHOR
    assert run.output["order"]["customer_id"] == ORDER_CUSTOMER
    assert run.error is None
    # 步骤与路径落库；工具步骤有入参与出参摘要
    steps = _steps(env, run.id)
    assert [(s.node_id, s.node_type, s.status) for s in steps] == [
        ("lookup", "tool", "succeeded"), ("check", "condition", "succeeded"),
        ("found", "output", "succeeded")]
    assert '"resource": "orders"' in steps[0].input_summary
    assert "rows=1" in steps[0].output_summary
    assert steps[1].output_summary == "branch=true"
    assert run.executed_path == ["lookup", "check", "found"]
    assert run.inputs == {"order_id": ORDER_ANCHOR}
    # 快照锁定：文件集与版本齐全
    snap = run.skill_snapshot
    assert snap["revision_id"] == revision.id
    assert snap["source"] == "current_revision"
    assert snap["executor_version"] == runner.EXECUTOR_VERSION
    assert snap["protocol_version"] == "1.0"
    assert snap["tool_contracts"] == {"query_database": "1"}
    assert snap["files"]["SKILL.md"].startswith("# 测试技能")

    # 不存在分支：空结果不是错误，走 missing 输出
    run2 = _start(env, skill, {"order_id": 999_999})
    _drain(saver, env["session"])
    run2 = _reload(env, run2.id)
    assert run2.status == "succeeded"
    assert run2.output == {"mode": "not_found", "order_id": 999_999}
    assert run2.executed_path == ["lookup", "check", "missing"]


def test_run_creation_gates(env, saver):
    skill, _ = _skill(env, _wf_lookup())
    session = env["session"]

    # 输入不符合 inputs_schema
    with pytest.raises(runner.SkillRunRejected):
        _start(env, skill, {"order_id": "不是整数"})
    session.rollback()
    with pytest.raises(runner.SkillRunRejected):
        _start(env, skill, {})
    session.rollback()
    # 他人不能运行
    from app.infrastructure.errors import PermissionDeniedError
    with pytest.raises(PermissionDeniedError):
        runner.create_skill_run(session, actor_user_id=env["other"],
                                 skill_id=skill.id,
                                 inputs={"order_id": ORDER_ANCHOR})
    session.rollback()
    # 停用后拒绝新运行
    crud.set_skill_status(session, actor_user_id=env["owner"], skill_id=skill.id,
                          status="disabled")
    session.commit()
    with pytest.raises(runner.SkillRunRejected):
        _start(env, skill, {"order_id": ORDER_ANCHOR})
    session.rollback()
    # 试运行也不允许（启停影响所有新运行）
    with pytest.raises(runner.SkillRunRejected):
        _start(env, skill, {"order_id": ORDER_ANCHOR}, mode="trial")
    session.rollback()


# ---------------------------------------------------------------- 试运行与快照锁定


def test_trial_run_uses_draft_snapshot(env, saver):
    skill, revision = _skill(env, _wf_lookup())
    # 草稿改成"不存在也报 found"之外的新输出标签，验证试运行跑的是草稿
    draft_wf = _wf_lookup()
    draft_wf["nodes"][2]["value"]["mode"] = "found-draft"
    draft_wf["id"] = "order-look-draft"
    crud.save_draft(env["session"], actor_user_id=env["owner"], skill_id=skill.id,
                    files=_files(draft_wf))
    env["session"].commit()

    run = _start(env, skill, {"order_id": ORDER_ANCHOR}, mode="trial")
    assert run.mode == "trial"
    assert run.skill_revision_id is None  # 草稿不是修订
    assert run.skill_snapshot["source"] == "draft"
    _drain(saver, env["session"])
    run = _reload(env, run.id)
    assert run.status == "succeeded"
    assert run.output["mode"] == "found-draft"

    # 草稿试运行不改已保存修订：指针与修订数不变，正式运行仍跑旧内容
    skill = env["session"].get(models.Skill, skill.id)
    assert skill.current_revision_id == revision.id
    assert env["session"].execute(
        select(models.SkillRevision.id).where(
            models.SkillRevision.skill_id == skill.id)).scalars().all() == [revision.id]
    formal = _start(env, skill, {"order_id": ORDER_ANCHOR})
    _drain(saver, env["session"])
    formal = _reload(env, formal.id)
    assert formal.skill_revision_id == revision.id
    assert formal.output["mode"] == "found"


def test_replaying_start_job_is_idempotent(env, saver):
    import types as _types

    skill, _ = _skill(env, _wf_lookup())
    run = _start(env, skill, {"order_id": ORDER_ANCHOR})
    _drain(saver, env["session"])
    before = _reload(env, run.id)
    outcome = runner.execute_skill_run_job(
        saver, env["session"],
        _types.SimpleNamespace(payload=json.dumps({"run_id": run.id})))
    env["session"].commit()
    assert outcome["replayed"] is True and outcome["status"] == "succeeded"
    after = _reload(env, run.id)
    assert after.status == "succeeded"
    assert len(_steps(env, run.id)) == 3  # 不重复记步骤
    assert before.output == after.output


def test_revision_change_does_not_affect_started_run(env, saver):
    """改技能不影响已启动运行：等待中的运行按启动时快照继续。"""
    skill, _ = _skill(env, _wf_ask())
    run = _start(env, skill, {"order_id": ORDER_ANCHOR})
    _drain(saver, env["session"])
    run = _reload(env, run.id)
    assert run.status == "waiting_user"
    old_hash = run.content_hash

    # 存一个内容不同的新修订（输出标签变化），已启动运行不受影响
    new_wf = _wf_ask()
    new_wf["id"] = "order-ask-v2"
    new_wf["nodes"][4]["value"]["mode"] = "summary-v2"
    storage.save_revision(env["session"], actor_user_id=env["owner"],
                          skill_id=skill.id, files=_files(new_wf))
    env["session"].commit()

    question = env["session"].execute(
        select(UserQuestion).where(UserQuestion.run_id == run.id)).scalar_one()
    runner.accept_skill_answer(env["session"], run_id=run.id,
                               question_id=question.id,
                               owner_user_id=env["owner"], answer="summary")
    _drain(saver, env["session"])
    run = _reload(env, run.id)
    assert run.status == "succeeded"
    assert run.output == {"mode": "summary", "order_id": ORDER_ANCHOR}
    assert run.content_hash == old_hash
    assert run.skill_snapshot["workflow_id"] == "order-ask"


def test_snapshot_survives_skill_delete(env, saver):
    """运行自带内容快照：删除技能（级联修订/文件）后，等待中的运行仍可恢复。"""
    skill, _ = _skill(env, _wf_ask())
    run = _start(env, skill, {"order_id": ORDER_ANCHOR})
    _drain(saver, env["session"])
    assert _reload(env, run.id).status == "waiting_user"

    crud.delete_skill(env["session"], actor_user_id=env["owner"], skill_id=skill.id)
    env["session"].commit()

    question = env["session"].execute(
        select(UserQuestion).where(UserQuestion.run_id == run.id)).scalar_one()
    runner.accept_skill_answer(env["session"], run_id=run.id,
                               question_id=question.id,
                               owner_user_id=env["owner"], answer="summary")
    _drain(saver, env["session"])
    run = _reload(env, run.id)
    assert run.status == "succeeded"
    assert run.output["mode"] == "summary"


# ---------------------------------------------------------------- 问题/答案/取消


def test_selection_ask_resume_details_branch(env, saver):
    skill, _ = _skill(env, _wf_ask())
    session = env["session"]
    run = _start(env, skill, {"order_id": ORDER_ANCHOR})
    _drain(saver, session)
    run = _reload(env, run.id)
    assert run.status == "waiting_user"
    assert run.executed_path == ["lookup"]  # 等待中的路径不含未完成节点

    question = session.execute(
        select(UserQuestion).where(UserQuestion.run_id == run.id)).scalar_one()
    assert question.kind == "choice" and question.status == "open"
    assert question.options["choices"] == ["details", "summary"]
    assert question.snapshot_hash == run.content_hash
    events = session.execute(
        select(RunEvent).where(RunEvent.task_id == run.id)
        .order_by(RunEvent.sequence)).scalars().all()
    types = [e.event_type for e in events]
    assert "run_started" in types and "user_question" in types
    assert "run_finished" not in types

    # 非法答案被拒；同答案重复幂等；不同答案冲突
    with pytest.raises(AnswerRejected):
        runner.accept_skill_answer(session, run_id=run.id,
                                   question_id=question.id,
                                   owner_user_id=env["owner"], answer="别的")
    session.rollback()
    first = runner.accept_skill_answer(session, run_id=run.id,
                                       question_id=question.id,
                                       owner_user_id=env["owner"],
                                       answer="details")
    assert first["status"] == "accepted"
    again = runner.accept_skill_answer(session, run_id=run.id,
                                       question_id=question.id,
                                       owner_user_id=env["owner"],
                                       answer="details")
    assert again["status"] == "duplicate"
    with pytest.raises(AnswerConflict):
        runner.accept_skill_answer(session, run_id=run.id,
                                   question_id=question.id,
                                   owner_user_id=env["owner"], answer="summary")
    session.rollback()
    # 他人不能作答
    with pytest.raises(AnswerRejected):
        runner.accept_skill_answer(session, run_id=run.id,
                                   question_id=question.id,
                                   owner_user_id=env["other"], answer="details")
    session.rollback()

    _drain(saver, session)
    run = _reload(env, run.id)
    assert run.status == "succeeded"
    assert run.output["mode"] == "details"
    assert run.output["order_id"] == ORDER_ANCHOR
    assert isinstance(run.output["rows"], list)
    assert run.executed_path == ["lookup", "ask", "details", "out-details"]
    question = session.execute(
        select(UserQuestion).where(UserQuestion.id == question.id)).scalar_one()
    assert question.status == "answered" and question.answer == {"value": "details"}
    events = [e.event_type for e in session.execute(
        select(RunEvent).where(RunEvent.task_id == run.id)
        .order_by(RunEvent.sequence)).scalars().all()]
    assert "user_question_resolved" in events and "run_finished" in events


def test_cancel_while_waiting(env, saver):
    skill, _ = _skill(env, _wf_ask())
    session = env["session"]
    run = _start(env, skill, {"order_id": ORDER_ANCHOR})
    _drain(saver, session)
    run = _reload(env, run.id)
    assert run.status == "waiting_user"
    question = session.execute(
        select(UserQuestion).where(UserQuestion.run_id == run.id)).scalar_one()

    result = cancel_run(session, run_id=run.id, owner_user_id=env["owner"])
    assert result["status"] == "cancelled"
    assert _reload(env, run.id).status == "cancelled"
    assert session.get(UserQuestion, question.id).status == "cancelled"
    # 取消后不可作答；重复取消幂等；终态不可取消
    with pytest.raises(AnswerRejected):
        runner.accept_skill_answer(session, run_id=run.id,
                                   question_id=question.id,
                                   owner_user_id=env["owner"], answer="details")
    session.rollback()
    assert cancel_run(session, run_id=run.id,
                      owner_user_id=env["owner"]) == {"status": "duplicate"}
    events = [e.event_type for e in session.execute(
        select(RunEvent).where(RunEvent.task_id == run.id)
        .order_by(RunEvent.sequence)).scalars().all()]
    assert events[-1] == "run_finished"
    finished = session.execute(select(RunEvent).where(
        RunEvent.task_id == run.id, RunEvent.event_type == "run_finished")
    ).scalars().first()
    assert finished.payload["status"] == "cancelled"


def test_confirmation_accept_executes_registered_action(env, saver):
    skill, _ = _skill(env, _wf_confirm())
    session = env["session"]
    run = _start(env, skill, {"order_id": ORDER_ANCHOR})
    _drain(saver, session)
    run = _reload(env, run.id)
    assert run.status == "waiting_user"
    question = session.execute(
        select(UserQuestion).where(UserQuestion.run_id == run.id)).scalar_one()
    assert question.kind == "confirmation"
    # 确认快照在问题行上（参数已绑定）
    assert question.action["name"] == "query_database"
    assert question.action["params"]["filters"][0]["value"] == ORDER_ANCHOR

    runner.accept_skill_answer(session, run_id=run.id, question_id=question.id,
                               owner_user_id=env["owner"], answer=True)
    _drain(saver, session)
    run = _reload(env, run.id)
    assert run.status == "succeeded"
    assert run.output == {"confirmed": True}
    ask_step = [s for s in _steps(env, run.id) if s.node_id == "ask"][0]
    assert "action status=ok" in ask_step.output_summary

    # 拒绝分支
    run2 = _start(env, skill, {"order_id": ORDER_ANCHOR})
    _drain(saver, session)
    question2 = session.execute(
        select(UserQuestion).where(UserQuestion.run_id == run2.id)).scalar_one()
    assert question2.action["params"]["filters"][0]["value"] == ORDER_ANCHOR
    runner.accept_skill_answer(session, run_id=run2.id, question_id=question2.id,
                               owner_user_id=env["owner"], answer=False)
    _drain(saver, session)
    run2 = _reload(env, run2.id)
    assert run2.status == "succeeded"
    assert run2.output == {"confirmed": False}


# ---------------------------------------------------------------- 诚实失败


def test_gateway_unavailable_fails_run_honestly(env, saver, monkeypatch):
    from app.modules.tools.query_database import QueryGatewayUnavailable

    async def _boom(*args, **kwargs):
        raise QueryGatewayUnavailable("查询网关不可用", detail="ConnectError")

    monkeypatch.setattr(runner, "run_query_database", _boom)
    skill, _ = _skill(env, _wf_lookup())
    run = _start(env, skill, {"order_id": ORDER_ANCHOR})
    _drain(saver, env["session"])
    run = _reload(env, run.id)
    assert run.status == "failed"
    assert run.error["code"] == "query_gateway_unavailable"
    assert run.output is None  # 不伪造输出
    steps = _steps(env, run.id)
    assert steps[0].status == "failed"
    assert steps[0].error["code"] == "query_gateway_unavailable"
    assert run.executed_path == []  # 失败节点不进入路径
    events = [e.event_type for e in env["session"].execute(
        select(RunEvent).where(RunEvent.task_id == run.id)
        .order_by(RunEvent.sequence)).scalars().all()]
    assert "error" in events and "run_finished" not in events


def test_unknown_confirmation_action_fails_closed(env, saver):
    """确认元数据不是任意动作派发通道：动作名不在注册表 → 运行终态失败。"""
    skill, _ = _skill(env, _wf_confirm(action_name="send_email"))
    run = _start(env, skill, {"order_id": ORDER_ANCHOR})
    _drain(saver, env["session"])
    run = _reload(env, run.id)
    assert run.status == "failed"
    assert run.error["code"] == "unknown_action"
    assert run.error["node"] == "ask"


def test_information_ask_validates_response_schema(env, saver):
    workflow = {
        "schema_version": "1.0", "id": "info-ask",
        "inputs_schema": {"type": "object", "properties": {},
                          "additionalProperties": False},
        "dependencies": [],
        "entry": "ask",
        "nodes": [
            {"id": "ask", "type": "ask_user", "kind": "information",
             "question": "请提供备注",
             "response_schema": {"type": "object",
                                 "properties": {"note": {"type": "string"}},
                                 "required": ["note"], "additionalProperties": False},
             "next": "done"},
            {"id": "done", "type": "output",
             "value": {"note": {"ref": "steps.ask#/note"}}},
        ],
    }
    skill, _ = _skill(env, workflow)
    session = env["session"]
    run = _start(env, skill, {})
    _drain(saver, session)
    assert _reload(env, run.id).status == "waiting_user"
    question = session.execute(
        select(UserQuestion).where(UserQuestion.run_id == run.id)).scalar_one()
    assert question.kind == "information"

    # 结构不符被拒；合法答案恢复完成并回填输出
    with pytest.raises(AnswerRejected):
        runner.accept_skill_answer(session, run_id=run.id,
                                   question_id=question.id,
                                   owner_user_id=env["owner"], answer="纯字符串")
    session.rollback()
    with pytest.raises(AnswerRejected):
        runner.accept_skill_answer(session, run_id=run.id,
                                   question_id=question.id,
                                   owner_user_id=env["owner"], answer={"别的": 1})
    session.rollback()
    runner.accept_skill_answer(session, run_id=run.id, question_id=question.id,
                               owner_user_id=env["owner"], answer={"note": "周报"})
    _drain(saver, session)
    run = _reload(env, run.id)
    assert run.status == "succeeded"
    assert run.output == {"note": "周报"}
