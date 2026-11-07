"""P07-03..07 回归：用户端技能 API（真实 MySQL + 真实 HTTP）。

覆盖：本人清单/摘要/修订历史/流程/文件读取；has_draft 标记；草稿来源
流程/文件视图（P07-04）；运行列表（含试运行快照关联与执行路径，P07-04）；
内容差异（缺省对照 + 显式引用 + 业务摘要，P07-04）；页面发起运行与运行
详情、ask_user 拒绝（P07-05）；保存草稿为新个人修订（P07-06）；改名/启停/
删除/复制（P07-07）；他人对象一律 403 permission_denied（归属过滤在服务层
ensure_owned，与工具路径同一语义）；不存在的技能与白名单外路径 404；未登录
401。
"""

from __future__ import annotations

import datetime as dt
import json
import uuid

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import delete, func, select

from app.infrastructure.db import get_session_factory
from app.main import create_app
from app.modules.identity import models as identity_models
from tests.fixtures import settle_password
from app.modules.identity import service as identity_service, sessions
from app.modules.jobs_models import Job, TaskNotification
from app.modules.runtime_models import Run, RunEvent, RunStep, UserQuestion
from app.modules.skills import crud, inspection, runner, storage
from app.modules.skills import models as skill_models

PASSWORD = "t-P703-pw-abcdef-123456"


def _wf() -> dict:
    return {
        "schema_version": "1.0",
        "id": "order-look",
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
                           "fields": ["id"], "limit": 1},
             "next": "check"},
            {"id": "check", "type": "condition",
             "test": {"op": "exists", "value": {"ref": "steps.lookup#/data/0"}},
             "true": "found", "false": "missing"},
            {"id": "found", "type": "output",
             "value": {"mode": "found"}},
            {"id": "missing", "type": "output",
             "value": {"mode": "not_found"}},
        ],
    }


def _files() -> dict[str, str]:
    return {"SKILL.md": "# API 测试技能\n查询订单。",
            "workflow.json": json.dumps(_wf(), ensure_ascii=False)}


@pytest.fixture()
def env():
    session = get_session_factory()()
    prefix = f"t-p703api-{uuid.uuid4().hex[:8]}"
    user, _ = identity_service.create_user(
        session, actor_role="admin", username=f"{prefix}-user",
        password=PASSWORD, display_name="P07-03 用户")
    other, _ = identity_service.create_user(
        session, actor_role="admin", username=f"{prefix}-other",
        password=PASSWORD, display_name="P07-03 他人")
    skill, revision = storage.create_skill(
        session, owner_user_id=user.id, name="订单存在性查询", files=_files())
    session.commit()

    settle_password(session, [user.id, other.id])  # 建模已改密的正常登录态
    user_token = sessions.login(
        session, username=f"{prefix}-user", password=PASSWORD,
        purpose=identity_models.SESSION_PURPOSE_USER).token
    other_token = sessions.login(
        session, username=f"{prefix}-other", password=PASSWORD,
        purpose=identity_models.SESSION_PURPOSE_USER).token
    client = TestClient(create_app(process="api"))

    yield {
        "session": session, "user": user, "other": other,
        "skill": skill, "revision": revision, "client": client,
        "headers": {"Authorization": f"Bearer {user_token}"},
        "other_headers": {"Authorization": f"Bearer {other_token}"},
    }

    session.rollback()
    # P07-04 用例会创建技能运行（含入队任务）：先清 jobs/事件/步骤/运行再清用户
    run_ids = session.execute(
        select(Run.id).where(Run.kind == runner.RUN_KIND,
                             Run.owner_user_id.in_([user.id, other.id]))
    ).scalars().all()
    if run_ids:
        session.execute(delete(UserQuestion).where(
            UserQuestion.run_id.in_(run_ids)))
        session.execute(delete(Job).where(Job.run_id.in_(run_ids)))
        session.execute(delete(TaskNotification).where(
            TaskNotification.run_id.in_(run_ids)))
        session.execute(delete(RunEvent).where(RunEvent.task_id.in_(run_ids)))
        session.execute(delete(RunStep).where(RunStep.run_id.in_(run_ids)))
        session.execute(delete(Run).where(Run.id.in_(run_ids)))
    from tests.fixtures import cleanup_owned_skills
    cleanup_owned_skills(session, [user.id, other.id])
    for uid in (user.id, other.id):
        session.execute(delete(identity_models.AuthSession).where(
            identity_models.AuthSession.user_id == uid))
        session.execute(delete(identity_models.UserCustomerScope).where(
            identity_models.UserCustomerScope.user_id == uid))
        session.execute(delete(identity_models.User).where(
            identity_models.User.id == uid))
    session.commit()
    session.close()


