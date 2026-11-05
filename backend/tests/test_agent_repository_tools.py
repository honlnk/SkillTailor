"""P08-10 仓库三工具测试：browse_skill_repository / install_skill / upload_skill。

- 注册表：build_tool_schemas 恰好八个工具（TOOL_NAMES 锁定，与 api-client
  contracts.ts 同清单）；三工具 Schema 的 action 枚举与必填项完整；
- browse：只读经执行器走通 搜索/技能详情/版本详情/兼容检查/下载，可见性
  与页面同源（他人未发布 permission_denied 结构化回填，不抛出）；
- install/upgrade：与页面共用同一实现——安装出副本与事实行、同版本/其它
  版本/未安装/pending 守卫错误结构化回填给模型；
- upload：confirm_share 非 true 在进服务前即拒（missing_share_intent，
  零落库）；显式 true 才创建 pending 版本并绑定选定修订；他人技能
  permission_denied；
- 场景限制：固定流程校验器（真实契约注册表）拒绝三工具作为 tool 节点
  （见 workflow_validation/test_validation.py 的参数化，此处用服务端注册表
  复核一次）。
"""

from __future__ import annotations

import json
import uuid

import pytest
from sqlalchemy import delete, func, select

from app.infrastructure.db import get_session_factory
from app.modules.agent.repository_tools import (
    BROWSE_ACTIONS,
    BROWSE_TOOL,
    INSTALL_ACTIONS,
    INSTALL_TOOL,
    UPLOAD_TOOL,
    build_repository_tool_schemas,
    make_browse_repository_executor,
    make_install_skill_executor,
    make_upload_skill_executor,
)
from app.modules.agent.skill_tools import MANAGE_TOOL, VALIDATE_TOOL
from app.modules.agent.tools import (
    ASK_TOOL,
    QUERY_TOOL,
    RUN_WORKFLOW_TOOL,
    TOOL_NAMES,
    build_tool_schemas,
)
from app.modules.conversations.models import Conversation, ConversationMessage
from app.modules.identity import models as identity_models
from app.modules.identity import service as identity_service
from app.modules.jobs_models import Job
from app.modules.repository import models, service, storage
from app.modules.runtime_models import Run, RunEvent
from app.modules.skills import models as skill_models
from app.modules.skills import storage as skill_storage
from app.modules.tools.authorization import ActorScope

PASSWORD = "t-P810-pw-abcdef-123456"


def _wf(marker: str) -> dict:
    return {
        "schema_version": "1.0",
        "id": "repo-tool-look",
        "inputs_schema": {
            "type": "object",
            "properties": {"order_id": {"type": "integer", "minimum": 1}},
            "required": ["order_id"],
        },
        "dependencies": [{"tool": "query_database", "contract_version": "1"}],
        "entry": "lookup",
        "nodes": [
            {"id": "lookup", "type": "tool", "tool": "query_database",
             "arguments": {"datasource": "demo-business", "resource": "orders",
                           "filters": [{"field": "id", "op": "eq",
                                        "value": {"ref": "inputs#/order_id"}}],
                           "limit": 1},
             "next": "done"},
            {"id": "done", "type": "output",
             "value": {"order": {"ref": "steps.lookup#/data/0"}}},
        ],
    }


def _files(marker: str) -> dict[str, str]:
    return {
        "SKILL.md": f"# 仓库工具技能\n按订单号查询订单（{marker}）。",
        "workflow.json": json.dumps(_wf(marker), ensure_ascii=False),
    }


