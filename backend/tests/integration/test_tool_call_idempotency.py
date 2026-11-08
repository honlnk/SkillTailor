"""F3/问题 13 失败先行：写工具重放复用首次结果，绝不二次执行写动作。

同批 interrupt（ask_user / 子运行等待）会整节点重放 tools 批次：批内位于
interrupt 之前的写工具（manage_workflows 的 create/save_draft/save_revision/
delete 等、install_skill、upload_skill）被再次执行——旧实现忽略调用标识：
- delete 重放把首次成功删除报成 not_found（第二次错误冒充首次结果）；
- save_revision 重放报「没有可保存的草稿」；
- install/upgrade 重放被先查后写拒绝（错误冒充）；
- upload 重放产生重复共享版本（唯一真正的重复业务写）。

修复口径：持久化工具调用结果记录，以（父运行, 调用标识）唯一；业务副作用
与记录同一事务提交；重放参数一致返回首次结果，参数不一致关闭式冲突并留
审计；只读操作不入记录可重复执行。
"""

from __future__ import annotations

import json
import uuid

import pytest
from sqlalchemy import select

from tests.integration.test_agent_skill_tools import _files, _wf_lookup
from tests.integration.test_conversations import (  # noqa: F401 复用夹具与助手
    _drain_jobs,
    _run,
    _scripted_chat,
    env,
    saver,
)

from app.modules.agent.loop import AgentTurnResult
from app.modules.conversations import agent_runner
from app.modules.conversations.service import (
    accept_conversation_answer,
    submit_message,
)
from app.modules.models.model_entry import ToolCallAggregated
from app.modules.runtime_models import Run, RunEvent, UserQuestion


@pytest.fixture()
def skill_env(env):
    """在 env 删除用户前先清技能与共享仓库行（外键顺序）。

    本文件大多数用例为用户创建技能（部分还上传共享版本/安装副本）：
    skill_revisions.created_by 与 repository 表都挂 users 外键，env 自身
    的清理只覆盖运行/会话/供应商，这里补齐后再交还。
    """
    yield env
    from tests.fixtures import cleanup_owned_skills, cleanup_repository

    session = env["session"]
    session.rollback()
    # cleanup_owned_skills 自带 rollback：仓库行的删除必须先提交，
    # 否则被下一次回滚撤销，用户删除时撞 fk_repo_skills_created_by。
    cleanup_repository(session, env["user"].id, [env["user"].id])
    session.commit()
    cleanup_owned_skills(session, [env["user"].id])
    session.commit()


def _mk_skill(session, owner_id: str, *, draft: bool = False):
    from app.modules.skills import crud, storage

    skill, revision = storage.create_skill(
        session, owner_user_id=owner_id,
        name=f"t-f3-{uuid.uuid4().hex[:10]}",
        files=_files(_wf_lookup()))
    if draft:
        crud.save_draft(session, actor_user_id=owner_id, skill_id=skill.id,
                        files=_files(_wf_lookup()))
    session.commit()
    return skill, revision


def _ask(question: str) -> ToolCallAggregated:
    return ToolCallAggregated(id="ask1", name="ask_user", arguments=json.dumps({
        "question": question, "choices": ["是", "否"]}))


def _drive_to_success(test_env, saver, monkeypatch, *, batch, answer="是"):
    """提交 → 首轮执行到批内 ask 中断 → 回答 → 恢复收敛 succeeded。

    返回 (run_id, 打开的第一个问题 id)。批内 ask 之前的写工具在恢复时被
    整节点重放——这正是缺陷 13 的现场。
    """
    session, user = test_env["session"], test_env["user"]
    monkeypatch.setattr(agent_runner, "chat_factory", _scripted_chat([
        AgentTurnResult(ok=True, content="", tool_calls=batch),
        AgentTurnResult(ok=True, content="已处理。"),
    ]))
    cid = test_env["new_conversation"]()
    result = submit_message(session, conversation_id=cid,
                            owner_user_id=user.id, content="开始")
    run_id = result["run_id"]
    _drain_jobs(saver, session)
    assert _run(session, run_id).status == "waiting_user"
    question = session.execute(
        select(UserQuestion).where(UserQuestion.run_id == run_id)).scalar_one()
    accept_conversation_answer(session, conversation_id=cid,
                               question_id=question.id,
                               owner_user_id=user.id, answer=answer)
    _drain_jobs(saver, session)
    assert _run(session, run_id).status == "succeeded"
    return run_id, question.id