def test_skills_endpoints_read_shapes(env):
    headers, skill = env["headers"], env["skill"]

    listing = env["client"].get("/api/user/skills", headers=headers)
    assert listing.status_code == 200
    mine = [s for s in listing.json()["skills"] if s["skill_id"] == skill.id]
    assert mine and mine[0]["name"] == "订单存在性查询"
    assert mine[0]["current_revision_no"] == 1 and mine[0]["has_draft"] is False

    summary = env["client"].get(f"/api/user/skills/{skill.id}", headers=headers)
    assert summary.status_code == 200
    body = summary.json()
    assert body["skill_id"] == skill.id and body["revision_no"] == 1
    assert body["has_draft"] is False
    assert {f["path"] for f in body["files"]} == {"SKILL.md", "workflow.json"}

    revisions = env["client"].get(
        f"/api/user/skills/{skill.id}/revisions", headers=headers)
    assert revisions.status_code == 200
    rows = revisions.json()["revisions"]
    assert len(rows) == 1 and rows[0]["is_current"] is True

    workflow = env["client"].get(
        f"/api/user/skills/{skill.id}/workflow", headers=headers)
    assert workflow.status_code == 200
    assert workflow.json()["workflow"]["id"] == "order-look"

    readme = env["client"].get(
        f"/api/user/skills/{skill.id}/files/SKILL.md", headers=headers)
    assert readme.status_code == 200
    assert readme.json()["content"].startswith("# API 测试技能")
    raw = env["client"].get(
        f"/api/user/skills/{skill.id}/files/workflow.json", headers=headers)
    assert raw.status_code == 200
    assert json.loads(raw.json()["content"])["entry"] == "lookup"

    # 白名单外路径 404（不提供路径探测通道）
    bad = env["client"].get(
        f"/api/user/skills/{skill.id}/files/../../etc/passwd", headers=headers)
    assert bad.status_code == 404


def test_skills_draft_flag_reflected(env):
    headers, skill, session = env["headers"], env["skill"], env["session"]
    crud.save_draft(session, actor_user_id=env["user"].id, skill_id=skill.id,
                    files=_files())
    session.commit()

    summary = env["client"].get(f"/api/user/skills/{skill.id}", headers=headers)
    assert summary.json()["has_draft"] is True
    listing = env["client"].get("/api/user/skills", headers=headers)
    mine = [s for s in listing.json()["skills"] if s["skill_id"] == skill.id]
    assert mine[0]["has_draft"] is True


def test_skills_isolated_between_users(env):
    skill = env["skill"]
    # 他人技能：permission_denied（归属过滤在服务层 ensure_owned，403）
    for url in (
        f"/api/user/skills/{skill.id}",
        f"/api/user/skills/{skill.id}/revisions",
        f"/api/user/skills/{skill.id}/workflow",
        f"/api/user/skills/{skill.id}/files/SKILL.md",
    ):
        res = env["client"].get(url, headers=env["other_headers"])
        assert res.status_code == 403, url
    listing = env["client"].get("/api/user/skills", headers=env["other_headers"])
    assert listing.status_code == 200 and listing.json()["skills"] == []

    # 不存在的技能 404；未登录 401
    assert env["client"].get(
        "/api/user/skills/no-such-skill", headers=env["headers"]).status_code == 404
    assert env["client"].get("/api/user/skills").status_code == 401