@pytest.fixture()
def env():
    session = get_session_factory()()
    prefix = f"t-p810-{uuid.uuid4().hex[:8]}"
    author, _ = identity_service.create_user(
        session, actor_role="admin", username=f"{prefix}-author",
        password=PASSWORD, display_name="P08-10 作者", customer_ids=[1])
    installer, _ = identity_service.create_user(
        session, actor_role="admin", username=f"{prefix}-installer",
        password=PASSWORD, display_name="P08-10 安装者", customer_ids=[1])

    # v1/v2 已发布（安装与升级），v3 待验证（守卫与可见性）
    personal, rev1 = skill_storage.create_skill(
        session, owner_user_id=author.id, name="仓库工具源技能",
        files=_files("v1"))
    v1 = service.upload_from_revision(
        session, actor_user_id=author.id, skill_id=personal.id,
        revision_id=rev1.id, display_version="1.0.0", confirm_share=True,
        name="仓库工具共享技能")
    storage.set_version_status(session, version_id=v1.id, to_status="published")
    rev2 = skill_storage.save_revision(
        session, actor_user_id=author.id, skill_id=personal.id,
        files=_files("v2"), display_version="个人 2")
    v2 = service.upload_from_revision(
        session, actor_user_id=author.id, skill_id=personal.id,
        revision_id=rev2.id, display_version="2.0.0", confirm_share=True,
        repository_skill_id=v1.repository_skill_id)
    storage.set_version_status(session, version_id=v2.id, to_status="published")
    rev3 = skill_storage.save_revision(
        session, actor_user_id=author.id, skill_id=personal.id,
        files=_files("v3"), display_version="个人 3")
    v3 = service.upload_from_revision(
        session, actor_user_id=author.id, skill_id=personal.id,
        revision_id=rev3.id, display_version="3.0.0", confirm_share=True,
        repository_skill_id=v1.repository_skill_id)
    session.commit()

    yield {
        "session": session, "author": author, "installer": installer,
        "personal": personal, "rev1": rev1, "rev2": rev2, "rev3": rev3,
        "skill": v1.repository_skill_id, "v1": v1, "v2": v2, "v3": v3,
    }

    session.rollback()
    uid = [author.id, installer.id]
    # 对话级用例留下运行/任务/会话行（先于用户删除）。消息有 run_id 外键，
    # 必须先删消息再删运行（含孤儿消息：conversation 可能已被早前清理删除）。
    run_ids = list(session.execute(
        select(Run.id).where(Run.owner_user_id.in_(uid))).scalars())
    conv_ids = list(session.execute(
        select(Conversation.id).where(Conversation.owner_user_id.in_(uid))
    ).scalars())
    if run_ids or conv_ids:
        session.execute(delete(ConversationMessage).where(
            ConversationMessage.run_id.in_(run_ids)
            | ConversationMessage.conversation_id.in_(conv_ids)))
    if run_ids:
        session.execute(delete(RunEvent).where(RunEvent.task_id.in_(run_ids)))
        session.execute(delete(Job).where(Job.run_id.in_(run_ids)))
        session.execute(delete(Run).where(Run.id.in_(run_ids)))
    if conv_ids:
        session.execute(delete(Conversation).where(Conversation.id.in_(conv_ids)))
    # 测试内可能新建第二个共享技能（upload 用例）：按作者收集全部共享技能
    repo_ids = list(session.execute(select(models.RepositorySkill.id).where(
        models.RepositorySkill.created_by == author.id)).scalars().all())
    session.execute(models.RepositorySkill.__table__.update().where(
        models.RepositorySkill.id.in_(repo_ids)).values(recommended_version_id=None))
    session.execute(delete(models.Installation).where(
        models.Installation.user_id.in_(uid)))
    session.execute(delete(skill_models.Skill).where(
        skill_models.Skill.owner_user_id.in_(uid)))
    for ver in session.execute(select(models.RepositoryVersion.id).where(
            models.RepositoryVersion.repository_skill_id.in_(repo_ids))
            ).scalars().all():
        session.execute(delete(models.RepositoryFile).where(
            models.RepositoryFile.version_id == ver))
    session.execute(delete(models.RepositoryVersion).where(
        models.RepositoryVersion.repository_skill_id.in_(repo_ids)))
    session.execute(delete(models.RepositorySkill).where(
        models.RepositorySkill.id.in_(repo_ids)))
    for user_id in uid:
        session.execute(delete(identity_models.AuthSession).where(
            identity_models.AuthSession.user_id == user_id))
        session.execute(delete(identity_models.UserCustomerScope).where(
            identity_models.UserCustomerScope.user_id == user_id))
        session.execute(delete(identity_models.User).where(
            identity_models.User.id == user_id))
    session.commit()
    session.close()