def _tool_payloads(saver, test_env, run_id: str) -> dict[str, dict]:
    """从检查点状态读取全部 ToolMessage 内容（按 tool_call_id 索引）。"""
    from app.modules.tools.authorization import get_actor_scope

    session, user = test_env["session"], test_env["user"]
    app = agent_runner._build_app(
        saver, run=_run(session, run_id), actor=get_actor_scope(user.id))
    state = app.get_state({"configurable": {"thread_id": f"run-{run_id}"}})
    payloads: dict[str, dict] = {}
    for message in state.values.get("messages", []):
        if message.get("role") == "tool":
            payloads[message["tool_call_id"]] = json.loads(message["content"])
    return payloads


def _records(session, run_id: str):
    from app.modules.runtime_models import ToolCallResult

    return list(session.execute(
        select(ToolCallResult).where(ToolCallResult.run_id == run_id))
        .scalars().all())


def test_replayed_delete_returns_first_result(skill_env, saver, monkeypatch):
    """删除成功后同批 ask 中断 → 恢复重放必须回首次结果，不报 not_found。"""
    session, user = skill_env["session"], skill_env["user"]
    skill, _ = _mk_skill(session, user.id)
    skill_id = skill.id  # 工具删除后实例过期，先取标量
    run_id, _ = _drive_to_success(skill_env, saver, monkeypatch, batch=[
        ToolCallAggregated(id="del1", name="manage_workflows", arguments=json.dumps({
            "action": "delete", "skill_id": skill_id})),
        _ask("删除完成了吗？"),
    ])

    from app.modules.skills import models as skill_models

    assert session.get(skill_models.Skill, skill_id) is None  # 只删了一次
    payload = _tool_payloads(saver, skill_env, run_id)["del1"]
    # 旧实现：重放再删 → {"error": "not_found", ...} 冒充首次结果
    assert payload.get("deleted") is True and "error" not in payload, payload
    records = _records(session, run_id)
    assert [r.call_id for r in records] == ["del1"]
    assert records[0].result == payload  # 复用的是首次落库结果


def test_replayed_save_revision_returns_first_result(skill_env, saver, monkeypatch):
    """存修订成功后同批 ask 中断 → 恢复重放回首次结果，修订恰一条。"""
    session, user = skill_env["session"], skill_env["user"]
    skill, _ = _mk_skill(session, user.id, draft=True)
    run_id, _ = _drive_to_success(skill_env, saver, monkeypatch, batch=[
        ToolCallAggregated(id="rev1", name="manage_workflows",
                           arguments=json.dumps({
                               "action": "save_revision",
                               "skill_id": skill.id})),
        _ask("修订保存了吗？"),
    ])

    from app.modules.skills import models as skill_models

    revisions = session.execute(select(skill_models.SkillRevision).where(
        skill_models.SkillRevision.skill_id == skill.id)).scalars().all()
    assert len(revisions) == 2  # create 的初版 + 保存的修订
    payload = _tool_payloads(saver, skill_env, run_id)["rev1"]
    # 旧实现：重放 → 草稿已清 → {"error": "not_found"}「没有可保存的草稿」
    assert payload.get("revision_no") == 2 and "error" not in payload, payload
    assert len(_records(session, run_id)) == 1