def _draft_files() -> dict[str, str]:
    """合法草稿（全图校验通过）：移除 found、新增 found2、加可选输入 verbose。"""
    wf = _wf()
    wf["inputs_schema"]["properties"]["verbose"] = {"type": "boolean"}
    wf["nodes"] = [
        {"id": "lookup", "type": "tool", "tool": "query_database",
         "arguments": {"datasource": "demo-business", "resource": "orders",
                       "filters": [{"field": "id", "op": "eq",
                                    "value": {"ref": "inputs#/order_id"}}],
                       "fields": ["id"], "limit": 1},
         "next": "check"},
        {"id": "check", "type": "condition",
         "test": {"op": "exists", "value": {"ref": "steps.lookup#/data/0"}},
         "true": "found2", "false": "missing"},
        {"id": "found2", "type": "output", "value": {"mode": "found_v2"}},
        {"id": "missing", "type": "output", "value": {"mode": "not_found"}},
    ]
    return {"SKILL.md": "# API 测试技能\n查询订单（草稿修订）。",
            "workflow.json": json.dumps(wf, ensure_ascii=False)}


def test_skill_runs_listing_and_draft_sources(env):
    """P07-04 运行列表（新在前、试运行快照关联、执行路径）+ 草稿来源视图。"""
    headers, skill, session = env["headers"], env["skill"], env["session"]

    crud.save_draft(session, actor_user_id=env["user"].id, skill_id=skill.id,
                    files=_draft_files())
    session.commit()

    formal = runner.create_skill_run(
        session, actor_user_id=env["user"].id, skill_id=skill.id,
        inputs={"order_id": 1}, mode="formal")
    formal.status = "succeeded"
    formal.finished_at = dt.datetime.now()
    formal.executed_path = ["lookup", "check", "missing"]
    trial = runner.create_skill_run(
        session, actor_user_id=env["user"].id, skill_id=skill.id,
        inputs={"order_id": 2}, mode="trial")
    trial.status = "failed"
    trial.error = {"code": "query_failed"}
    trial.executed_path = ["lookup"]
    # created_at 秒级精度：相邻创建会同秒，显式错开使"新在前"可确定性断言
    formal.created_at = dt.datetime.now() - dt.timedelta(seconds=5)
    trial.created_at = dt.datetime.now()
    session.commit()

    res = env["client"].get(f"/api/user/skills/{skill.id}/runs", headers=headers)
    assert res.status_code == 200
    runs = res.json()["runs"]
    assert [r["run_id"] for r in runs] == [trial.id, formal.id]  # 新在前
    assert runs[0]["mode"] == "trial" and runs[0]["source"] == "draft"
    assert runs[0]["revision_no"] is None and runs[0]["error_code"] == "query_failed"
    assert runs[0]["executed_path"] == ["lookup"]
    assert runs[1]["mode"] == "formal"
    assert runs[1]["source"] == "current_revision" and runs[1]["revision_no"] == 1
    assert runs[1]["executed_path"] == ["lookup", "check", "missing"]

    # 草稿来源流程/文件视图：制作中盯草稿，与当前修订区分
    draft_wf = env["client"].get(
        f"/api/user/skills/{skill.id}/workflow?source=draft", headers=headers)
    assert draft_wf.status_code == 200
    nodes = {n["id"] for n in draft_wf.json()["workflow"]["nodes"]}
    assert "found2" in nodes and "found" not in nodes
    current_wf = env["client"].get(
        f"/api/user/skills/{skill.id}/workflow", headers=headers)
    assert "found" in {n["id"] for n in current_wf.json()["workflow"]["nodes"]}
    md = env["client"].get(
        f"/api/user/skills/{skill.id}/files/SKILL.md?source=draft",
        headers=headers)
    assert md.status_code == 200 and "草稿修订" in md.json()["content"]

    # 无草稿时 source=draft → 404；隔离与存在性
    crud.discard_draft(session, actor_user_id=env["user"].id, skill_id=skill.id)
    session.commit()
    assert env["client"].get(
        f"/api/user/skills/{skill.id}/workflow?source=draft",
        headers=headers).status_code == 404
    assert env["client"].get(f"/api/user/skills/{skill.id}/runs",
                             headers=env["other_headers"]).status_code == 403
    assert env["client"].get("/api/user/skills/no-such/runs",
                             headers=headers).status_code == 404


