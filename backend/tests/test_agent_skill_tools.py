"""P07-01 技能管理工具测试：manage_workflows / validate_workflow 接入 Agent。

- Schema 汇总：build_tool_schemas 含 5 个工具，manage 的 action 枚举完整；
- validate_workflow：纯校验零状态变更，issue 与统一校验器同构
  （code/node_id/config_path/reason/fix_hint），坏流程图给出可定位问题；
- manage_workflows：与页面共用 skills 服务，经执行器走完
  新建 → 查看/读文件 → 草稿（不校验图）→ 存修订（必过校验，坏图被拒）→
  修订历史 → 改名/启停（幂等）→ 删除 的完整生命周期；
- 归属：他人技能读写/删除一律 permission_denied；错误结构化回填不抛出；
- 循环级：validate_workflow 结果以 ToolMessage 回填给下一轮模型。
"""

from __future__ import annotations

import json
import uuid

import pytest
from sqlalchemy import delete, func, select
from langgraph.checkpoint.memory import MemorySaver

from app.infrastructure.db import get_session_factory
from app.modules.agent.loop import (
    STOP_COMPLETED,
    AgentLimits,
    AgentTurnResult,
    build_agent_graph,
    initial_state,
)
from app.modules.agent.skill_tools import (
    MANAGE_TOOL,
    VALIDATE_TOOL,
    build_skill_tool_schemas,
    make_manage_workflows_executor,
    make_validate_workflow_executor,
)
from app.modules.agent.tools import build_tool_schemas
from app.modules.identity import models as identity_models
from app.modules.identity import service as identity_service
from app.modules.models.model_entry import ToolCallAggregated
from app.modules.skills import models
from app.modules.tools.authorization import ActorScope


# ---------------------------------------------------------------- 公共构造


def _wf_lookup() -> dict:
    """合法流程：查订单 → 存在/不存在分支 → 各自输出。"""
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
             "test": {"op": "exists", "value": {"ref": "steps.lookup#/data/0"}},
             "true": "found", "false": "missing"},
            {"id": "found", "type": "output",
             "value": {"mode": "found",
                       "order": {"ref": "steps.lookup#/data/0"}}},
            {"id": "missing", "type": "output",
             "value": {"mode": "not_found",
                       "order_id": {"ref": "inputs#/order_id"}}},
        ],
    }


def _wf_broken_entry() -> dict:
    """结构可解析但入口不存在：统一校验器给出 entry_missing。"""
    workflow = _wf_lookup()
    workflow["entry"] = "no_such_node"
    return workflow


def _files(workflow: dict) -> dict[str, str]:
    return {"SKILL.md": "# 测试技能\n查询订单。",
            "workflow.json": json.dumps(workflow, ensure_ascii=False)}


@pytest.fixture()
def users():
    session = get_session_factory()()
    prefix = f"t-p701-{uuid.uuid4().hex[:8]}"
    owner, _ = identity_service.create_user(
        session, actor_role="admin", username=f"{prefix}-owner",
        password="t-P701-pw-abcdef-123456", display_name="P07-01 所有者")
    other, _ = identity_service.create_user(
        session, actor_role="admin", username=f"{prefix}-other",
        password="t-P701-pw-abcdef-123456", display_name="P07-01 他人")
    yield owner.id, other.id
    for table in (models.SkillFile, models.SkillRevision, models.Skill):
        session.execute(delete(table))
    for user in (owner.id, other.id):
        session.execute(
            delete(identity_models.UserCustomerScope)
            .where(identity_models.UserCustomerScope.user_id == user))
        session.execute(
            delete(identity_models.User).where(identity_models.User.id == user))
    session.commit()
    session.close()


def _actor(user_id: str) -> ActorScope:
    return ActorScope(user=user_id, customer_ids=frozenset(), registered=True)


def _call(executor, **args) -> dict:
    name = args.pop("_name", MANAGE_TOOL)
    return json.loads(executor(name, json.dumps(args, ensure_ascii=False), "call-1"))


# ---------------------------------------------------------------- Schema 汇总