def _actor(user_id: str) -> ActorScope:
    return ActorScope(user=user_id, customer_ids=frozenset(), registered=True)


def _call(executor, tool: str, **args) -> dict:
    return json.loads(executor(tool, json.dumps(args, ensure_ascii=False), "call-1"))


# ---------------------------------------------------------------- 注册表与 Schema


def test_repository_tools_complete_the_eight_tool_registry():
    schemas = {t["function"]["name"]: t for t in build_tool_schemas()}
    # 首版八个工具恰好注册（计划 2.3 节），不多不少
    assert set(schemas) == set(TOOL_NAMES) == {
        QUERY_TOOL, ASK_TOOL, MANAGE_TOOL, VALIDATE_TOOL, RUN_WORKFLOW_TOOL,
        BROWSE_TOOL, INSTALL_TOOL, UPLOAD_TOOL}
    assert len(TOOL_NAMES) == 8

    repo = {t["function"]["name"]: t for t in build_repository_tool_schemas()}
    assert set(repo) == {BROWSE_TOOL, INSTALL_TOOL, UPLOAD_TOOL}

    browse = repo[BROWSE_TOOL]["function"]["parameters"]
    assert browse["required"] == ["action"]
    assert browse["additionalProperties"] is False
    assert set(browse["properties"]["action"]["enum"]) == set(BROWSE_ACTIONS)

    install = repo[INSTALL_TOOL]["function"]["parameters"]
    assert install["required"] == ["action", "version_id"]
    assert install["additionalProperties"] is False
    assert set(install["properties"]["action"]["enum"]) == set(INSTALL_ACTIONS)

    upload = repo[UPLOAD_TOOL]["function"]["parameters"]
    # 共享意图必须显式传入（缺省不能是共享）
    assert upload["required"] == ["skill_id", "revision_id", "display_version",
                                  "confirm_share"]
    assert upload["properties"]["confirm_share"]["type"] == "boolean"


def test_repository_tools_forbidden_in_fixed_workflows():
    """固定流程只能声明 query_database/ask_user（A06）：真实契约注册表下，
    仓库三工具作为 tool 节点一律被统一校验器拒绝。"""
    from app.modules.runtime.workflow_validation import validate_workflow
    from app.modules.skills import contracts as skill_contracts

    contracts = skill_contracts.tool_contracts()
    assert set(contracts) == {QUERY_TOOL, ASK_TOOL}
    for tool in (BROWSE_TOOL, INSTALL_TOOL, UPLOAD_TOOL):
        workflow = _wf("guard")
        workflow["nodes"][0]["tool"] = tool
        issues = validate_workflow(workflow, tool_contracts=contracts)
        assert issues, f"{tool} 不应允许进入固定流程"


# ---------------------------------------------------------------- browse（只读）