def test_skill_diff_summary_and_file_changes(env):
    """P07-04 内容差异：缺省对照视角 + 业务摘要 + 文件差异 + 引用校验。"""
    headers, skill, session = env["headers"], env["skill"], env["session"]

    # 无草稿且单修订：缺省 rev1 → rev1（无前序，空差异如实呈现）
    res = env["client"].get(f"/api/user/skills/{skill.id}/diff", headers=headers)
    assert res.status_code == 200
    body = res.json()
    assert body["from"]["revision_no"] == 1 and body["to"]["revision_no"] == 1
    assert body["files"] == [] and body["truncated"] is False

    # 有草稿：缺省 = 当前修订 → 草稿
    crud.save_draft(session, actor_user_id=env["user"].id, skill_id=skill.id,
                    files=_draft_files())
    session.commit()
    res = env["client"].get(f"/api/user/skills/{skill.id}/diff", headers=headers)
    body = res.json()
    assert body["from"]["revision_no"] == 1 and body["to"]["ref"] == "draft"
    summary = body["summary"]
    assert summary["available"] is True
    assert summary["nodes_added"] == ["found2"]
    assert summary["nodes_removed"] == ["found"]
    assert summary["entry"] is None  # 入口未变
    assert summary["inputs_added"] == ["verbose"]
    files = {f["path"]: f for f in body["files"]}
    assert set(files) == {"SKILL.md", "workflow.json"}
    assert files["workflow.json"]["change"] == "modified"
    assert files["workflow.json"]["lines_added"] > 0
    assert "found2" in files["workflow.json"]["diff"]
    assert files["SKILL.md"]["diff"].startswith("---")

    # 存修订后：显式 rev1 → rev2 同批结构变化；无草稿时缺省 = rev1 → rev2
    rev2 = crud.save_revision_from_draft(
        session, actor_user_id=env["user"].id, skill_id=skill.id)
    session.commit()
    res = env["client"].get(
        f"/api/user/skills/{skill.id}/diff?from={env['revision'].id}&to={rev2.id}",
        headers=headers)
    body = res.json()
    assert body["summary"]["nodes_added"] == ["found2"]
    assert body["from"]["revision_no"] == 1 and body["to"]["revision_no"] == 2
    assert {f["change"] for f in body["files"]} == {"modified"}
    default = env["client"].get(
        f"/api/user/skills/{skill.id}/diff", headers=headers).json()
    assert default["from"]["revision_no"] == 1
    assert default["to"]["revision_no"] == 2

    # 引用校验：draft 引用失效 404、未知修订 404、他人 403
    assert env["client"].get(
        f"/api/user/skills/{skill.id}/diff?to=draft",
        headers=headers).status_code == 404
    assert env["client"].get(
        f"/api/user/skills/{skill.id}/diff?from=bad-ref",
        headers=headers).status_code == 404
    assert env["client"].get(f"/api/user/skills/{skill.id}/diff",
                             headers=env["other_headers"]).status_code == 403

def _ask_wf() -> dict:
    """含 information 型 ask_user 的合法流程（页面路径应拒绝创建运行）。"""
    wf = _wf()
    wf["entry"] = "ask"
    wf["nodes"] = [
        {"id": "ask", "type": "ask_user", "kind": "information",
         "question": "订单号确认",
         "response_schema": {"type": "integer", "minimum": 1},
         "next": "lookup"},
        *wf["nodes"],
    ]
    return wf