def test_skill_tools_in_catalog():
    schemas = {t["function"]["name"]: t for t in build_tool_schemas()}
    assert set(schemas) == {"query_database", "ask_user", "run_workflow",
                            MANAGE_TOOL, VALIDATE_TOOL}
    assert {t["function"]["name"] for t in build_skill_tool_schemas()} == {
        MANAGE_TOOL, VALIDATE_TOOL}

    manage = schemas[MANAGE_TOOL]["function"]["parameters"]
    assert manage["required"] == ["action"]
    assert manage["additionalProperties"] is False
    assert set(manage["properties"]["action"]["enum"]) == {
        "list", "summary", "read_file", "read_workflow", "create", "save_draft",
        "discard_draft", "save_revision", "list_revisions", "rename",
        "set_status", "delete"}
    assert manage["properties"]["status"]["enum"] == ["enabled", "disabled"]

    validate = schemas[VALIDATE_TOOL]["function"]["parameters"]
    assert validate["required"] == ["files"]
    assert validate["additionalProperties"] is False


# ---------------------------------------------------------------- validate_workflow


def test_validate_executor_reports_structured_issues(users):
    owner, _ = users
    executor = make_validate_workflow_executor(_actor(owner))

    # 合法文件集通过
    ok = _call(executor, _name=VALIDATE_TOOL, files=_files(_wf_lookup()))
    assert ok["valid"] is True and ok["issues"] == []

    # 坏入口：统一校验器的 entry_missing（带节点定位与修正提示）
    bad = _call(executor, _name=VALIDATE_TOOL, files=_files(_wf_broken_entry()))
    assert bad["valid"] is False
    entry_issue = next(i for i in bad["issues"] if i["code"] == "entry_missing")
    assert entry_issue["config_path"] == "entry"
    assert entry_issue["fix_hint"]
    assert all(set(i) == {"code", "node_id", "config_path", "reason", "fix_hint"}
               for i in bad["issues"])

    # 文件集层面：缺 SKILL.md
    missing = _call(executor, _name=VALIDATE_TOOL,
                    files={"workflow.json": _files(_wf_lookup())["workflow.json"]})
    assert missing["valid"] is False
    assert any(i["code"] == "missing_required_file" and i["config_path"] == "SKILL.md"
               for i in missing["issues"])

    # 参数错误
    assert _call(executor, _name=VALIDATE_TOOL, files="不是映射")["error"] == "invalid_arguments"
    assert json.loads(executor(VALIDATE_TOOL, "不是json"))["error"] == "invalid_arguments"

    # 纯校验：不创建任何技能/修订行
    session = get_session_factory()()
    try:
        assert session.execute(
            select(func.count()).select_from(models.Skill)
            .where(models.Skill.owner_user_id == owner)).scalar_one() == 0
    finally:
        session.close()


# ---------------------------------------------------------------- manage_workflows 生命周期


def test_manage_lifecycle_through_executor(users):
    owner, _ = users
    executor = make_manage_workflows_executor(_actor(owner))

    # 新建（必过全图校验）
    created = _call(executor, action="create", name="订单查询",
                    files=_files(_wf_lookup()))
    skill_id = created["skill_id"]
    assert created["revision_no"] == 1

    # 查看：摘要（文件清单）→ 单文件 → 解析后的 workflow
    summary = _call(executor, action="summary", skill_id=skill_id)
    assert {f["path"] for f in summary["files"]} == {"SKILL.md", "workflow.json"}
    assert _call(executor, action="read_file", skill_id=skill_id,
                 path="SKILL.md")["content"].startswith("# 测试技能")
    assert _call(executor, action="read_workflow",
                 skill_id=skill_id)["workflow"]["id"] == "order-look"

    # 草稿接受坏流程图（只做文件限制）；存修订必须过全图校验
    assert _call(executor, action="save_draft", skill_id=skill_id,
                 files=_files(_wf_broken_entry()))["saved"] is True
    rejected = _call(executor, action="save_revision", skill_id=skill_id)
    assert rejected["error"] and "entry_missing" in rejected["message"]
    # 坏草稿没有被保存：仍是修订 1、草稿保留
    summary = _call(executor, action="summary", skill_id=skill_id)
    assert summary["revision_no"] == 1

    # 修正草稿后保存为新修订（修订 1 保持不变）
    assert _call(executor, action="save_draft", skill_id=skill_id,
                 files=_files(_wf_lookup()))["saved"] is True
    saved = _call(executor, action="save_revision", skill_id=skill_id,
                  display_version="v2")
    assert saved["revision_no"] == 2 and saved["display_version"] == "v2"

    listing = _call(executor, action="list")
    mine = [s for s in listing["skills"] if s["skill_id"] == skill_id]
    assert mine and mine[0]["current_revision_no"] == 2 and not mine[0]["has_draft"]
    revisions = _call(executor, action="list_revisions", skill_id=skill_id)["revisions"]
    assert [r["revision_no"] for r in revisions] == [2, 1]

    # 改名 + 启停（幂等）+ 删除
    assert _call(executor, action="rename", skill_id=skill_id,
                 name="订单查询 v2")["renamed"] is True
    assert _call(executor, action="set_status", skill_id=skill_id,
                 status="disabled")["status"] == "disabled"
    assert _call(executor, action="set_status", skill_id=skill_id,
                 status="disabled")["status"] == "disabled"
    assert _call(executor, action="delete", skill_id=skill_id)["deleted"] is True
    assert _call(executor, action="list")["skills"] == []


