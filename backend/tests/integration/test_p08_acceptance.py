"""P08 阶段验收：共享仓库全生命周期跨项 E2E（真实 MySQL + 真实 HTTP）。

单链路串起 REPO-01..07 与 A05/A10/A12/A20 的 P08 部分——各单项已有
专项测试，这里验证的是**跨项衔接**：上传待验证 → 他人不可见不可装 →
管理员发布 → 浏览/兼容/安装 → 运行快照固定 → 同技能多版本并存发布 →
等待期升级（旧运行原快照、新运行新修订）→ 废弃（阻止新安装、历史保留、
推荐指针始终已发布）→ 安装不增业务权限 → 坏依赖进不了仓库。

- A05/REPO-03：上传即 pending，发布前他人浏览不可见、安装 409；
- A05/REPO-05：兼容检查以当前契约重校验后才安装；
- A12/REPO-06：升级共享版本后，旧任务继续使用创建时的快照；
- A20/REPO-07：多版本同时发布、推荐指针只指向已发布版本、废弃阻止
  新安装但保留已有副本与安装历史；
- 绕过阻断：未发布不可装（409）；安装不碰 UserCustomerScope；引用
  未声明/不存在工具的流程在修订保存处被拒——坏依赖无从上传进仓库。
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
from app.modules.jobs_models import Job
from app.modules.repository import models, service, storage
from app.modules.runtime_models import Run
from app.modules.skills import models as skill_models
from app.modules.skills import storage as skill_storage
from tests.fixtures import settle_password

PASSWORD = "t-P8ACC-pw-abcdef-123456"


def _wf(marker: str) -> dict:
    return {
        "schema_version": "1.0",
        "id": "acceptance-look",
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
        "SKILL.md": f"# 验收技能\n按订单号查询订单（{marker}）。",
        "workflow.json": json.dumps(_wf(marker), ensure_ascii=False),
    }


@pytest.fixture()
def env():
    session = get_session_factory()()
    prefix = f"t-p8acc-{uuid.uuid4().hex[:8]}"
    users = {}
    for role in ("author", "installer", "stranger", "admin"):
        user, _ = identity_service.create_user(
            session, actor_role="admin", username=f"{prefix}-{role}",
            password=PASSWORD, display_name=f"P08 验收 {role}",
            role=identity_models.ROLE_ADMIN if role == "admin"
            else identity_models.ROLE_USER,
            customer_ids=[1] if role == "installer" else [])
        users[role] = user

    settle_password(session, [u.id for u in users.values()])  # 建模已改密

    personal, rev1 = skill_storage.create_skill(
        session, owner_user_id=users["author"].id, name="验收源技能",
        files=_files("v1"))
    yield {
        "session": session, "users": users,
        "personal": personal, "rev1": rev1,
        "prefix": prefix, "password": PASSWORD,
    }

    session.rollback()
    # P09-07：本夹具触发的仓库写操作审计行一并清理（无外键，仅为不留脏数据）
    from app.modules.audit import models as audit_models
    session.execute(delete(audit_models.AdminAuditLog).where(
        audit_models.AdminAuditLog.actor_user_id == users["admin"].id))
    uid = [u.id for u in users.values()]
    run_ids = list(session.execute(
        select(Run.id).where(Run.owner_user_id.in_(uid))).scalars())
    if run_ids:
        session.execute(delete(Job).where(Job.run_id.in_(run_ids)))
        session.execute(delete(Run).where(Run.id.in_(run_ids)))
    repo_ids = list(session.execute(select(models.RepositorySkill.id).where(
        models.RepositorySkill.created_by == users["author"].id)).scalars())
    if repo_ids:
        session.execute(models.RepositorySkill.__table__.update().where(
            models.RepositorySkill.id.in_(repo_ids)
        ).values(recommended_version_id=None))
        session.execute(delete(models.Installation).where(
            models.Installation.repository_skill_id.in_(repo_ids)))
    session.execute(delete(models.Installation).where(
        models.Installation.user_id.in_(uid)))
    session.execute(delete(skill_models.Skill).where(
        skill_models.Skill.owner_user_id.in_(uid)))
    if repo_ids:
        vers = list(session.execute(select(models.RepositoryVersion.id).where(
            models.RepositoryVersion.repository_skill_id.in_(repo_ids))).scalars())
        if vers:
            session.execute(delete(models.RepositoryFile).where(
                models.RepositoryFile.version_id.in_(vers)))
            session.execute(delete(models.RepositoryVersion).where(
                models.RepositoryVersion.id.in_(vers)))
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


def _headers(env: dict, role: str) -> dict:
    """按角色登录：admin 用管理台用途会话，其余用户端用途（两会话域隔离）。"""
    session = env["session"]
    token = sessions.login(
        session, username=f"{env['prefix']}-{role}", password=env["password"],
        purpose=(identity_models.SESSION_PURPOSE_ADMIN if role == "admin"
                 else identity_models.SESSION_PURPOSE_USER)).token
    return {"Authorization": f"Bearer {token}"}


def test_repository_lifecycle_acceptance(env):
    session = env["session"]
    client = TestClient(create_app(process="api"))
    author = _headers(env, "author")
    installer = _headers(env, "installer")
    stranger = _headers(env, "stranger")
    admin = _headers(env, "admin")

    # ---- 1. A 上传 V1：待验证（A05/REPO-03）——发布前他人不可见、不可装
    resp = client.post("/api/user/repository/upload", headers=author, json={
        "skill_id": env["personal"].id, "revision_id": env["rev1"].id,
        "display_version": "1.0.0", "confirm_share": True, "name": "验收共享技能",
    })
    assert resp.status_code == 200
    v1 = resp.json()
    assert v1["status"] == "pending"
    repo_skill_id = v1["repository_skill_id"]

    resp = client.get("/api/user/repository/skills", headers=stranger)
    assert all(s["repository_skill_id"] != repo_skill_id
               for s in resp.json()["skills"])  # 无已发布版本：整体不可见
    resp = client.post(
        f"/api/user/repository/versions/{v1['version_id']}/install",
        headers=stranger)
    assert resp.status_code == 409 and "已发布" in resp.json()["error"]["message"]

    # ---- 2. 管理员发布 + 设推荐 → B 浏览可见、兼容通过、安装（REPO-01/02/05）
    resp = client.post(f"/api/admin/repository/versions/{v1['version_id']}/status",
                       headers=admin, json={"to_status": "published"})
    assert resp.status_code == 200
    resp = client.post(
        f"/api/admin/repository/skills/{repo_skill_id}/recommended",
        headers=admin, json={"version_id": v1["version_id"]})
    assert resp.status_code == 200

    resp = client.get("/api/user/repository/skills?q=验收", headers=installer)
    entries = [s for s in resp.json()["skills"]
               if s["repository_skill_id"] == repo_skill_id]
    assert entries and entries[0]["recommended_version_id"] == v1["version_id"]

    resp = client.get(
        f"/api/user/repository/versions/{v1['version_id']}/compatibility",
        headers=installer)
    assert resp.json()["compatible"] is True

    scope_before = session.execute(select(identity_models.UserCustomerScope)
        .where(identity_models.UserCustomerScope.user_id
               == env["users"]["installer"].id)).scalars().all()
    resp = client.post(
        f"/api/user/repository/versions/{v1['version_id']}/install",
        headers=installer)
    assert resp.status_code == 200
    installed = resp.json()
    assert installed["content_hash"] == v1["content_hash"]
    session.rollback()  # HTTP 提交后释放快照
    scope_after = session.execute(select(identity_models.UserCustomerScope)
        .where(identity_models.UserCustomerScope.user_id
               == env["users"]["installer"].id)).scalars().all()
    assert scope_after == scope_before  # 安装不增加业务权限（A05/A11）

    # ---- 3. B 运行副本（202 受理）：运行快照固定在 V1（A12 前半）
    copy_id = installed["skill_id"]
    resp = client.post(f"/api/user/skills/{copy_id}/runs",
                       json={"inputs": {"order_id": 10248}, "mode": "formal"},
                       headers=installer)
    assert resp.status_code == 202
    run_v1_id = resp.json()["run_id"]
    session.rollback()
    run_v1 = session.get(Run, run_v1_id)
    assert run_v1.content_hash == v1["content_hash"]

    # ---- 4. 同技能发布 V2（REPO-07 多版本并存）→ B 升级
    rev2 = skill_storage.save_revision(
        session, actor_user_id=env["users"]["author"].id,
        skill_id=env["personal"].id, files=_files("v2"), display_version="个人 2")
    session.commit()
    resp = client.post("/api/user/repository/upload", headers=author, json={
        "skill_id": env["personal"].id, "revision_id": rev2.id,
        "display_version": "2.0.0", "confirm_share": True,
        "repository_skill_id": repo_skill_id,
    })
    v2 = resp.json()
    assert v2["status"] == "pending"  # 不覆盖既有版本：新版本行
    assert v2["version_no"] == 2
    resp = client.post(f"/api/admin/repository/versions/{v2['version_id']}/status",
                       headers=admin, json={"to_status": "published"})
    assert resp.status_code == 200  # V1/V2 同时已发布

    resp = client.get(f"/api/user/repository/skills/{repo_skill_id}",
                      headers=installer)
    published = [v for v in resp.json()["versions"] if v["status"] == "published"]
    assert {v["version_no"] for v in published} == {1, 2}

    resp = client.post(
        f"/api/user/repository/versions/{v2['version_id']}/upgrade",
        headers=installer)
    assert resp.status_code == 200
    upgraded = resp.json()
    assert upgraded["skill_id"] == copy_id and upgraded["revision_no"] == 2
    assert upgraded["previous_version_id"] == v1["version_id"]

    # 旧运行原快照（A12/REPO-06）；升级后的新运行用 V2
    session.rollback()
    assert session.get(Run, run_v1_id).content_hash == v1["content_hash"]
    resp = client.post(f"/api/user/skills/{copy_id}/runs",
                       json={"inputs": {"order_id": 10249}, "mode": "formal"},
                       headers=installer)
    session.rollback()
    assert session.get(Run, resp.json()["run_id"]).content_hash == v2["content_hash"]

    # ---- 5. 废弃 V1（A20）：阻止新安装、保留历史、推荐指针只指向已发布
    resp = client.post(f"/api/admin/repository/versions/{v1['version_id']}/status",
                       headers=admin,
                       json={"to_status": "deprecated", "note": "旧版下线"})
    assert resp.status_code == 409  # V1 是推荐版本：先切指针（指针保护）
    resp = client.post(
        f"/api/admin/repository/skills/{repo_skill_id}/recommended",
        headers=admin, json={"version_id": v2["version_id"]})
    assert resp.status_code == 200
    resp = client.post(f"/api/admin/repository/versions/{v1['version_id']}/status",
                       headers=admin,
                       json={"to_status": "deprecated", "note": "旧版下线"})
    assert resp.status_code == 200

    resp = client.post(
        f"/api/user/repository/versions/{v1['version_id']}/install",
        headers=stranger)
    assert resp.status_code == 409  # 废弃阻止新安装
    # 已有副本与安装历史不受废弃影响：superseded 事实行保留、副本可再升级
    session.rollback()
    rows = session.execute(select(models.Installation).where(
        models.Installation.user_id == env["users"]["installer"].id)).scalars().all()
    by_version = {r.repository_version_id: r.status for r in rows}
    assert by_version[v1["version_id"]] == "superseded"
    assert by_version[v2["version_id"]] == "installed"
    copy = session.get(skill_models.Skill, copy_id)
    assert copy.source_repository_version_id == v2["version_id"]
    # 推荐指针始终指向明确已发布版本：V2
    resp = client.get(f"/api/user/repository/skills/{repo_skill_id}",
                      headers=installer)
    assert resp.json()["recommended_version_id"] == v2["version_id"]

    # ---- 6. 坏依赖进不了仓库：引用未声明工具的修订在保存处被拒（A06/A10）
    bad = _files("bad")
    bad_wf = json.loads(bad["workflow.json"])
    bad_wf["nodes"][0]["tool"] = "execute_sql"  # 未声明且不在契约注册表
    bad["workflow.json"] = json.dumps(bad_wf, ensure_ascii=False)
    from app.infrastructure.errors import AppError
    with pytest.raises(AppError) as exc_info:
        skill_storage.save_revision(
            session, actor_user_id=env["users"]["author"].id,
            skill_id=env["personal"].id, files=bad, display_version="坏依赖")
    assert "nodes[0].tool" in str(exc_info.value.message)
    session.rollback()
    # 仓库只能从本人修订上传：坏修订不存在，无从进入仓库
    resp = client.get("/api/user/skills/{env_personal}/revisions".format(
        env_personal=env["personal"].id), headers=author)
    revisions = resp.json()["revisions"]
    assert all("坏依赖" not in (r["display_version"] or "") for r in revisions)


def test_download_contains_only_package_files(env):
    """A05/REPO-04：下载面只含允许文件（说明/流程/示例/参考）与内容哈希，
    不含凭据、客户数据或运行日志——包内容即上传时的文件集。"""
    session = env["session"]
    personal, rev1 = skill_storage.create_skill(
        session, owner_user_id=env["users"]["author"].id, name="下载验收源",
        files={"SKILL.md": "# 下载验收\n说明。",
               "workflow.json": json.dumps(_wf("dl"), ensure_ascii=False),
               "examples.json": json.dumps([{"order_id": 10248}]),
               "references/notes.md": "仅文本参考。"})
    version = service.upload_from_revision(
        session, actor_user_id=env["users"]["author"].id,
        skill_id=personal.id, revision_id=rev1.id, display_version="1.0.0",
        confirm_share=True, name="下载验收共享技能")
    storage.set_version_status(session, version_id=version.id,
                               to_status="published")
    session.commit()

    client = TestClient(create_app(process="api"))
    author = _headers(env, "author")
    resp = client.get(
        f"/api/user/repository/versions/{version.id}/download", headers=author)
    body = resp.json()
    assert set(body["files"]) == {"SKILL.md", "workflow.json",
                                  "examples.json", "references/notes.md"}
    flattened = json.dumps(body["files"], ensure_ascii=False)
    for absent in ("api_key", "sk-", "password", "session", "日志", "customer_id"):
        assert absent not in flattened
    # 内容哈希可核对（与个人修订同一算法：sorted(path + \0 + sha256(content))）
    import hashlib
    digest = hashlib.sha256()
    for path in sorted(body["files"]):
        digest.update(path.encode("utf-8"))
        digest.update(b"\x00")
        digest.update(hashlib.sha256(
            body["files"][path].encode("utf-8")).digest())
    assert digest.hexdigest() == body["content_hash"]
