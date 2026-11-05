"""P08-08 下载/兼容检查/安装/启停测试（真实 MySQL + 真实 HTTP）。

- 下载：published 版本允许文件全集 + 内容哈希；他人 pending 403；
- 兼容检查：以当前工具契约重校验（合法流程 compatible=true；构造
  引用未声明依赖的流程在个人侧就无法保存——改用直接仓库原语构造
  的坏版本验证检查器本身会给出 incompatible 与问题清单）；
- 安装：只装 published；副本=个人技能（修订 1 + 草稿），来源指针
  skills.source_repository_version_id、副本修订哈希=共享版本哈希、
  安装事实行固定哈希；同名自动加后缀再冲突 409；重复装同版本 409；
  已装其它版本指引走升级 409；
- 启停：安装副本经既有 PATCH /skills 启停（副本即个人技能）；
- 安装不增加业务权限：安装前后用户客户范围不变（数据访问仍按运行
  时授权复查——P06 已固化，此处锁"安装动作不碰授权"）。
"""

from __future__ import annotations

import json
import uuid

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import delete, func, select

from app.infrastructure.db import get_session_factory
from app.main import create_app
from app.modules.identity import models as identity_models
from app.modules.identity import service as identity_service, sessions
from app.modules.repository import models, service, storage
from app.modules.skills import storage as skill_storage
from app.modules.skills import models as skill_models

PASSWORD = "t-P808-pw-abcdef-123456"


def _wf() -> dict:
    return {
        "schema_version": "1.0",
        "id": "install-look",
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
        "SKILL.md": f"# 安装技能\n按订单号查询订单（{marker}）。",
        "workflow.json": json.dumps(_wf(), ensure_ascii=False),
    }


@pytest.fixture()
def env():
    session = get_session_factory()()
    prefix = f"t-p808-{uuid.uuid4().hex[:8]}"
    author, _ = identity_service.create_user(
        session, actor_role="admin", username=f"{prefix}-author",
        password=PASSWORD, display_name="P08-08 作者")
    installer, _ = identity_service.create_user(
        session, actor_role="admin", username=f"{prefix}-installer",
        password=PASSWORD, display_name="P08-08 安装者")

    # 作者：v1 发布、v2 待验证
    personal, rev1 = skill_storage.create_skill(
        session, owner_user_id=author.id, name="安装源技能",
        files=_files("v1"))
    v1 = service.upload_from_revision(
        session, actor_user_id=author.id, skill_id=personal.id,
        revision_id=rev1.id, display_version="1.0.0", confirm_share=True,
        name="安装目标技能")
    storage.set_version_status(session, version_id=v1.id,
                               to_status="published")
    rev2 = skill_storage.save_revision(
        session, actor_user_id=author.id, skill_id=personal.id,
        files=_files("v2"), display_version="个人 2")
    v2 = service.upload_from_revision(
        session, actor_user_id=author.id, skill_id=personal.id,
        revision_id=rev2.id, display_version="2.0.0", confirm_share=True,
        repository_skill_id=v1.repository_skill_id)
    session.commit()

    author_token = sessions.login(
        session, username=f"{prefix}-author", password=PASSWORD,
        purpose=identity_models.SESSION_PURPOSE_USER).token
    installer_token = sessions.login(
        session, username=f"{prefix}-installer", password=PASSWORD,
        purpose=identity_models.SESSION_PURPOSE_USER).token
    client = TestClient(create_app(process="api"))

    yield {
        "session": session, "author": author, "installer": installer,
        "skill": v1.repository_skill_id, "v1": v1, "v2": v2,
        "client": client,
        "author_headers": {"Authorization": f"Bearer {author_token}"},
        "installer_headers": {"Authorization": f"Bearer {installer_token}"},
    }

    session.rollback()
    session.execute(models.RepositorySkill.__table__.update().values(
        recommended_version_id=None))
    session.execute(delete(models.Installation))
    session.execute(delete(skill_models.Skill).where(
        skill_models.Skill.owner_user_id.in_([author.id, installer.id])))
    for table in (models.RepositoryFile, models.RepositoryVersion,
                  models.RepositorySkill):
        session.execute(delete(table))
    for row in (author, installer):
        session.execute(delete(identity_models.AuthSession).where(
            identity_models.AuthSession.user_id == row.id))
        session.execute(delete(identity_models.UserCustomerScope).where(
            identity_models.UserCustomerScope.user_id == row.id))
        session.execute(delete(identity_models.User).where(
            identity_models.User.id == row.id))
    session.commit()
    session.close()


def test_download_published_only(env):
    client = env["client"]

    resp = client.get(
        f"/api/user/repository/versions/{env['v1'].id}/download",
        headers=env["installer_headers"])
    assert resp.status_code == 200
    body = resp.json()
    assert set(body["files"]) == {"SKILL.md", "workflow.json"}
    assert "（v1）" in body["files"]["SKILL.md"]
    assert body["content_hash"] == env["v1"].content_hash

    # 他人 pending v2：403；作者自下载 200
    resp = client.get(
        f"/api/user/repository/versions/{env['v2'].id}/download",
        headers=env["installer_headers"])
    assert resp.status_code == 403
    resp = client.get(
        f"/api/user/repository/versions/{env['v2'].id}/download",
        headers=env["author_headers"])
    assert resp.status_code == 200