def test_browse_executor_reads_through_service(env):
    installer = _actor(env["installer"].id)
    browse = make_browse_repository_executor(installer)

    # 搜索：安装者只见已发布版本（v3 待验证不可见）
    result = _call(browse, BROWSE_TOOL, action="search", q="仓库工具")
    assert len(result["skills"]) == 1
    entry = result["skills"][0]
    assert entry["repository_skill_id"] == env["skill"]
    assert [v["version_no"] for v in entry["versions"]] == [2, 1]
    assert entry["my_installation"] is None

    # 技能详情 + 版本详情（输入/依赖/节点/文件）
    detail = _call(browse, BROWSE_TOOL, action="skill_detail",
                   repository_skill_id=env["skill"])
    assert detail["author_name"] == "P08-10 作者"
    version = _call(browse, BROWSE_TOOL, action="version_detail",
                    version_id=env["v1"].id)
    assert version["repository_skill_name"] == "仓库工具共享技能"
    assert version["dependencies"] == [{"tool": "query_database",
                                        "contract_version": "1"}]
    assert version["inputs_schema"]["required"] == ["order_id"]
    assert {f["path"] for f in version["files"]} == {"SKILL.md", "workflow.json"}

    # 兼容检查通过；下载带文件全集与内容哈希
    compat = _call(browse, BROWSE_TOOL, action="compatibility",
                   version_id=env["v1"].id)
    assert compat["compatible"] is True and compat["issues"] == []
    download = _call(browse, BROWSE_TOOL, action="download",
                     version_id=env["v1"].id)
    assert download["content_hash"] == env["v1"].content_hash
    assert "（v1）" in download["files"]["SKILL.md"]

    # 可见性与页面同源：他人未发布 permission_denied 结构化回填；不存在 not_found
    denied = _call(browse, BROWSE_TOOL, action="version_detail",
                   version_id=env["v3"].id)
    assert denied["error"] == "permission_denied"
    missing = _call(browse, BROWSE_TOOL, action="skill_detail",
                    repository_skill_id="none")
    assert missing["error"] == "not_found"
    # 参数错误
    assert _call(browse, BROWSE_TOOL, action="search", q=123)["error"] == "invalid_arguments"
    assert _call(browse, BROWSE_TOOL, action="bad_action")["error"] == "invalid_action"
    assert _call(browse, BROWSE_TOOL, action="version_detail")["error"] == "invalid_arguments"


def test_browse_is_read_only(env):
    """browse 不产生任何写副作用：技能/版本/安装行数不变。"""
    session = env["session"]

    def counts() -> tuple:
        return tuple(session.execute(
            select(func.count()).select_from(t)).scalar_one()
            for t in (models.RepositorySkill, models.RepositoryVersion,
                      models.Installation, skill_models.Skill))

    session.rollback()  # 建立新快照后再读
    before = counts()
    browse = make_browse_repository_executor(_actor(env["installer"].id))
    _call(browse, BROWSE_TOOL, action="search")
    _call(browse, BROWSE_TOOL, action="skill_detail", repository_skill_id=env["skill"])
    _call(browse, BROWSE_TOOL, action="download", version_id=env["v2"].id)
    session.rollback()
    assert counts() == before


# ---------------------------------------------------------------- install / upgrade


def test_install_upgrade_executor_through_service(env):
    installer = _actor(env["installer"].id)
    install = make_install_skill_executor(installer)
    browse = make_browse_repository_executor(installer)

    # 守卫先行：未安装时 upgrade 指引先安装
    no_install = _call(install, INSTALL_TOOL, action="upgrade", version_id=env["v2"].id)
    assert no_install["error"] == "conflict" and "先安装" in no_install["message"]

    # 首次安装：副本 + 事实行，返回可追踪标识
    installed = _call(install, INSTALL_TOOL, action="install",
                      version_id=env["v1"].id)
    assert installed["skill_id"] and installed["revision_no"] == 1
    assert installed["content_hash"] == env["v1"].content_hash

    # 详情反映当前安装（升级入口数据源）
    detail = _call(browse, BROWSE_TOOL, action="skill_detail",
                   repository_skill_id=env["skill"])
    assert detail["my_installation"]["version_id"] == env["v1"].id

    # 守卫错误结构化回填：同版本 / 其它版本指引升级 / pending
    same = _call(install, INSTALL_TOOL, action="install", version_id=env["v1"].id)
    assert same["error"] == "conflict" and "已安装该版本" in same["message"]
    other = _call(install, INSTALL_TOOL, action="install", version_id=env["v2"].id)
    assert other["error"] == "conflict" and "升级" in other["message"]
    pending = _call(install, INSTALL_TOOL, action="install", version_id=env["v3"].id)
    assert pending["error"] == "conflict" and "已发布" in pending["message"]

    # 升级到 v2：同一副本追加修订
    upgraded = _call(install, INSTALL_TOOL, action="upgrade", version_id=env["v2"].id)
    assert upgraded["skill_id"] == installed["skill_id"]
    assert upgraded["revision_no"] == 2
    assert upgraded["previous_version_id"] == env["v1"].id

    # 事实行历史：v1 superseded、v2 installed
    session = env["session"]
    session.rollback()  # 执行器独立事务提交后释放快照再断言
    rows = session.execute(select(models.Installation).where(
        models.Installation.user_id == env["installer"].id)).scalars().all()
    by_version = {r.repository_version_id: r.status for r in rows}
    assert by_version[env["v1"].id] == "superseded"
    assert by_version[env["v2"].id] == "installed"

    # 参数错误
    assert _call(install, INSTALL_TOOL, action="install")["error"] == "missing_version_id"
    assert _call(install, INSTALL_TOOL, action="bad")["error"] == "invalid_action"
    assert json.loads(install(INSTALL_TOOL, "不是json"))["error"] == "invalid_arguments"


