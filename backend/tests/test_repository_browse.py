"""P08-07 仓库浏览测试（真实 MySQL + 真实 HTTP）。

- 搜索：名称/简介模糊匹配；无任何可见版本的技能对陌生人整体不可见；
- 版本可见性：他人只看到 published；上传者额外看到自己的 pending/
  draft/deprecated；他人未发布版本详情 403（与平台"他人对象 403"同
  语义），不存在 404；
- 版本详情内容：输入 Schema、依赖清单、示例（examples.json 解析）、
  节点概览与文件清单——安装前兼容检查的数据源；
- 未登录 401。
"""

from __future__ import annotations

import json
import uuid

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import delete, select

from app.infrastructure.db import get_session_factory
from app.main import create_app
from app.modules.identity import models as identity_models
from app.modules.identity import service as identity_service, sessions
from app.modules.repository import models, service, storage
from app.modules.skills import storage as skill_storage
from app.modules.skills import models as skill_models

PASSWORD = "t-P807-pw-abcdef-123456"


def _files(marker: str, with_examples: bool = False) -> dict[str, str]:
    files = {
        "SKILL.md": f"# 浏览技能\n按订单号查询订单（{marker}）。",
        "workflow.json": json.dumps({
            "schema_version": "1.0",
            "id": "browse-look",
            "inputs_schema": {
                "type": "object",
                "properties": {
                    "order_id": {"type": "integer", "minimum": 1,
                                 "description": "订单号"}},
                "required": ["order_id"],
            },
            "dependencies": [
                {"tool": "query_database", "contract_version": "1"}],
            "entry": "lookup",
            "nodes": [
                {"id": "lookup", "type": "tool", "tool": "query_database",
                 "arguments": {"datasource": "demo-business",
                               "resource": "orders",
                               "filters": [{"field": "id", "op": "eq",
                                            "value": {"ref":
                                            "inputs#/order_id"}}],
                               "limit": 1},
                 "next": "done"},
                {"id": "done", "type": "output",
                 "value": {"order": {"ref": "steps.lookup#/data/0"}}},
            ],
        }, ensure_ascii=False),
    }
    if with_examples:
        files["examples.json"] = json.dumps(
            [{"order_id": 10248, "expect": "存在"}], ensure_ascii=False)
    return files


@pytest.fixture()
def env():
    session = get_session_factory()()
    prefix = f"t-p807-{uuid.uuid4().hex[:8]}"
    author, _ = identity_service.create_user(
        session, actor_role="admin", username=f"{prefix}-author",
        password=PASSWORD, display_name="P08-07 作者")
    stranger, _ = identity_service.create_user(
        session, actor_role="admin", username=f"{prefix}-stranger",
        password=PASSWORD, display_name="P08-07 陌生人")

    # A：已发布 + 待验证续传（作者可见 pending，陌生人只可见 published）
    personal_a, rev_a1 = skill_storage.create_skill(
        session, owner_user_id=author.id, name="浏览源 A",
        files=_files("a1", with_examples=True))
    v_a1 = service.upload_from_revision(
        session, actor_user_id=author.id, skill_id=personal_a.id,
        revision_id=rev_a1.id, display_version="1.0.0", confirm_share=True,
        name="北风订单查询")
    rev_a2 = skill_storage.save_revision(
        session, actor_user_id=author.id, skill_id=personal_a.id,
        files=_files("a2"), display_version="个人 2")
    v_a2 = service.upload_from_revision(
        session, actor_user_id=author.id, skill_id=personal_a.id,
        revision_id=rev_a2.id, display_version="2.0.0", confirm_share=True,
        repository_skill_id=v_a1.repository_skill_id)
    storage.set_version_status(session, version_id=v_a1.id,
                               to_status="published")
    storage.set_recommended_version(
        session, skill_id=v_a1.repository_skill_id, version_id=v_a1.id)

    # B：全部未发布（陌生人不可见整技能）
    personal_b, rev_b1 = skill_storage.create_skill(
        session, owner_user_id=author.id, name="浏览源 B",
        files=_files("b1"))
    v_b1 = service.upload_from_revision(
        session, actor_user_id=author.id, skill_id=personal_b.id,
        revision_id=rev_b1.id, display_version="1.0.0", confirm_share=True,
        name="南海运费估算")
    session.commit()

    author_token = sessions.login(
        session, username=f"{prefix}-author", password=PASSWORD,
        purpose=identity_models.SESSION_PURPOSE_USER).token
    stranger_token = sessions.login(
        session, username=f"{prefix}-stranger", password=PASSWORD,
        purpose=identity_models.SESSION_PURPOSE_USER).token
    client = TestClient(create_app(process="api"))

    yield {
        "session": session, "author": author, "stranger": stranger,
        "skill_a": v_a1.repository_skill_id, "v_a1": v_a1, "v_a2": v_a2,
        "skill_b": v_b1.repository_skill_id, "v_b1": v_b1,
        "client": client,
        "author_headers": {"Authorization": f"Bearer {author_token}"},
        "stranger_headers": {"Authorization": f"Bearer {stranger_token}"},
    }

    session.rollback()
    session.execute(models.RepositorySkill.__table__.update().values(
        recommended_version_id=None))
    session.execute(delete(models.Installation))
    session.execute(delete(skill_models.Skill).where(
        skill_models.Skill.owner_user_id.in_([author.id, stranger.id])))
    for table in (models.RepositoryFile, models.RepositoryVersion,
                  models.RepositorySkill):
        session.execute(delete(table))
    for row in (author, stranger):
        session.execute(delete(identity_models.AuthSession).where(
            identity_models.AuthSession.user_id == row.id))
        session.execute(delete(identity_models.UserCustomerScope).where(
            identity_models.UserCustomerScope.user_id == row.id))
        session.execute(delete(identity_models.User).where(
            identity_models.User.id == row.id))
    session.commit()
    session.close()