def test_compatibility_report(env):
    client = env["client"]
    resp = client.get(
        f"/api/user/repository/versions/{env['v1'].id}/compatibility",
        headers=env["installer_headers"])
    assert resp.status_code == 200
    body = resp.json()
    assert body["compatible"] is True and body["issues"] == []
    assert body["dependencies"] == [
        {"tool": "query_database", "contract_version": "1"}]

    # 检查器本身：模拟"上传时合法、契约演进后不再兼容"的历史版本——
    # 绕过 create_version 的入库校验直接插行（仓库内容不可变，历史行
    # 不因契约演进出库），兼容检查应给出 incompatible + 问题清单
    session = env["session"]
    skill = storage.get_skill(session, env["skill"])
    bad_wf = _wf()
    bad_wf["dependencies"] = []
    bad_json = json.dumps(bad_wf, ensure_ascii=False)
    bad = models.RepositoryVersion(
        id=uuid.uuid4().hex, repository_skill_id=skill.id, version_no=999,
        status="published", protocol_version="1.0", workflow_id="install-look",
        display_version="stale", content_hash="0" * 64, file_count=2,
        total_bytes=len(bad_json) + 4, uploaded_by=env["author"].id)
    session.add(bad)
    session.flush()
    session.add_all([
        models.RepositoryFile(version_id=bad.id, path="SKILL.md",
                              content="# 历史版本\nx", bytes=12),
        models.RepositoryFile(version_id=bad.id, path="workflow.json",
                              content=bad_json,
                              bytes=len(bad_json.encode("utf-8"))),
    ])
    session.commit()
    report = service.compatibility_report(
        session, actor_user_id=env["author"].id, version_id=bad.id)
    assert report["compatible"] is False
    assert report["issues"] and report["issues"][0]["code"]


def test_install_flow_and_traceability(env):
    client, session = env["client"], env["session"]

    # pending v2 不可安装（发布前 B 不可安装——验收口径 A 的前置）
    resp = client.post(
        f"/api/user/repository/versions/{env['v2'].id}/install",
        headers=env["installer_headers"])
    assert resp.status_code == 409

    # published v1 安装：副本 + 来源指针 + 哈希一致 + 事实行
    resp = client.post(
        f"/api/user/repository/versions/{env['v1'].id}/install",
        headers=env["installer_headers"])
    assert resp.status_code == 200
    body = resp.json()
    assert body["name"] == "安装目标技能" and body["version_no"] == 1

    copy = session.get(skill_models.Skill, body["skill_id"])
    assert copy.source_repository_version_id == env["v1"].id
    revision = session.get(skill_models.SkillRevision,
                           copy.current_revision_id)
    assert revision.content_hash == env["v1"].content_hash  # 哈希可追踪
    assert copy.draft_files is not None  # 同内容草稿（复制修改同语义）
    installation = session.get(models.Installation, body["installation_id"])
    assert installation.content_hash == env["v1"].content_hash
    assert installation.status == "installed"

    # 安装不增加业务权限：客户授权范围行数不变
    scopes = session.execute(
        select(func.count()).select_from(
            identity_models.UserCustomerScope).where(
            identity_models.UserCustomerScope.user_id
            == env["installer"].id)).scalar_one()
    assert scopes == 0

    # 重复装同版本 409；装其它版本指引升级 409
    resp = client.post(
        f"/api/user/repository/versions/{env['v1'].id}/install",
        headers=env["installer_headers"])
    assert resp.status_code == 409
    resp = client.post(
        f"/api/user/repository/versions/{env['v2'].id}/install",
        headers=env["installer_headers"])
    assert resp.status_code == 409

    # 启停：安装副本经既有技能端点（副本即个人技能）
    resp = client.patch(f"/api/user/skills/{copy.id}",
                        json={"status": "disabled"},
                        headers=env["installer_headers"])
    assert resp.status_code == 200 and resp.json()["status"] == "disabled"
    resp = client.patch(f"/api/user/skills/{copy.id}",
                        json={"status": "enabled"},
                        headers=env["installer_headers"])
    assert resp.status_code == 200 and resp.json()["status"] == "enabled"


def test_install_name_dedup(env):
    client, session = env["client"], env["session"]
    # 安装者已有同名个人技能 → 自动加后缀；后缀也被占 → 409
    skill_storage.create_skill(
        session, owner_user_id=env["installer"].id, name="安装目标技能",
        files=_files("mine"))
    session.commit()
    resp = client.post(
        f"/api/user/repository/versions/{env['v1'].id}/install",
        headers=env["installer_headers"])
    assert resp.status_code == 200
    assert resp.json()["name"] == "安装目标技能 共享副本"

    session.rollback()
    # 删掉上一份副本与安装事实行（安装不再命中"已安装"拦截，副本名腾出）
    copy_id = resp.json()["skill_id"]
    session.execute(delete(models.Installation).where(
        models.Installation.user_id == env["installer"].id))
    session.execute(delete(skill_models.SkillFile).where(
        skill_models.SkillFile.revision_id.in_(
            select(skill_models.SkillRevision.id).where(
                skill_models.SkillRevision.skill_id == copy_id))))
    session.execute(delete(skill_models.SkillRevision).where(
        skill_models.SkillRevision.skill_id == copy_id))
    session.execute(delete(skill_models.Skill).where(
        skill_models.Skill.id == copy_id))
    session.commit()
    # 两个名字都被占（原名 + 后缀名）→ 409
    skill_storage.create_skill(
        session, owner_user_id=env["installer"].id,
        name="安装目标技能 共享副本", files=_files("mine2"))
    session.commit()

    resp = client.post(
        f"/api/user/repository/versions/{env['v1'].id}/install",
        headers=env["installer_headers"])
    assert resp.status_code == 409
    assert "同名" in resp.json()["error"]["message"]