def test_page_run_create_detail_and_guards(env):
    """P07-05 页面发起运行：同一 create_skill_run 服务、试运行锁草稿快照
    不改已保存修订、详情含步骤明细、ask_user 流程拒绝、归属隔离。"""
    headers, skill, session = env["headers"], env["skill"], env["session"]

    crud.save_draft(session, actor_user_id=env["user"].id, skill_id=skill.id,
                    files=_draft_files())
    session.commit()
    locked_revision = skill.current_revision_id

    res = env["client"].post(f"/api/user/skills/{skill.id}/runs",
                             headers=headers,
                             json={"inputs": {"order_id": 7}, "mode": "trial"})
    assert res.status_code == 202
    body = res.json()
    assert body["status"] == "queued" and body["mode"] == "trial"
    assert body["source"] == "draft" and body["revision_no"] is None
    run_id = body["run_id"]

    # 试运行固定草稿快照：修订指针/修订数/草稿均未变
    assert skill.current_revision_id == locked_revision
    assert skill.draft_files is not None
    rev_count = session.execute(
        select(func.count()).select_from(skill_models.SkillRevision)
        .where(skill_models.SkillRevision.skill_id == skill.id)).scalar_one()
    assert rev_count == 1

    # 模拟 Worker 完成：终态 + 执行路径 + 步骤行
    run = session.get(Run, run_id)
    run.status = "succeeded"
    run.finished_at = dt.datetime.now()
    run.executed_path = ["lookup", "check", "missing"]
    run.output = {"mode": "not_found"}
    session.add_all([
        RunStep(id=uuid.uuid4().hex, run_id=run_id, node_id="lookup",
                node_type="tool", status="succeeded", order_index=0,
                output_summary="rows=0"),
        RunStep(id=uuid.uuid4().hex, run_id=run_id, node_id="check",
                node_type="condition", status="succeeded", order_index=1),
        RunStep(id=uuid.uuid4().hex, run_id=run_id, node_id="missing",
                node_type="output", status="succeeded", order_index=2),
    ])
    session.commit()

    detail = env["client"].get(
        f"/api/user/skills/{skill.id}/runs/{run_id}", headers=headers)
    assert detail.status_code == 200
    payload = detail.json()
    assert payload["run_id"] == run_id
    assert payload["mode"] == "trial" and payload["source"] == "draft"
    assert payload["inputs"] == {"order_id": 7}
    assert payload["executed_path"] == ["lookup", "check", "missing"]
    assert payload["output"] == {"mode": "not_found"}
    assert payload["snapshot"]["skill_name"] == "订单存在性查询"
    assert [s["node_id"] for s in payload["steps"]] == ["lookup", "check", "missing"]
    assert payload["steps"][0]["node_type"] == "tool"
    assert payload["steps"][0]["output_summary"] == "rows=0"

    # formal 模式同服务可用（锁当前修订）
    res = env["client"].post(f"/api/user/skills/{skill.id}/runs",
                             headers=headers,
                             json={"inputs": {"order_id": 3}, "mode": "formal"})
    assert res.status_code == 202
    assert res.json()["source"] == "current_revision"

    # ask_user 流程：页面路径拒绝（等待回答无通道），不产生运行
    skill2, _ = storage.create_skill(
        session, owner_user_id=env["user"].id, name="交互查询技能",
        files={"SKILL.md": "# 交互查询\n",
               "workflow.json": json.dumps(_ask_wf(), ensure_ascii=False)})
    session.commit()
    res = env["client"].post(f"/api/user/skills/{skill2.id}/runs",
                             headers=headers, json={"inputs": {"order_id": 1}})
    assert res.status_code == 422
    assert "用户交互" in res.json()["error"]["message"]
    assert inspection.list_skill_runs(
        session, actor_user_id=env["user"].id, skill_id=skill2.id) == []

    # 归属与存在性
    assert env["client"].post(
        f"/api/user/skills/{skill.id}/runs", headers=env["other_headers"],
        json={"inputs": {}}).status_code == 403
    assert env["client"].get(
        f"/api/user/skills/{skill.id}/runs/{run_id}",
        headers=env["other_headers"]).status_code == 403
    assert env["client"].get(
        f"/api/user/skills/{skill.id}/runs/no-such-run",
        headers=headers).status_code == 404