# ---------------------------------------------------------------- 归属与错误路径


def test_manage_ownership_and_errors(users):
    owner, other = users
    owner_exec = make_manage_workflows_executor(_actor(owner))
    other_exec = make_manage_workflows_executor(_actor(other))

    created = _call(owner_exec, action="create", name="仅本人",
                    files=_files(_wf_lookup()))
    skill_id = created["skill_id"]

    # 他人：读写/删除一律 permission_denied，结构化回填不抛出
    for args in (
        {"action": "summary", "skill_id": skill_id},
        {"action": "read_file", "skill_id": skill_id, "path": "SKILL.md"},
        {"action": "save_draft", "skill_id": skill_id, "files": _files(_wf_lookup())},
        {"action": "delete", "skill_id": skill_id},
    ):
        assert _call(other_exec, **args)["error"] == "permission_denied"
    # 他人看不到本技能
    assert _call(other_exec, action="list")["skills"] == []

    # 不存在 / 非法 action / 重复名 / 必选文件缺失
    assert _call(owner_exec, action="delete", skill_id="no-such")["error"] == "not_found"
    assert _call(owner_exec, action="explode")["error"] == "invalid_action"
    assert _call(owner_exec, action="create", name="仅本人",
                 files=_files(_wf_lookup()))["error"] == "conflict"
    assert _call(owner_exec, action="create", name="缺文件",
                 files={"SKILL.md": "# 缺流程"})["error"]


# ---------------------------------------------------------------- 循环级回填


class _ValidateChat:
    """第 1 轮调 validate_workflow（坏图），第 2 轮读到 issues 后总结。"""

    def __init__(self) -> None:
        self.seen: list[list[dict]] = []

    def __call__(self, messages: list[dict]) -> AgentTurnResult:
        self.seen.append(list(messages))
        if len(self.seen) == 1:
            return AgentTurnResult(ok=True, content="", tool_calls=[
                ToolCallAggregated(id="v1", name=VALIDATE_TOOL, arguments=json.dumps(
                    {"files": _files(_wf_broken_entry())}, ensure_ascii=False))])
        return AgentTurnResult(ok=True, content="校验未通过：入口节点不存在。")


def test_validate_workflow_result_reaches_next_model_round(users):
    owner, _ = users
    chat = _ValidateChat()
    app = build_agent_graph(
        chat=chat,
        tool_executors={VALIDATE_TOOL: make_validate_workflow_executor(_actor(owner))},
        limits=AgentLimits(max_model_rounds=4, max_tool_calls=4,
                           total_budget_seconds=60),
        saver=MemorySaver(),
    )
    result = app.invoke(initial_state("帮我校验这个技能"), {"configurable": {"thread_id": "t"}})
    assert result["stop_reason"] == STOP_COMPLETED
    tool_message = result["messages"][2]
    payload = json.loads(tool_message["content"])
    assert payload["valid"] is False
    assert any(i["code"] == "entry_missing" for i in payload["issues"])
    # 第 2 轮模型看到的是同一份结构化结果
    assert json.loads(chat.seen[1][2]["content"])["valid"] is False