def test_replayed_upload_creates_single_version(skill_env, saver, monkeypatch):
    """用户确认上传后同批 ask 中断 → 恢复重放绝不产生第二个共享版本。

    F4 起 upload 只发起用户确认（模型布尔授权移除）：先答共享确认为真，
    再答批内 ask；ask 恢复触发整节点重放——上传 dispatch 二次执行由
    调用结果记录收敛（本用例的 F3 证据点）。"""
    session, user = skill_env["session"], skill_env["user"]
    skill, revision = _mk_skill(session, user.id)
    revision_id = revision.id  # 提前取标量
    # 预置续传目标：批内工具按 repository_skill_id 续传新版本——
    # 新建名场景重放会撞同名预检，续传才是缺陷里的真重复写。
    from app.modules.repository import service as repo_service

    first = repo_service.upload_from_revision(
        session, actor_user_id=user.id, skill_id=skill.id,
        revision_id=revision_id, display_version="1.0.0",
        confirm_share=True, name=f"共享-{uuid.uuid4().hex[:10]}")
    session.commit()
    repo_skill_id = first.repository_skill_id

    monkeypatch.setattr(agent_runner, "chat_factory", _scripted_chat([
        AgentTurnResult(ok=True, content="", tool_calls=[
            ToolCallAggregated(id="up1", name="upload_skill", arguments=json.dumps({
                "skill_id": skill.id, "revision_id": revision_id,
                "display_version": "1.1.0",
                "repository_skill_id": repo_skill_id})),
            _ask("上传完成了吗？"),
        ]),
        AgentTurnResult(ok=True, content="已处理。"),
    ]))
    cid = skill_env["new_conversation"]()
    result = submit_message(session, conversation_id=cid,
                            owner_user_id=user.id, content="共享并告诉我")
    run_id = result["run_id"]
    _drain_jobs(saver, session)

    # 第一问 = 共享确认（F4）：用户同意 → 上传执行 + ask 中断
    share_q = session.execute(
        select(UserQuestion).where(UserQuestion.run_id == run_id,
                                   UserQuestion.kind == "confirmation")
    ).scalar_one()
    accept_conversation_answer(session, conversation_id=cid,
                               question_id=share_q.id,
                               owner_user_id=user.id, answer=True)
    _drain_jobs(saver, session)
    # 第二问 = 批内 ask：恢复 → 整节点重放 → 上传 dispatch 再次执行
    ask_q = session.execute(
        select(UserQuestion).where(UserQuestion.run_id == run_id,
                                   UserQuestion.kind != "confirmation")
    ).scalar_one()
    accept_conversation_answer(session, conversation_id=cid,
                               question_id=ask_q.id,
                               owner_user_id=user.id, answer="是")
    _drain_jobs(saver, session)
    assert _run(session, run_id).status == "succeeded"

    from app.modules.repository import models as repo_models

    versions = session.execute(select(repo_models.RepositoryVersion).where(
        repo_models.RepositoryVersion.repository_skill_id == repo_skill_id)
        .order_by(repo_models.RepositoryVersion.version_no)).scalars().all()
    # 预置 1.0.0 + 用户确认的 1.1.0 恰两个；无记录收敛的重放会再续传
    assert [v.version_no for v in versions] == [1, 2], [v.version_no for v in versions]
    payload = _tool_payloads(saver, skill_env, run_id)["up1"]
    assert "error" not in payload and payload.get("version_no") == 2, payload
    assert len(_records(session, run_id)) == 1


def test_replayed_install_returns_first_result(skill_env, saver, monkeypatch):
    """安装成功后同批 ask 中断 → 恢复重放回首次结果，不被「已安装」拒绝。"""
    from app.modules.repository import service as repo_service

    session, user = skill_env["session"], skill_env["user"]
    skill, revision = _mk_skill(session, user.id)
    version = repo_service.upload_from_revision(
        session, actor_user_id=user.id, skill_id=skill.id,
        revision_id=revision.id, display_version="1.0.1",
        confirm_share=True, name=f"共享-{uuid.uuid4().hex[:10]}")
    session.commit()
    version_id = version.id  # 提前取标量
    from app.modules.repository import models as repo_models

    # 只能安装已发布版本：发布流转属管理员闸门，这里直接置状态构造目标
    session.execute(repo_models.RepositoryVersion.__table__.update().where(
        repo_models.RepositoryVersion.id == version_id).values(status="published"))
    session.commit()
    run_id, _ = _drive_to_success(skill_env, saver, monkeypatch, batch=[
        ToolCallAggregated(id="ins1", name="install_skill", arguments=json.dumps({
            "action": "install", "version_id": version_id})),
        _ask("安装完成了吗？"),
    ])

    installations = session.execute(
        select(repo_models.Installation).where(
            repo_models.Installation.user_id == user.id)).scalars().all()
    assert len(installations) == 1
    payload = _tool_payloads(saver, skill_env, run_id)["ins1"]
    # 旧实现：重放 → InstallRejected「已安装该版本」冒充首次结果
    assert "error" not in payload and payload.get("installation_id"), payload
    assert len(_records(session, run_id)) == 1