def test_save_revision_endpoint_and_guards(env):
    """P07-06 页面保存：同一 save_revision_from_draft 服务——草稿过统一校验
    保存为新个人修订并清草稿；未过校验 400 且草稿保留；无草稿 404。"""
    headers, skill, session = env["headers"], env["skill"], env["session"]

    # 无草稿：404
    res = env["client"].post(f"/api/user/skills/{skill.id}/revisions",
                             headers=headers, json={})
    assert res.status_code == 404
    assert "草稿" in res.json()["error"]["message"]

    # 校验未通过的草稿（entry 指向不存在节点）：保存被拒，草稿保留、不增修订
    bad_wf = _wf()
    bad_wf["entry"] = "nonexistent"
    crud.save_draft(session, actor_user_id=env["user"].id, skill_id=skill.id,
                    files={"SKILL.md": "# 坏草稿\n",
                           "workflow.json": json.dumps(bad_wf, ensure_ascii=False)})
    session.commit()
    res = env["client"].post(f"/api/user/skills/{skill.id}/revisions",
                             headers=headers, json={"display_version": "坏版本"})
    assert res.status_code == 400
    assert res.json()["error"]["code"] == "app_error"
    assert "未通过程序校验" in res.json()["error"]["message"]
    session.refresh(skill)
    assert skill.draft_files is not None
    assert session.execute(
        select(func.count()).select_from(skill_models.SkillRevision)
        .where(skill_models.SkillRevision.skill_id == skill.id)).scalar_one() == 1

    # display_version 类型不对：422（进入服务前拒绝）
    assert env["client"].post(
        f"/api/user/skills/{skill.id}/revisions", headers=headers,
        json={"display_version": 5}).status_code == 422

    # 合法草稿：保存成功 → 修订 2、指针移动、草稿清空、版本号去空白
    crud.save_draft(session, actor_user_id=env["user"].id, skill_id=skill.id,
                    files=_draft_files())
    session.commit()
    res = env["client"].post(f"/api/user/skills/{skill.id}/revisions",
                             headers=headers,
                             json={"display_version": "  v2-草稿  "})
    assert res.status_code == 200
    body = res.json()
    assert body["revision_no"] == 2
    assert body["display_version"] == "v2-草稿"
    session.refresh(skill)
    assert skill.draft_files is None
    assert skill.current_revision_id == body["revision_id"]

    # 摘要/修订历史如实反映"已保存"状态（草稿与已保存是两种状态）
    s = env["client"].get(f"/api/user/skills/{skill.id}", headers=headers).json()
    assert s["has_draft"] is False and s["revision_no"] == 2
    nos = [r["revision_no"] for r in env["client"].get(
        f"/api/user/skills/{skill.id}/revisions", headers=headers).json()["revisions"]]
    assert nos == [2, 1]

    # 归属与存在性
    assert env["client"].post(
        f"/api/user/skills/{skill.id}/revisions",
        headers=env["other_headers"], json={}).status_code == 403
    assert env["client"].post(
        "/api/user/skills/no-such-skill/revisions",
        headers=headers, json={}).status_code == 404