def test_search_and_visibility(env):
    client = env["client"]

    # 陌生人：只看到有已发布版本的技能 A，且版本列表只有 published v1
    resp = client.get("/api/user/repository/skills",
                      headers=env["stranger_headers"])
    assert resp.status_code == 200
    rows = resp.json()["skills"]
    ids = {r["repository_skill_id"] for r in rows}
    assert env["skill_a"] in ids and env["skill_b"] not in ids
    row_a = next(r for r in rows if r["repository_skill_id"] == env["skill_a"])
    assert row_a["author_name"] == "P08-07 作者"
    assert row_a["published_count"] == 1
    assert [v["version_no"] for v in row_a["versions"]] == [1]

    # 作者：A 的 pending v2 可见；B 整技能可见
    resp = client.get("/api/user/repository/skills",
                      headers=env["author_headers"])
    rows = resp.json()["skills"]
    row_a = next(r for r in rows if r["repository_skill_id"] == env["skill_a"])
    assert [v["version_no"] for v in row_a["versions"]] == [2, 1]
    assert any(r["repository_skill_id"] == env["skill_b"] for r in rows)

    # 搜索：按名称命中 A；无关词零结果
    resp = client.get("/api/user/repository/skills",
                      params={"q": "北风"}, headers=env["stranger_headers"])
    assert [r["name"] for r in resp.json()["skills"]] == ["北风订单查询"]
    resp = client.get("/api/user/repository/skills",
                      params={"q": "不存在的词"}, headers=env["stranger_headers"])
    assert resp.json()["skills"] == []


def test_skill_detail_visibility(env):
    client = env["client"]

    resp = client.get(f"/api/user/repository/skills/{env['skill_a']}",
                      headers=env["stranger_headers"])
    assert resp.status_code == 200
    body = resp.json()
    assert body["author_name"] == "P08-07 作者"
    assert body["recommended_version_id"] == env["v_a1"].id
    assert [v["version_no"] for v in body["versions"]] == [1]

    # B（无已发布版本）对陌生人 403；作者可读
    resp = client.get(f"/api/user/repository/skills/{env['skill_b']}",
                      headers=env["stranger_headers"])
    assert resp.status_code == 403
    resp = client.get(f"/api/user/repository/skills/{env['skill_b']}",
                      headers=env["author_headers"])
    assert resp.status_code == 200
    assert [v["status"] for v in resp.json()["versions"]] == ["pending"]

    # 不存在 404；未登录 401
    assert client.get("/api/user/repository/skills/none",
                      headers=env["stranger_headers"]).status_code == 404
    assert client.get("/api/user/repository/skills",
                      ).status_code == 401


def test_version_detail_inputs_examples_dependencies(env):
    client = env["client"]

    # 已发布 v1：输入/依赖/示例/节点/文件齐全（安装兼容检查数据源）
    resp = client.get(f"/api/user/repository/versions/{env['v_a1'].id}",
                      headers=env["stranger_headers"])
    assert resp.status_code == 200
    body = resp.json()
    assert body["repository_skill_name"] == "北风订单查询"
    assert body["is_recommended"] is True
    assert body["inputs_schema"]["required"] == ["order_id"]
    assert body["dependencies"] == [
        {"tool": "query_database", "contract_version": "1"}]
    assert body["examples"] == [{"order_id": 10248, "expect": "存在"}]
    assert {(n["id"], n["type"]) for n in body["nodes"]} == {
        ("lookup", "tool"), ("done", "output")}
    assert {f["path"] for f in body["files"]} == {
        "SKILL.md", "workflow.json", "examples.json"}

    # 他人 pending v2：403；作者自读 200；不存在 404
    resp = client.get(f"/api/user/repository/versions/{env['v_a2'].id}",
                      headers=env["stranger_headers"])
    assert resp.status_code == 403
    resp = client.get(f"/api/user/repository/versions/{env['v_a2'].id}",
                      headers=env["author_headers"])
    assert resp.status_code == 200
    assert resp.json()["examples"] is None  # v2 无 examples.json
    assert client.get("/api/user/repository/versions/none",
                      headers=env["stranger_headers"]).status_code == 404