def test_replayed_save_draft_reuses_record(skill_env, saver, monkeypatch):
    """草稿保存重放复用记录（无重复写观察量，验证记录与结果复用本身）。"""
    session, user = skill_env["session"], skill_env["user"]
    skill, _ = _mk_skill(session, user.id)
    files = _files(_wf_lookup())
    run_id, _ = _drive_to_success(skill_env, saver, monkeypatch, batch=[
        ToolCallAggregated(id="dr1", name="manage_workflows",
                           arguments=json.dumps({
                               "action": "save_draft", "skill_id": skill.id,
                               "files": files})),
        _ask("草稿保存了吗？"),
    ])

    payload = _tool_payloads(saver, skill_env, run_id)["dr1"]
    assert payload.get("saved") is True and "error" not in payload, payload
    records = _records(session, run_id)
    assert [r.call_id for r in records] == ["dr1"]


def test_same_call_conflicting_arguments_rejected_closed_form(env):
    """门禁 4：同一调用标识换参数 → 关闭式冲突 + 审计，业务不再执行。"""
    from app.modules.agent.tool_idempotency import (
        ToolCallConflict,
        execute_recorded_write,
    )
    from app.modules.runtime.records import event_exists

    session, user = env["session"], env["user"]
    run_id = uuid.uuid4().hex
    session.add(Run(id=run_id, kind="workflow_run", status="running",
                    owner_user_id=user.id))
    session.commit()
    calls: list[int] = []

    def business(session_arg):
        calls.append(1)
        return {"n": len(calls), "ok": True}

    first = execute_recorded_write(
        run_id, "manage_workflows",
        json.dumps({"action": "delete", "skill_id": "s1"}), "callX", business)
    # R2.2 起 execute_recorded_write 返回 RecordedWriteOutcome：
    # result 是业务结果，replayed 标记是否复用记录（首次执行必为 False）
    assert first.result == {"n": 1, "ok": True} and first.replayed is False

    with pytest.raises(ToolCallConflict):
        execute_recorded_write(
            run_id, "manage_workflows",
            json.dumps({"action": "delete", "skill_id": "s2"}), "callX", business)
    assert calls == [1]  # 参数不一致：业务绝不再次执行
    # 审计事件留痕（同一调用只留一条）
    assert event_exists(run_id, "tool_call_conflict", call_id="callX")

    # 不同合法调用标识：正常执行
    second = execute_recorded_write(
        run_id, "manage_workflows",
        json.dumps({"action": "delete", "skill_id": "s2"}), "callY", business)
    assert second.result == {"n": 2, "ok": True} and second.replayed is False


def test_read_actions_and_read_tools_not_recorded(env):
    """只读操作不入记录表（list/summary/校验/仓库浏览可重复执行）。"""
    from app.modules.agent.repository_tools import (
        make_browse_repository_executor,
    )
    from app.modules.agent.skill_tools import make_manage_workflows_executor
    from app.modules.tools.authorization import get_actor_scope

    session, user = env["session"], env["user"]
    run_id = uuid.uuid4().hex
    session.add(Run(id=run_id, kind="workflow_run", status="running",
                    owner_user_id=user.id))
    session.commit()
    actor = get_actor_scope(user.id)

    manage = make_manage_workflows_executor(actor, record_run_id=run_id)
    out = json.loads(manage("manage_workflows", json.dumps({"action": "list"}),
                            "read1"))
    assert "skills" in out
    browse = make_browse_repository_executor(actor)
    browse_out = json.loads(browse("browse_skill_repository",
                                   json.dumps({"action": "search"}), "read2"))
    assert "error" not in browse_out
    assert _records(session, run_id) == []