def test_my_skills_manage_endpoints(env):
    """P07-07 我的技能写路径：改名/启停/删除/复制——与工具同一 crud 服务，
    归属与存在性同语义。"""
    headers, skill, session = env["headers"], env["skill"], env["session"]

    # 改名 + 启停一次到位；同名他人技能不冲突（同所有者内唯一）
    res = env["client"].patch(f"/api/user/skills/{skill.id}", headers=headers,
                              json={"name": "改后的查询技能", "status": "disabled"})
    assert res.status_code == 200
    body = res.json()
    assert body["name"] == "改后的查询技能" and body["status"] == "disabled"
    # 同名（同所有者）冲突 409
    dup, _ = storage.create_skill(
        session, owner_user_id=env["user"].id, name="占位技能", files=_files())
    session.commit()
    res = env["client"].patch(f"/api/user/skills/{skill.id}", headers=headers,
                              json={"name": "占位技能"})
    assert res.status_code == 409
    # 参数校验与空请求
    assert env["client"].patch(
        f"/api/user/skills/{skill.id}", headers=headers,
        json={"status": "paused"}).status_code == 422
    assert env["client"].patch(
        f"/api/user/skills/{skill.id}", headers=headers,
        json={}).status_code == 422
    # 启停幂等；改名后启停指针不漂移
    res = env["client"].patch(f"/api/user/skills/{skill.id}", headers=headers,
                              json={"status": "disabled"})
    assert res.status_code == 200 and res.json()["status"] == "disabled"

    # 复制修改：当前修订文件集 → 新技能（草稿起步），名称缺省「原名 副本」
    res = env["client"].post(f"/api/user/skills/{skill.id}/copy",
                             headers=headers, json={})
    assert res.status_code == 200
    copied = res.json()
    assert copied["name"] == "改后的查询技能 副本" and copied["revision_no"] == 1
    copy_id = copied["skill_id"]
    s = env["client"].get(f"/api/user/skills/{copy_id}", headers=headers).json()
    assert s["has_draft"] is True and s["revision_no"] == 1
    assert [f["path"] for f in s["files"]] == ["SKILL.md", "workflow.json"]
    # 显式名复制 + 同名冲突 409
    res = env["client"].post(f"/api/user/skills/{skill.id}/copy",
                             headers=headers, json={"name": "我的定制版"})
    assert res.status_code == 200 and res.json()["name"] == "我的定制版"
    assert env["client"].post(
        f"/api/user/skills/{skill.id}/copy", headers=headers,
        json={"name": "我的定制版"}).status_code == 409

    # 删除：级联修订/文件；他人技能不受影响
    res = env["client"].delete(f"/api/user/skills/{copy_id}", headers=headers)
    assert res.status_code == 200 and res.json()["deleted"] is True
    assert session.get(skill_models.Skill, copy_id) is None
    assert env["client"].get(
        f"/api/user/skills/{copy_id}", headers=headers).status_code == 404
    assert session.get(skill_models.Skill, dup.id) is not None

    # 归属与存在性（写路径）
    assert env["client"].patch(
        f"/api/user/skills/{skill.id}", headers=env["other_headers"],
        json={"status": "enabled"}).status_code == 403
    assert env["client"].delete(
        f"/api/user/skills/{skill.id}",
        headers=env["other_headers"]).status_code == 403
    assert env["client"].post(
        f"/api/user/skills/{skill.id}/copy",
        headers=env["other_headers"], json={}).status_code == 403
    assert env["client"].patch(
        "/api/user/skills/no-such-skill", headers=headers,
        json={"status": "enabled"}).status_code == 404
    assert env["client"].delete(
        "/api/user/skills/no-such-skill", headers=headers).status_code == 404
    assert env["client"].post(
        "/api/user/skills/no-such-skill/copy",
        headers=headers, json={}).status_code == 404