# ---------------------------------------------------------------- upload（共享意图闸门）


def test_upload_executor_requires_explicit_share_intent(env):
    author = _actor(env["author"].id)
    upload = make_upload_skill_executor(author)
    session = env["session"]

    def version_rows() -> int:
        session.rollback()
        return session.execute(select(func.count()).select_from(
            models.RepositoryVersion)).scalar_one()

    # 缺 confirm_share / false / 字符串 "true" 都不进服务层——零落库
    before = version_rows()
    missing = _call(upload, UPLOAD_TOOL, skill_id=env["personal"].id,
                    revision_id=env["rev1"].id, display_version="9.0.0")
    assert missing["error"] == "missing_share_intent" and "共享意图" in missing["message"]
    falsy = _call(upload, UPLOAD_TOOL, skill_id=env["personal"].id,
                  revision_id=env["rev1"].id, display_version="9.0.0",
                  confirm_share=False)
    assert falsy["error"] == "missing_share_intent"
    truthy_string = _call(upload, UPLOAD_TOOL, skill_id=env["personal"].id,
                          revision_id=env["rev1"].id, display_version="9.0.0",
                          confirm_share="true")
    assert truthy_string["error"] == "missing_share_intent"
    assert version_rows() == before

    # 显式 true：绑定选定修订创建 pending 版本（内容与修订一致）
    uploaded = _call(upload, UPLOAD_TOOL, skill_id=env["personal"].id,
                     revision_id=env["rev1"].id, display_version="1.5.0",
                     confirm_share=True, name="仓库工具新共享技能")
    assert uploaded["status"] == "pending"
    assert uploaded["source_revision_id"] == env["rev1"].id
    assert uploaded["content_hash"] == env["rev1"].content_hash
    assert version_rows() == before + 1

    # 续传到本人共享技能：版本号递增
    again = _call(upload, UPLOAD_TOOL, skill_id=env["personal"].id,
                  revision_id=env["rev2"].id, display_version="2.5.0",
                  confirm_share=True, repository_skill_id=env["skill"])
    assert again["version_no"] == 4 and again["status"] == "pending"

    # 归属：他人技能 permission_denied；未知修订 not_found；参数缺失
    denied = make_upload_skill_executor(_actor(env["installer"].id))
    result = _call(denied, UPLOAD_TOOL, skill_id=env["personal"].id,
                   revision_id=env["rev1"].id, display_version="9.0.0",
                   confirm_share=True, name="别人的共享")
    assert result["error"] == "permission_denied"
    result = _call(upload, UPLOAD_TOOL, skill_id=env["personal"].id,
                   revision_id="none", display_version="9.0.0",
                   confirm_share=True, name="未知修订")
    assert result["error"] == "not_found"
    result = _call(upload, UPLOAD_TOOL, skill_id=env["personal"].id,
                   revision_id="", display_version="9.0.0", confirm_share=True)
    assert result["error"] == "invalid_arguments"
    # 新建缺 name 且无续传目标：服务层拒绝（validation_failed）
    result = _call(upload, UPLOAD_TOOL, skill_id=env["personal"].id,
                   revision_id=env["rev1"].id, display_version="9.0.0",
                   confirm_share=True)
    assert result["error"] == "validation_failed"


