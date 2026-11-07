"""P07-01/02 技能管理工具测试：manage_workflows / validate_workflow 接入 Agent。

- Schema 汇总：build_tool_schemas 含 5 个工具，manage 的 action 枚举完整；
- validate_workflow：纯校验零状态变更，issue 与统一校验器同构
  （code/node_id/config_path/reason/fix_hint），坏流程图给出可定位问题；
- manage_workflows：与页面共用 skills 服务，经执行器走完
  新建 → 查看/读文件 → 草稿（不校验图）→ 存修订（必过校验，坏图被拒）→
  修订历史 → 改名/启停（幂等）→ 删除 的完整生命周期；
- 归属：他人技能读写/删除一律 permission_denied；错误结构化回填不抛出；
- 循环级：validate_workflow 结果以 ToolMessage 回填给下一轮模型；
- P07-02 制作循环：起草→校验→修正→保存闭环；校验与修正次数上限
  （SkillAuthoringGuard）超限结构化拒绝、模型如实收尾不假装成功。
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
    MAX_SUBMISSIONS_PER_RUN,
    MAX_VALIDATIONS_PER_RUN,
    VALIDATE_TOOL,
    SkillAuthoringGuard,
    build_skill_tool_schemas,
    make_manage_workflows_executor,
    make_validate_workflow_executor,
    validate_files_structured,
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
    from tests.fixtures import cleanup_owned_skills, cleanup_runs
    # 试运行工具会在用例内创建运行与队列任务：运行没有 owner 外键，
    # 不清会留下可被认领的孤儿任务，毒化后续调度/工作线程用例。
    cleanup_runs(session, [owner.id, other.id])
    cleanup_owned_skills(session, [owner.id, other.id])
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
    # P08-10 起八个工具全部注册；本文件只锁技能管理两项的 Schema
    assert set(schemas) == {
        "query_database", "ask_user", "run_workflow",
        MANAGE_TOOL, VALIDATE_TOOL,
        "browse_skill_repository", "install_skill", "upload_skill"}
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


# ---------------------------------------------------------------- P07-02 制作循环


def _skill_count(owner_id: str) -> int:
    session = get_session_factory()()
    try:
        return session.execute(
            select(func.count()).select_from(models.Skill)
            .where(models.Skill.owner_user_id == owner_id)).scalar_one()
    finally:
        session.close()


def test_guard_limits_validation_and_submissions(users):
    owner, _ = users
    plain = make_manage_workflows_executor(_actor(owner))
    created = _call(plain, action="create", name="守卫基线",
                    files=_files(_wf_lookup()))
    skill_id = created["skill_id"]

    guard = SkillAuthoringGuard()
    vexec = make_validate_workflow_executor(_actor(owner), guard)
    mexec = make_manage_workflows_executor(_actor(owner), guard)
    bad_files = _files(_wf_broken_entry())

    # 校验额度：前 N 次正常出结果，第 N+1 次结构化拒绝
    for _ in range(MAX_VALIDATIONS_PER_RUN):
        assert _call(vexec, _name=VALIDATE_TOOL, files=bad_files)["valid"] is False
    limited = _call(vexec, _name=VALIDATE_TOOL, files=bad_files)
    assert limited["error"] == "validation_limit_reached"
    assert "上限" in limited["message"]
    # 参数错误不占校验额度（没构成一次校验）
    assert json.loads(vexec(VALIDATE_TOOL, "不是json"))["error"] == "invalid_arguments"

    # 修正额度：create/save_draft 各占一次（含被服务拒绝的尝试），其余 action 不占
    for _ in range(MAX_SUBMISSIONS_PER_RUN):
        assert _call(mexec, action="save_draft", skill_id=skill_id,
                     files=bad_files)["saved"] is True
    blocked = _call(mexec, action="save_draft", skill_id=skill_id,
                    files=bad_files)
    assert blocked["error"] == "correction_limit_reached"
    assert _call(mexec, action="list")["skills"]  # 读操作不受影响
    assert guard.validations == MAX_VALIDATIONS_PER_RUN
    assert guard.submissions == MAX_SUBMISSIONS_PER_RUN


class _AuthoringChat:
    """制作循环脚本：起草坏图 → 校验出 issue → 修正 → 校验通过 → create → 收尾。"""

    def __init__(self, name: str) -> None:
        self.seen: list[list[dict]] = []
        self.name = name

    def __call__(self, messages: list[dict]) -> AgentTurnResult:
        self.seen.append(list(messages))
        n = len(self.seen)
        if n == 1:
            files = _files(_wf_broken_entry())
        else:
            files = _files(_wf_lookup())
        if n <= 2:
            return AgentTurnResult(ok=True, content="", tool_calls=[
                ToolCallAggregated(id=f"v{n}", name=VALIDATE_TOOL, arguments=json.dumps(
                    {"files": files}, ensure_ascii=False))])
        if n == 3:
            return AgentTurnResult(ok=True, content="", tool_calls=[
                ToolCallAggregated(id="c1", name=MANAGE_TOOL, arguments=json.dumps(
                    {"action": "create", "name": self.name,
                     "files": files}, ensure_ascii=False))])
        return AgentTurnResult(ok=True, content="技能已创建并通过校验。")


def test_authoring_loop_draft_validate_fix_save(users):
    owner, _ = users
    name = f"循环技能-{uuid.uuid4().hex[:6]}"
    chat = _AuthoringChat(name)
    guard = SkillAuthoringGuard()
    app = build_agent_graph(
        chat=chat,
        tool_executors={
            VALIDATE_TOOL: make_validate_workflow_executor(_actor(owner), guard),
            MANAGE_TOOL: make_manage_workflows_executor(_actor(owner), guard),
        },
        limits=AgentLimits(max_model_rounds=8, max_tool_calls=8,
                           total_budget_seconds=60),
        saver=MemorySaver(),
    )
    result = app.invoke(initial_state("帮我做一个订单查询技能"),
                        {"configurable": {"thread_id": "t"}})
    assert result["stop_reason"] == STOP_COMPLETED
    assert result["final_answer"].startswith("技能已创建")
    assert guard.validations == 2 and guard.submissions == 1

    # 每轮模型看到的上一调用结果：issue → valid → create 成功
    first_issues = json.loads(chat.seen[1][-1]["content"])
    assert first_issues["valid"] is False
    assert any(i["code"] == "entry_missing" for i in first_issues["issues"])
    second = json.loads(chat.seen[2][-1]["content"])
    assert second["valid"] is True
    created = json.loads(chat.seen[3][-1]["content"])
    assert created["skill_id"] and created["revision_no"] == 1

    # 技能真实落库（owner 名下 1 行，名字一致）
    session = get_session_factory()()
    try:
        row = session.execute(
            select(models.Skill).where(
                models.Skill.owner_user_id == owner,
                models.Skill.name == name)).scalar_one()
        assert row.current_revision_id is not None
    finally:
        session.close()


class _StubbornValidateChat:
    """每轮都用同一坏图校验；收到上限错误后停止修改、如实收尾。"""

    def __init__(self) -> None:
        self.seen: list[list[dict]] = []

    def __call__(self, messages: list[dict]) -> AgentTurnResult:
        self.seen.append(list(messages))
        if len(self.seen) > 1:
            last = json.loads(messages[-1]["content"])
            if last.get("error") == "validation_limit_reached":
                return AgentTurnResult(
                    ok=True,
                    content="已达校验次数上限，停止修改。当前问题：入口节点不存在。")
        return AgentTurnResult(ok=True, content="", tool_calls=[
            ToolCallAggregated(id=f"v{len(self.seen)}", name=VALIDATE_TOOL,
                               arguments=json.dumps(
                                   {"files": _files(_wf_broken_entry())},
                                   ensure_ascii=False))])


def test_authoring_loop_validation_limit_reports_honestly(users):
    owner, _ = users
    chat = _StubbornValidateChat()
    guard = SkillAuthoringGuard()
    app = build_agent_graph(
        chat=chat,
        tool_executors={
            VALIDATE_TOOL: make_validate_workflow_executor(_actor(owner), guard),
        },
        limits=AgentLimits(max_model_rounds=8, max_tool_calls=8,
                           total_budget_seconds=60),
        saver=MemorySaver(),
    )
    result = app.invoke(initial_state("做一个永远校验不过的技能"),
                        {"configurable": {"thread_id": "t"}})
    # 模型收到上限错误后自行收尾（不是全局 tool_limit 强停）
    assert result["stop_reason"] == STOP_COMPLETED
    assert "上限" in result["final_answer"]
    assert guard.validations == MAX_VALIDATIONS_PER_RUN
    assert _skill_count(owner) == 0  # 从未通过校验，零落库


class _StubbornCreateChat:
    """绕过校验直接 create 坏图（create 自带校验必拒）；额度耗尽后如实收尾。"""

    def __init__(self, name: str) -> None:
        self.seen: list[list[dict]] = []
        self.name = name

    def __call__(self, messages: list[dict]) -> AgentTurnResult:
        self.seen.append(list(messages))
        if len(self.seen) > 1:
            last = json.loads(messages[-1]["content"])
            if last.get("error") == "correction_limit_reached":
                return AgentTurnResult(
                    ok=True,
                    content="已达修改次数上限，停止提交。创建未成功：入口节点不存在。")
        return AgentTurnResult(ok=True, content="", tool_calls=[
            ToolCallAggregated(id=f"c{len(self.seen)}", name=MANAGE_TOOL,
                               arguments=json.dumps(
                                   {"action": "create", "name": self.name,
                                    "files": _files(_wf_broken_entry())},
                                   ensure_ascii=False))])


def test_authoring_loop_correction_limit_reports_honestly(users):
    owner, _ = users
    chat = _StubbornCreateChat(f"硬创-{uuid.uuid4().hex[:6]}")
    guard = SkillAuthoringGuard()
    app = build_agent_graph(
        chat=chat,
        tool_executors={
            MANAGE_TOOL: make_manage_workflows_executor(_actor(owner), guard),
        },
        limits=AgentLimits(max_model_rounds=8, max_tool_calls=8,
                           total_budget_seconds=60),
        saver=MemorySaver(),
    )
    result = app.invoke(initial_state("直接保存这个技能"),
                        {"configurable": {"thread_id": "t"}})
    assert result["stop_reason"] == STOP_COMPLETED
    assert "上限" in result["final_answer"]
    assert guard.submissions == MAX_SUBMISSIONS_PER_RUN
    assert guard.validations == 0
    assert _skill_count(owner) == 0  # 全部被校验拒绝，零落库


def test_authoring_prompt_states_limits_and_spec():
    from app.modules.skills.prompt import authoring_prompt
    from app.modules.skills import storage

    text = authoring_prompt()
    # 上限与文件规范数值来自同一常量（单一事实来源，运行时插值）
    assert str(MAX_VALIDATIONS_PER_RUN) in text
    assert str(MAX_SUBMISSIONS_PER_RUN) in text
    assert str(storage.MAX_REFERENCE_FILES) in text
    assert str(storage.MAX_TOTAL_BYTES // 1024) in text
    assert "validation_limit_reached" in text
    assert "correction_limit_reached" in text
    # 真实工具契约：业务节点只有 query_database，禁止虚构工具
    assert "query_database" in text
    assert "SKILL.md" in text and "workflow.json" in text


def test_authoring_prompt_example_is_valid_workflow():
    """内嵌样例必须真实可过校验（P07 验收发现：真实模型仅凭要点描述写不出
    合法 workflow.json——样例漂移即回归）。"""
    import json as _json

    from app.modules.skills.prompt import authoring_example, authoring_prompt

    files = {
        "SKILL.md": "# 订单查询示例\n按订单号查询。\n\n- 输入：order_id\n- 输出：明细或摘要",
        "workflow.json": _json.dumps(authoring_example(), ensure_ascii=False),
    }
    assert validate_files_structured(files) == []

    text = authoring_prompt()
    assert "```json" in text and "order-query-example" in text  # 样例已入提示


def test_schema_invalid_reason_names_offending_fields():
    """additionalProperties 反馈点名多余字段（字段名是 schema 层事实），
    供制作循环按反馈自修正（P07 验收发现模型收不到可行动信息）。"""
    from app.modules.runtime.workflow_validation import validate_workflow
    from app.modules.skills import contracts as skill_contracts

    bad = {
        "schema_version": "1.0", "id": "wf-bad",
        "inputs_schema": {"type": "object"},
        "dependencies": [{"tool": "query_database", "contract_version": "1"}],
        "entry": "out", "extra_top": 1,
        "nodes": [{"id": "out", "type": "output",
                   "value": "x", "extra_node": True}],
    }
    issues = validate_workflow(bad, tool_contracts=skill_contracts.tool_contracts())
    extra_top = [i for i in issues if "extra_top" in i.reason]
    extra_node = [i for i in issues if "extra_node" in i.reason]
    assert extra_top and "不允许的字段" in extra_top[0].reason
    assert extra_node and "不允许的字段" in extra_node[0].reason


# ---------------------------------------------------------------- P07-03 成果事件


def test_skill_events_emitted_on_conversation_path(users):
    """对话路径（emit_run_id）发 skill_updated / skill_validated；无 run 零事件。"""
    from app.modules.runtime_models import RunEvent

    owner, _ = users
    run_id = f"t7e-{uuid.uuid4().hex[:30]}"
    plain_run_id = f"t7e-{uuid.uuid4().hex[:30]}"
    vexec = make_validate_workflow_executor(_actor(owner), emit_run_id=run_id)
    mexec = make_manage_workflows_executor(_actor(owner), emit_run_id=run_id)
    vplain = make_validate_workflow_executor(_actor(owner))  # 页面/测试路径

    session = get_session_factory()()
    try:
        def _events(task_id: str) -> list[RunEvent]:
            return session.execute(
                select(RunEvent).where(RunEvent.task_id == task_id)
                .order_by(RunEvent.sequence)).scalars().all()

        # 校验事件：坏图带 issues，好图 valid
        assert _call(vexec, _name=VALIDATE_TOOL,
                     files=_files(_wf_broken_entry()))["valid"] is False
        assert _call(vexec, _name=VALIDATE_TOOL,
                     files=_files(_wf_lookup()))["valid"] is True
        # 修改事件：create → save_draft → save_revision
        created = _call(mexec, action="create", name="事件技能",
                        files=_files(_wf_lookup()))
        skill_id = created["skill_id"]
        assert _call(mexec, action="save_draft", skill_id=skill_id,
                     files=_files(_wf_lookup()))["name"] == "事件技能"
        saved = _call(mexec, action="save_revision", skill_id=skill_id,
                      display_version="v2")
        assert saved["skill_id"] == skill_id and saved["name"] == "事件技能"

        rows = _events(run_id)
        assert [r.event_type for r in rows] == [
            "skill_validated", "skill_validated",
            "skill_updated", "skill_updated", "skill_updated"]
        first = json.loads(json.dumps(rows[0].payload))
        assert first["valid"] is False
        assert any(i["code"] == "entry_missing" for i in first["issues"])
        updates = [json.loads(json.dumps(r.payload)) for r in rows[2:]]
        assert [u["action"] for u in updates] == [
            "create", "save_draft", "save_revision"]
        assert updates[0]["skill_id"] == skill_id
        assert updates[0]["revision_no"] == 1 and updates[0]["name"] == "事件技能"
        assert updates[1]["name"] == "事件技能" and "revision_no" not in updates[1]
        assert updates[2]["revision_no"] == 2

        # 无 emit_run_id 的执行器零事件（页面/测试路径不产生成果事件）
        assert _call(vplain, _name=VALIDATE_TOOL,
                     files=_files(_wf_lookup()))["valid"] is True
        assert _events(plain_run_id) == []

        # 清理：本测试自建的事件行（task_id 无外键，按前缀删除）
        session.execute(delete(RunEvent).where(
            RunEvent.task_id.like("t7e-%")))
        session.commit()
    finally:
        session.close()


# ---------------------------------------------------------------- F5/问题 8+14

def test_model_save_rejection_carries_issue_array(users):
    """F5/问题 8：模型保存（save_revision/create）失败回填与独立校验相同的
    问题数组（code/node_id/config_path/reason/fix_hint），现有错误码保持、
    草稿不变语义保持。"""
    owner, _ = users
    executor = make_manage_workflows_executor(_actor(owner))
    created = _call(executor, action="create", name="错误数组",
                    files=_files(_wf_lookup()))
    skill_id = created["skill_id"]
    bad = _files(_wf_broken_entry())
    assert _call(executor, action="save_draft", skill_id=skill_id,
                 files=bad)["saved"] is True

    independent = validate_files_structured(bad)
    assert independent and any(i["code"] == "entry_missing" for i in independent)

    rejected = _call(executor, action="save_revision", skill_id=skill_id)
    assert rejected["error"]  # 现有错误码保持
    assert rejected["issues"] == independent  # RED：当前回填缺 issues 数组
    entry_issue = next(i for i in rejected["issues"]
                       if i["code"] == "entry_missing")
    assert entry_issue["config_path"] == "entry"
    assert entry_issue["reason"] and entry_issue["fix_hint"]
    assert set(entry_issue) == {"code", "node_id", "config_path", "reason", "fix_hint"}

    # 失败后草稿保持完整：仍是修订 1、草稿可读回
    summary = _call(executor, action="summary", skill_id=skill_id)
    assert summary["revision_no"] == 1 and summary["has_draft"] is True

    # create 路径同样携带问题数组，且零落库
    bad_create = _call(executor, action="create", name="错误数组二", files=bad)
    assert bad_create["error"]
    assert bad_create["issues"] == independent
    session = get_session_factory()()
    try:
        assert session.execute(
            select(func.count()).select_from(models.Skill)
            .where(models.Skill.owner_user_id == owner,
                   models.Skill.name == "错误数组二")).scalar_one() == 0
    finally:
        session.close()


def test_draft_identity_in_result_and_events(users):
    """F5/问题 14：草稿保存结果与成果事件都带同一技能标识——覆盖仅保存
    草稿、连续创建到保存修订；前端凭 skill_id 把仅有草稿的事件回灌定位到
    正确技能（成果卡片与工作区）。"""
    from app.modules.runtime_models import RunEvent

    owner, _ = users
    run_id = f"t5id-{uuid.uuid4().hex[:30]}"
    executor = make_manage_workflows_executor(_actor(owner), emit_run_id=run_id)

    created = _call(executor, action="create", name="草稿标识",
                    files=_files(_wf_lookup()))
    skill_id = created["skill_id"]

    # 仅保存草稿：结果与事件都带同一技能标识
    saved = _call(executor, action="save_draft", skill_id=skill_id,
                  files=_files(_wf_broken_entry()))
    assert saved["saved"] is True
    assert saved["skill_id"] == skill_id  # RED：当前结果缺 skill_id

    def _updates() -> list[dict]:
        session = get_session_factory()()
        try:
            rows = session.execute(
                select(RunEvent).where(RunEvent.task_id == run_id)
                .order_by(RunEvent.sequence)).scalars().all()
            return [json.loads(json.dumps(r.payload)) for r in rows
                    if r.event_type == "skill_updated"]
        finally:
            session.close()

    updates = _updates()
    assert [u["action"] for u in updates] == ["create", "save_draft"]
    assert updates[0]["skill_id"] == skill_id
    assert updates[1]["skill_id"] == skill_id  # RED：当前事件缺 skill_id

    # 连续 创建 → 草稿 → 存修订：全部事件同一技能标识
    assert _call(executor, action="save_draft", skill_id=skill_id,
                 files=_files(_wf_lookup()))["skill_id"] == skill_id
    revision = _call(executor, action="save_revision", skill_id=skill_id)
    assert revision["skill_id"] == skill_id
    updates = _updates()
    assert [u["action"] for u in updates] == [
        "create", "save_draft", "save_draft", "save_revision"]
    assert all(u["skill_id"] == skill_id for u in updates)

    # 清理本用例事件行（task_id 无外键，按前缀删除）
    session = get_session_factory()()
    try:
        session.execute(delete(RunEvent).where(RunEvent.task_id.like("t5id-%")))
        session.commit()
    finally:
        session.close()