def test_runs_listing_detail_and_open_question(env):
    """P07-08 运行记录：跨技能聚合列表（新在前）、详情不依赖技能行存活、
    waiting_user 返回原问题；归属与存在性。"""
    headers, skill, session = env["headers"], env["skill"], env["session"]

    crud.save_draft(session, actor_user_id=env["user"].id, skill_id=skill.id,
                    files=_draft_files())
    session.commit()
    now = dt.datetime.now()
    formal = runner.create_skill_run(
        session, actor_user_id=env["user"].id, skill_id=skill.id,
        inputs={"order_id": 1}, mode="formal")
    trial = runner.create_skill_run(
        session, actor_user_id=env["user"].id, skill_id=skill.id,
        inputs={"order_id": 2}, mode="trial")
    formal.created_at = now - dt.timedelta(seconds=20)
    trial.created_at = now - dt.timedelta(seconds=10)
    # 第二个技能的等待中运行（带未决问题）
    skill2, _ = storage.create_skill(
        session, owner_user_id=env["user"].id, name="交互查询技能",
        files={"SKILL.md": "# 交互查询\n",
               "workflow.json": json.dumps(_ask_wf(), ensure_ascii=False)})
    session.commit()
    waiting = runner.create_skill_run(
        session, actor_user_id=env["user"].id, skill_id=skill2.id,
        inputs={"order_id": 3}, mode="formal")
    waiting.created_at = now
    waiting.status = "waiting_user"
    waiting.conversation_id = uuid.uuid4().hex
    question_id = f"q-{uuid.uuid4().hex[:16]}"
    session.add(UserQuestion(
        id=question_id, run_id=waiting.id, owner_user_id=env["user"].id,
        kind="choice", question_text="订单号确认",
        options={"choices": ["1001", "1002"]}, status="open"))
    session.commit()

    # 跨技能聚合列表（新在前，秒级时间戳显式错开）
    res = env["client"].get("/api/user/runs", headers=headers)
    assert res.status_code == 200
    rows = res.json()["runs"]
    assert [r["run_id"] for r in rows] == [waiting.id, trial.id, formal.id]
    by_id = {r["run_id"]: r for r in rows}
    assert by_id[trial.id]["skill_name"] == "订单存在性查询"
    assert by_id[trial.id]["source"] == "draft"
    assert by_id[formal.id]["source"] == "current_revision"
    assert by_id[waiting.id]["status"] == "waiting_user"
    assert by_id[waiting.id]["conversation_id"] == waiting.conversation_id

    # 详情：等待中的运行返回原问题（供对话答案通道使用）
    res = env["client"].get(f"/api/user/runs/{waiting.id}", headers=headers)
    assert res.status_code == 200
    payload = res.json()
    assert payload["open_question"]["question_id"] == question_id
    assert payload["open_question"]["question"] == "订单号确认"
    assert payload["open_question"]["options"] == {"choices": ["1001", "1002"]}
    assert payload["conversation_id"] == waiting.conversation_id
    assert payload["inputs"] == {"order_id": 3}

    # 非等待运行不带问题；详情不依赖技能行存活（快照自足）
    res = env["client"].get(f"/api/user/runs/{trial.id}", headers=headers)
    assert res.status_code == 200
    assert res.json()["open_question"] is None
    crud.delete_skill(session, actor_user_id=env["user"].id, skill_id=skill.id)
    session.commit()
    res = env["client"].get(f"/api/user/runs/{formal.id}", headers=headers)
    assert res.status_code == 200
    assert res.json()["snapshot"]["skill_name"] == "订单存在性查询"
    res = env["client"].get("/api/user/runs", headers=headers)
    assert len(res.json()["runs"]) == 3  # 技能删除不影响历史运行可见

    # 归属与存在性
    assert env["client"].get(
        f"/api/user/runs/{waiting.id}",
        headers=env["other_headers"]).status_code == 404
    other_rows = env["client"].get("/api/user/runs", headers=env["other_headers"])
    assert other_rows.status_code == 200 and other_rows.json()["runs"] == []
    assert env["client"].get(
        "/api/user/runs/no-such-run", headers=headers).status_code == 404


# ---------------------------------------------------------------- F5/问题 8


def test_save_revision_error_carries_issue_array(env):
    """页面保存失败返回与独立校验相同的问题数组（错误码、节点、配置路径、
    原因、修正提示）；现有错误码与草稿不变语义保留。"""
    from app.modules.agent.skill_tools import validate_files_structured

    client, headers = env["client"], env["headers"]
    skill, user, session = env["skill"], env["user"], env["session"]
    bad = {"SKILL.md": "# 坏图草稿\n入口不存在。",
           "workflow.json": json.dumps({**_wf(), "entry": "no_such_node"},
                                       ensure_ascii=False)}
    crud.save_draft(session, actor_user_id=user.id, skill_id=skill.id, files=bad)
    session.commit()

    independent = validate_files_structured(bad)
    assert independent and any(i["code"] == "entry_missing" for i in independent)

    resp = client.post(f"/api/user/skills/{skill.id}/revisions",
                       json={}, headers=headers)
    assert resp.status_code == 400
    error = resp.json()["error"]
    assert error["code"] == "app_error"  # 现有错误码保持
    assert error["issues"] == independent  # RED：当前信封缺 issues 数组
    entry_issue = next(i for i in error["issues"] if i["code"] == "entry_missing")
    assert entry_issue["config_path"] == "entry"
    assert entry_issue["reason"] and entry_issue["fix_hint"]

    # 失败后草稿保持完整（草稿不变语义）
    assert crud.get_draft(session, actor_user_id=user.id, skill_id=skill.id) == bad