# ---------------------------------------------------------------- 对话级接线


@pytest.fixture()
def saver():
    from app.infrastructure.checkpointer import build_checkpointer_from_settings

    return build_checkpointer_from_settings()


def test_repository_tools_reachable_through_conversation_graph(
        env, saver, monkeypatch):
    """经真实 Worker 对话路径（agent_runner._build_app 注册表）调用三工具：
    脚本模型第一轮 browse 搜索、第二轮 install 安装、第三轮汇总回答——
    证明对话 Agent 侧接线完整（页面之外的第二入口），结果以 ToolMessage
    回填给下一轮模型。"""
    from app.modules.agent.loop import AgentTurnResult
    from app.modules.conversations import agent_runner
    from app.modules.conversations.service import (
        create_conversation,
        submit_message,
    )
    from app.modules.models.model_entry import ToolCallAggregated
    from app.modules.worker import run_worker_once

    seen: list[list[dict]] = []

    def factory(*, actor, run, tools):
        # 图构建时八个工具完整传给模型入口
        assert {t["function"]["name"] for t in tools} == set(TOOL_NAMES)

        def chat(messages):
            seen.append(list(messages))
            if len(seen) == 1:
                return AgentTurnResult(ok=True, content="", tool_calls=[
                    ToolCallAggregated(
                        id="b1", name=BROWSE_TOOL,
                        arguments=json.dumps(
                            {"action": "search", "q": "仓库工具"},
                            ensure_ascii=False))])
            if len(seen) == 2:
                return AgentTurnResult(ok=True, content="", tool_calls=[
                    ToolCallAggregated(
                        id="i1", name=INSTALL_TOOL,
                        arguments=json.dumps(
                            {"action": "install", "version_id": env["v1"].id}))])
            return AgentTurnResult(ok=True, content="已找到并安装共享技能。")
        return chat

    monkeypatch.setattr(agent_runner, "chat_factory", factory)

    session = env["session"]
    conv = create_conversation(
        session, owner_user_id=env["installer"].id).id
    result = submit_message(session, conversation_id=conv,
                            owner_user_id=env["installer"].id,
                            content="帮我找个查订单的共享技能装上")
    outcome = run_worker_once(saver, f"t-p810-{uuid.uuid4().hex[:8]}",
                              lease_seconds=60)
    session.commit()

    assert outcome["kind"] == "conversation_run"
    assert outcome["outcome"]["status"] == "succeeded"

    # 系统说明含共享仓库段；第二轮收到 browse 的真实结果
    assert "共享技能仓库" in seen[0][0]["content"]
    browse_result = json.loads(next(
        m for m in seen[1] if m.get("role") == "tool")["content"])
    assert browse_result["skills"][0]["repository_skill_id"] == env["skill"]
    # 第三轮消息含全部历史：install 结果是最后一条 tool 消息
    install_result = json.loads(next(
        m for m in reversed(seen[2]) if m.get("role") == "tool")["content"])
    assert install_result["content_hash"] == env["v1"].content_hash

    # 落库：运行成功；副本在安装者名下且来源指针可追踪
    run = session.get(Run, result["run_id"])
    assert run.status == "succeeded"
    session.rollback()
    copy = session.get(skill_models.Skill, install_result["skill_id"])
    assert copy.owner_user_id == env["installer"].id
    assert copy.source_repository_version_id == env["v1"].id
