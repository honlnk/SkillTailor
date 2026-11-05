"""P08-06 管理端共享仓库 API 测试（真实 MySQL + 真实 HTTP）。

- 清单/详情/文件读取：全量视图含未发布版本与筛查标记；文件内容可读
  （校验入口），白名单外路径 404；
- 状态流转：发布（pending→published）、退回草稿（原因必填，缺失 422
  层面进状态机 409 提示）、废弃（推荐指针保护 409 → 切换后放行）、
  非法流转 409；
- 推荐指针：设置/清空；只能指向已发布版本；
- 多版本并存：同一技能两个版本同时 published，指针可来回切换；
- 守卫：用户端会话访问管理端 401、未登录 401。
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
from app.modules.repository import models, storage
from app.modules.repository import service as repo_service
from app.modules.skills import storage as skill_storage
from app.modules.skills import models as skill_models

PASSWORD = "t-P806-pw-abcdef-123456"


def _wf() -> dict:
    return {
        "schema_version": "1.0",
        "id": "admin-repo-look",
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


def _files(marker: str = "v1", phone: str = "") -> dict[str, str]:
    return {
        "SKILL.md": f"# 管理端技能\n按订单号查询订单（{marker}）。{phone}",
        "workflow.json": json.dumps(_wf(), ensure_ascii=False),
    }


@pytest.fixture()
def env():
    session = get_session_factory()()
    prefix = f"t-p806-{uuid.uuid4().hex[:8]}"
    admin, _ = identity_service.create_user(
        session, actor_role="admin", username=f"{prefix}-admin",
        password=PASSWORD, display_name="P08-06 管理员",
        role="admin")
    uploader, _ = identity_service.create_user(
        session, actor_role="admin", username=f"{prefix}-up",
        password=PASSWORD, display_name="P08-06 上传者")
    user, _ = identity_service.create_user(
        session, actor_role="admin", username=f"{prefix}-user",
        password=PASSWORD, display_name="P08-06 普通用户")

    # 上传者经真实上传通道建 v1（含疑似业务数据标记）+ 续传 v2
    personal, rev1 = skill_storage.create_skill(
        session, owner_user_id=uploader.id, name="管理端源技能",
        files=_files("v1", "联系人 13812340000"))
    v1 = repo_service.upload_from_revision(
        session, actor_user_id=uploader.id, skill_id=personal.id,
        revision_id=rev1.id, display_version="1.0.0", confirm_share=True,
        name="管理端共享技能")
    rev2 = skill_storage.save_revision(
        session, actor_user_id=uploader.id, skill_id=personal.id,
        files=_files("v2"), display_version="个人 2")
    v2 = repo_service.upload_from_revision(
        session, actor_user_id=uploader.id, skill_id=personal.id,
        revision_id=rev2.id, display_version="2.0.0", confirm_share=True,
        repository_skill_id=v1.repository_skill_id)
    skill = session.get(models.RepositorySkill, v1.repository_skill_id)
    session.commit()

    admin_token = sessions.login(
        session, username=f"{prefix}-admin", password=PASSWORD,
        purpose=identity_models.SESSION_PURPOSE_ADMIN).token
    user_token = sessions.login(
        session, username=f"{prefix}-user", password=PASSWORD,
        purpose=identity_models.SESSION_PURPOSE_USER).token
    client = TestClient(create_app(process="api"))

    yield {
        "session": session, "admin": admin, "uploader": uploader,
        "user": user, "skill": skill, "v1": v1, "v2": v2,
        "client": client,
        "admin_headers": {"Authorization": f"Bearer {admin_token}"},
        "user_headers": {"Authorization": f"Bearer {user_token}"},
    }

    session.rollback()
    # P09-07：本夹具触发的仓库写操作审计行一并清理（无外键，仅为不留脏数据）
    from app.modules.audit import models as audit_models
    session.execute(delete(audit_models.AdminAuditLog).where(
        audit_models.AdminAuditLog.actor_user_id == admin.id))
    session.execute(models.RepositorySkill.__table__.update().values(
        recommended_version_id=None))
    session.execute(delete(models.Installation))
    session.execute(delete(skill_models.Skill).where(
        skill_models.Skill.owner_user_id.in_(
            [uploader.id, user.id])))
    for table in (models.RepositoryFile, models.RepositoryVersion,
                  models.RepositorySkill):
        session.execute(delete(table))
    for row in (admin, uploader, user):
        session.execute(delete(identity_models.AuthSession).where(
            identity_models.AuthSession.user_id == row.id))
        session.execute(delete(identity_models.UserCustomerScope).where(
            identity_models.UserCustomerScope.user_id == row.id))
        session.execute(delete(identity_models.User).where(
            identity_models.User.id == row.id))
    session.commit()
    session.close()


def test_admin_listing_detail_and_file_read(env):
    client, headers = env["client"], env["admin_headers"]

    resp = client.get("/api/admin/repository/skills", headers=headers)
    assert resp.status_code == 200
    rows = [s for s in resp.json()["skills"]
            if s["repository_skill_id"] == env["skill"].id]
    assert rows and rows[0]["created_by_name"] == "P08-06 上传者"
    versions = {v["version_no"]: v for v in rows[0]["versions"]}
    assert set(versions) == {1, 2}
    assert versions[1]["status"] == "pending"
    assert versions[1]["uploaded_by_name"] == "P08-06 上传者"
    # v1 含疑似业务数据标记（手机号）——校验输入
    flags = versions[1]["scan_flags"]
    assert flags and flags[0]["kind"] == "手机号"
    assert "13812340000" not in json.dumps(flags)  # 掩码不回显完整号码

    detail = client.get(
        f"/api/admin/repository/versions/{env['v1'].id}", headers=headers)
    assert detail.status_code == 200
    body = detail.json()
    assert body["repository_skill_name"] == "管理端共享技能"
    assert {f["path"] for f in body["files"]} == {"SKILL.md", "workflow.json"}

    # 文件内容可读（校验复核）；白名单外路径 404、不存在 404
    content = client.get(
        f"/api/admin/repository/versions/{env['v1'].id}/files/SKILL.md",
        headers=headers)
    assert content.status_code == 200
    assert "（v1）" in content.json()["content"]
    assert client.get(
        f"/api/admin/repository/versions/{env['v1'].id}/files/secrets.env",
        headers=headers).status_code == 404
    assert client.get(
        f"/api/admin/repository/versions/{env['v1'].id}/files/references/x.md",
        headers=headers).status_code == 404


def test_status_flow_publish_reject_deprecate(env):
    client, headers = env["client"], env["admin_headers"]
    v1, v2 = env["v1"], env["v2"]
    base = "/api/admin/repository/versions"

    # 退回草稿缺原因：状态机 409
    resp = client.post(f"{base}/{v1.id}/status", headers=headers,
                       json={"to_status": "draft"})
    assert resp.status_code == 409
    # 退回并记原因 → 重新提交 → 发布
    resp = client.post(f"{base}/{v1.id}/status", headers=headers,
                       json={"to_status": "draft", "note": "含手机号，请替换"})
    assert resp.status_code == 200
    resp = client.post(f"{base}/{v1.id}/status", headers=headers,
                       json={"to_status": "pending", "note": "已替换"})
    assert resp.status_code == 200
    resp = client.post(f"{base}/{v1.id}/status", headers=headers,
                       json={"to_status": "published"})
    assert resp.status_code == 200
    assert resp.json()["status"] == "published"
    assert "[draft] 含手机号，请替换" in resp.json()["status_note"]

    # 处理记录结构化（P09-05）：逐条流转时间/目标状态/原因，与 status_note 同源
    listing = client.get("/api/admin/repository/skills", headers=headers)
    row = [s for s in listing.json()["skills"]
           if s["repository_skill_id"] == env["skill"].id][0]
    history = {v["version_no"]: v["status_history"]
               for v in row["versions"]}[1]
    assert [(h["to_status"], h["note"]) for h in history] == [
        ("draft", "含手机号，请替换"), ("pending", "已替换"), ("published", "")]
    assert all(h["at"] for h in history)  # 每条带流转时间

    # 非法流转：published→pending 409；未知状态 422
    resp = client.post(f"{base}/{v1.id}/status", headers=headers,
                       json={"to_status": "pending"})
    assert resp.status_code == 409
    resp = client.post(f"{base}/{v1.id}/status", headers=headers,
                       json={"to_status": "archived"})
    assert resp.status_code == 422


def test_recommend_pointer_and_multi_publish(env):
    client, headers = env["client"], env["admin_headers"]
    skill, v1, v2 = env["skill"], env["v1"], env["v2"]
    base = "/api/admin/repository"

    # 只能推荐已发布：v1 pending → 409
    resp = client.post(f"{base}/skills/{skill.id}/recommended",
                       headers=headers, json={"version_id": v1.id})
    assert resp.status_code == 409

    # 多版本并存：v1、v2 同时发布，指针切换
    for v in (v1, v2):
        resp = client.post(f"{base}/versions/{v.id}/status", headers=headers,
                           json={"to_status": "published"})
        assert resp.status_code == 200
    resp = client.post(f"{base}/skills/{skill.id}/recommended",
                       headers=headers, json={"version_id": v1.id})
    assert resp.status_code == 200
    assert resp.json()["recommended_version_id"] == v1.id

    # 废弃被推荐版本：409 → 切换指针到 v2 后放行
    resp = client.post(f"{base}/versions/{v1.id}/status", headers=headers,
                       json={"to_status": "deprecated", "note": "v2 接替"})
    assert resp.status_code == 409
    resp = client.post(f"{base}/skills/{skill.id}/recommended",
                       headers=headers, json={"version_id": v2.id})
    assert resp.status_code == 200
    resp = client.post(f"{base}/versions/{v1.id}/status", headers=headers,
                       json={"to_status": "deprecated", "note": "v2 接替"})
    assert resp.status_code == 200

    # 清空指针
    resp = client.delete(f"{base}/skills/{skill.id}/recommended",
                         headers=headers)
    assert resp.status_code == 200
    assert resp.json()["recommended_version_id"] is None


def test_admin_guard(env):
    client = env["client"]
    # 未登录 401；用户端会话访问管理端 401（用途校验）
    assert client.get("/api/admin/repository/skills").status_code == 401
    assert client.get(
        "/api/admin/repository/skills",
        headers=env["user_headers"]).status_code == 401
