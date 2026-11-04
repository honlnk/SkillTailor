"""P07-03 回归：用户端技能读取 API（真实 MySQL + 真实 HTTP）。

覆盖：本人清单/摘要/修订历史/流程/文件读取；has_draft 标记；他人对象一律
403 permission_denied（归属过滤在服务层 ensure_owned，与工具路径同一语义）；
不存在的技能与白名单外路径 404；未登录 401。
"""

from __future__ import annotations

import json
import uuid

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import delete

from app.infrastructure.db import get_session_factory
from app.main import create_app
from app.modules.identity import models as identity_models
from app.modules.identity import service as identity_service, sessions
from app.modules.skills import crud, storage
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
    for table in (skill_models.SkillFile, skill_models.SkillRevision,
                  skill_models.Skill):
        session.execute(delete(table))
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
