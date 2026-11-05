"""P08-09 升级语义测试（真实 MySQL + 真实 HTTP）。

- 升级=同一份个人副本追加新修订并移动当前指针：旧修订不可变保留，
  来源指针/内容哈希改指新版本，草稿刷新为新版本内容；
- 旧运行继续用自带快照（content_hash/修订指向升级不变），升级后的
  新运行用新修订——"新安装版本只影响新运行"；
- 安装事实行追加（旧行 superseded、新行 installed），历史可查，多版本
  可来回切换；
- 守卫：未安装指引先安装、同版本 409、目标必须已发布（pending 拒绝）；
- 废弃阻止新安装与升级，但已有副本、修订与安装历史不受废弃影响。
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
from app.modules.runtime_models import Run, RunEvent, RunStep, UserQuestion
from app.modules.skills import storage as skill_storage
from app.modules.skills import models as skill_models

PASSWORD = "t-P809-pw-abcdef-123456"


def _wf(marker: str) -> dict:
    return {
        "schema_version": "1.0",
        "id": "upgrade-look",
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
             "value": {"marker": marker,
                       "order": {"ref": "steps.lookup#/data/0"}}},
        ],
    }


def _files(marker: str) -> dict[str, str]:
    return {
        "SKILL.md": f"# 升级技能\n按订单号查询订单（{marker}）。",
        "workflow.json": json.dumps(_wf(marker), ensure_ascii=False),
    }


@pytest.fixture()
def env():
    session = get_session_factory()()
    prefix = f"t-p809-{uuid.uuid4().hex[:8]}"
    author, _ = identity_service.create_user(
        session, actor_role="admin", username=f"{prefix}-author",
        password=PASSWORD, display_name="P08-09 作者")
    installer, _ = identity_service.create_user(
        session, actor_role="admin", username=f"{prefix}-installer",
        password=PASSWORD, display_name="P08-09 安装者",
        customer_ids=(27,))  # P10-04：升级后执行旧运行需覆盖订单锚点客户
    stranger, _ = identity_service.create_user(
        session, actor_role="admin", username=f"{prefix}-stranger",
        password=PASSWORD, display_name="P08-09 陌生人")

    # v1/v2 已发布（升级与来回切换），v3 待验证（守卫）
    personal, rev1 = skill_storage.create_skill(
        session, owner_user_id=author.id, name="升级源技能",
        files=_files("v1"))
    v1 = service.upload_from_revision(
        session, actor_user_id=author.id, skill_id=personal.id,
        revision_id=rev1.id, display_version="1.0.0", confirm_share=True,
        name="升级目标技能")
    storage.set_version_status(session, version_id=v1.id,
                               to_status="published")
    rev2 = skill_storage.save_revision(
        session, actor_user_id=author.id, skill_id=personal.id,
        files=_files("v2"), display_version="个人 2")
    v2 = service.upload_from_revision(
        session, actor_user_id=author.id, skill_id=personal.id,
        revision_id=rev2.id, display_version="2.0.0", confirm_share=True,
        repository_skill_id=v1.repository_skill_id)
    storage.set_version_status(session, version_id=v2.id,
                               to_status="published")
    rev3 = skill_storage.save_revision(
        session, actor_user_id=author.id, skill_id=personal.id,
        files=_files("v3"), display_version="个人 3")
    v3 = service.upload_from_revision(
        session, actor_user_id=author.id, skill_id=personal.id,
        revision_id=rev3.id, display_version="3.0.0", confirm_share=True,
        repository_skill_id=v1.repository_skill_id)
    storage.set_recommended_version(
        session, skill_id=v1.repository_skill_id, version_id=v1.id)
    session.commit()

    def token_for(username: str) -> str:
        return sessions.login(
            session, username=username, password=PASSWORD,
            purpose=identity_models.SESSION_PURPOSE_USER).token

    client = TestClient(create_app(process="api"))
    users = [author, installer, stranger]

    yield {
        "session": session, "author": author, "installer": installer,
        "stranger": stranger, "skill": v1.repository_skill_id,
        "v1": v1, "v2": v2, "v3": v3,
        "client": client,
        "author_headers": {"Authorization": f"Bearer {token_for(f'{prefix}-author')}"},
        "installer_headers": {"Authorization": f"Bearer {token_for(f'{prefix}-installer')}"},
        "stranger_headers": {"Authorization": f"Bearer {token_for(f'{prefix}-stranger')}"},
    }

    session.rollback()
    uid = [u.id for u in users]
    # 运行与任务行（含升级前创建的快照运行）；P10-04 起本模块会真实执行
    # 技能运行——run_steps/run_events/user_questions 子行须先清
    run_ids = select(Run.id).where(Run.owner_user_id.in_(uid))
    session.execute(delete(Job).where(Job.run_id.in_(run_ids)))
    for table, column in ((RunEvent, "task_id"), (RunStep, "run_id"),
                          (UserQuestion, "run_id")):
        session.execute(delete(table).where(getattr(table, column).in_(run_ids)))
    session.execute(delete(Run).where(Run.owner_user_id.in_(uid)))
    session.execute(models.RepositorySkill.__table__.update().values(
        recommended_version_id=None))
    session.execute(delete(models.Installation).where(
        models.Installation.user_id.in_(uid)))
    session.execute(delete(skill_models.Skill).where(
        skill_models.Skill.owner_user_id.in_(uid)))
    for table in (models.RepositoryFile, models.RepositoryVersion,
                  models.RepositorySkill):
        session.execute(delete(table))
    for row in users:
        session.execute(delete(identity_models.AuthSession).where(
            identity_models.AuthSession.user_id == row.id))
        session.execute(delete(identity_models.UserCustomerScope).where(
            identity_models.UserCustomerScope.user_id == row.id))
        session.execute(delete(identity_models.User).where(
            identity_models.User.id == row.id))
    session.commit()
    session.close()


def _install(client, headers, version_id) -> dict:
    resp = client.post(f"/api/user/repository/versions/{version_id}/install",
                       headers=headers)
    assert resp.status_code == 200
    return resp.json()


@pytest.fixture()
def saver():
    from app.infrastructure.checkpointer import build_checkpointer_from_settings

    return build_checkpointer_from_settings()


def _drain(saver, session, *, limit: int = 10) -> list[dict]:
    """把队列跑空（真实 Worker 领取路径）；REPEATABLE READ 须提交换快照。"""
    from app.modules.worker import run_worker_once

    outcomes = []
    for _ in range(limit):
        outcome = run_worker_once(saver, f"test-{uuid.uuid4().hex[:8]}",
                                  lease_seconds=60)
        if outcome["status"] == "idle":
            break
        outcomes.append(outcome)
    session.commit()
    session.expire_all()
    return outcomes


def test_upgrade_mid_run_old_run_completes_on_old_version(env, saver):
    """P10-04/A12：升级只影响新运行——升级前受理的旧运行执行时用自带快照。

    既有 test_upgrade_semantics 只断言运行创建即固化的快照字段；本用例把
    旧运行真正执行完：v1 受理运行在升级 v1→v2 之后才被 Worker 领取，仍按
    v1 快照语义完成（输出 v1 标记、修订指向与内容哈希不漂移）；随后的
    新运行才呈现 v2 语义。
    """
    client, session = env["client"], env["session"]

    installed = _install(client, env["installer_headers"], env["v1"].id)
    copy_id = installed["skill_id"]
    old_revision_id = session.get(
        skill_models.Skill, copy_id).current_revision_id
    session.rollback()

    # 升级前受理运行（真实订单 30 锚点），不派 Worker——排队窗口
    resp = client.post(f"/api/user/skills/{copy_id}/runs",
                       json={"inputs": {"order_id": 30}, "mode": "formal"},
                       headers=env["installer_headers"])
    assert resp.status_code == 202
    run_before_id = resp.json()["run_id"]

    # 排队窗口内升级 v1 → v2（副本指针/修订/草稿全部指向 v2）
    resp = client.post(
        f"/api/user/repository/versions/{env['v2'].id}/upgrade",
        headers=env["installer_headers"])
    assert resp.status_code == 200

    # 旧运行此时才被 Worker 领取执行：用自带 v1 快照完成，不漂移
    _drain(saver, session)
    run_before = session.get(Run, run_before_id)
    assert run_before.status == "succeeded"
    assert run_before.output["marker"] == "v1"
    assert run_before.output["order"]["id"] == 30
    assert run_before.content_hash == env["v1"].content_hash
    assert run_before.skill_revision_id == old_revision_id

    # 升级后的新运行用新修订（v2 语义）
    resp = client.post(f"/api/user/skills/{copy_id}/runs",
                       json={"inputs": {"order_id": 30}, "mode": "formal"},
                       headers=env["installer_headers"])
    _drain(saver, session)
    run_after = session.get(Run, resp.json()["run_id"])
    assert run_after.status == "succeeded"
    assert run_after.output["marker"] == "v2"
    assert run_after.content_hash == env["v2"].content_hash


def test_upgrade_semantics(env):
    client, session = env["client"], env["session"]

    installed = _install(client, env["installer_headers"], env["v1"].id)
    copy_id = installed["skill_id"]
    old_revision_id = session.get(
        skill_models.Skill, copy_id).current_revision_id

    # 升级前创建运行（202 受理；无 Worker 不执行）
    resp = client.post(f"/api/user/skills/{copy_id}/runs",
                       json={"inputs": {"order_id": 10248}, "mode": "formal"},
                       headers=env["installer_headers"])
    assert resp.status_code == 202
    run_before_id = resp.json()["run_id"]

    # 详情暴露当前安装（升级入口数据源）
    resp = client.get(f"/api/user/repository/skills/{env['skill']}",
                      headers=env["installer_headers"])
    assert resp.json()["my_installation"]["version_id"] == env["v1"].id

    # 升级到 v2：同一份副本追加修订，指针/哈希/草稿随新版本
    resp = client.post(
        f"/api/user/repository/versions/{env['v2'].id}/upgrade",
        headers=env["installer_headers"])
    assert resp.status_code == 200
    body = resp.json()
    assert body["skill_id"] == copy_id and body["revision_no"] == 2
    assert body["previous_version_id"] == env["v1"].id
    assert body["content_hash"] == env["v2"].content_hash

    # 升级在另一会话提交：回滚释放本会话 REPEATABLE READ 快照再断言落库值
    session.rollback()
    copy = session.get(skill_models.Skill, copy_id)
    assert copy.source_repository_version_id == env["v2"].id
    new_revision = session.get(skill_models.SkillRevision,
                               copy.current_revision_id)
    assert new_revision.id != old_revision_id
    assert new_revision.content_hash == env["v2"].content_hash
    assert session.get(skill_models.SkillRevision,
                       old_revision_id).content_hash == env["v1"].content_hash
    draft = json.loads(copy.draft_files) if isinstance(
        copy.draft_files, str) else copy.draft_files
    assert "（v2）" in draft["SKILL.md"]

    # 旧运行自带快照不变；升级后的新运行用新修订
    run_before = session.get(Run, run_before_id)
    assert run_before.content_hash == env["v1"].content_hash
    assert run_before.skill_revision_id == old_revision_id
    resp = client.post(f"/api/user/skills/{copy_id}/runs",
                       json={"inputs": {"order_id": 10249}, "mode": "formal"},
                       headers=env["installer_headers"])
    session.rollback()
    run_after = session.get(Run, resp.json()["run_id"])
    assert run_after.content_hash == env["v2"].content_hash
    assert run_after.skill_revision_id == new_revision.id

    # 安装历史：旧行 superseded、新行 installed；可再切回 v1（多版本并存）
    rows = session.execute(select(models.Installation).where(
        models.Installation.user_id == env["installer"].id,
        models.Installation.repository_skill_id == env["skill"])
    ).scalars().all()
    by_version = {r.repository_version_id: r for r in rows}
    assert by_version[env["v1"].id].status == "superseded"
    assert by_version[env["v2"].id].status == "installed"
    resp = client.get(f"/api/user/repository/skills/{env['skill']}",
                      headers=env["installer_headers"])
    assert resp.json()["my_installation"]["version_id"] == env["v2"].id
    resp = client.post(
        f"/api/user/repository/versions/{env['v1'].id}/upgrade",
        headers=env["installer_headers"])
    assert resp.status_code == 200 and resp.json()["revision_no"] == 3
    session.rollback()
    rows = session.execute(select(models.Installation).where(
        models.Installation.user_id == env["installer"].id,
        models.Installation.repository_skill_id == env["skill"])
    ).scalars().all()
    assert len(rows) == 3  # 三条事实行，历史完整


def test_upgrade_guards(env):
    client = env["client"]

    # 未安装：指引先安装
    resp = client.post(
        f"/api/user/repository/versions/{env['v2'].id}/upgrade",
        headers=env["installer_headers"])
    assert resp.status_code == 409
    assert "先安装" in resp.json()["error"]["message"]

    # 安装后：同版本升级 409；目标 pending 409；安装其它版本指引升级
    _install(client, env["installer_headers"], env["v1"].id)
    resp = client.post(
        f"/api/user/repository/versions/{env['v1'].id}/upgrade",
        headers=env["installer_headers"])
    assert resp.status_code == 409 and "已是当前" in resp.json()["error"]["message"]
    resp = client.post(
        f"/api/user/repository/versions/{env['v3'].id}/upgrade",
        headers=env["installer_headers"])
    assert resp.status_code == 409 and "已发布" in resp.json()["error"]["message"]
    resp = client.post(
        f"/api/user/repository/versions/{env['v2'].id}/install",
        headers=env["installer_headers"])
    assert resp.status_code == 409 and "升级" in resp.json()["error"]["message"]

    # 陌生人未安装同样指引；不存在 404；未登录 401
    resp = client.post(
        f"/api/user/repository/versions/{env['v2'].id}/upgrade",
        headers=env["stranger_headers"])
    assert resp.status_code == 409
    assert client.post("/api/user/repository/versions/none/upgrade",
                       headers=env["stranger_headers"]).status_code == 404
    assert client.post(
        f"/api/user/repository/versions/{env['v2'].id}/upgrade"
    ).status_code == 401


def test_deprecated_blocks_new_install_keeps_existing(env):
    client, session = env["client"], env["session"]

    installed = _install(client, env["installer_headers"], env["v1"].id)
    copy_id = installed["skill_id"]

    # v1 是推荐版本：先清指针再废弃（P08-05 保护）
    storage.clear_recommended_version(session, skill_id=env["skill"])
    storage.set_version_status(session, version_id=env["v1"].id,
                               to_status="deprecated", note="旧版下线")
    session.commit()

    # 废弃阻止新安装与升级
    resp = client.post(
        f"/api/user/repository/versions/{env['v1'].id}/install",
        headers=env["stranger_headers"])
    assert resp.status_code == 409 and "已发布" in resp.json()["error"]["message"]
    resp = client.post(
        f"/api/user/repository/versions/{env['v1'].id}/upgrade",
        headers=env["stranger_headers"])
    assert resp.status_code == 409

    # 已有副本与历史不受废弃影响：技能行/来源指针/修订/安装事实行原样
    copy = session.get(skill_models.Skill, copy_id)
    assert copy is not None and copy.source_repository_version_id == env["v1"].id
    revision = session.get(skill_models.SkillRevision,
                           copy.current_revision_id)
    assert revision.content_hash == env["v1"].content_hash
    installation = session.get(models.Installation,
                               installed["installation_id"])
    assert installation.status == "installed"

    # 仍可升级到其它已发布版本（v2）
    resp = client.post(
        f"/api/user/repository/versions/{env['v2'].id}/upgrade",
        headers=env["installer_headers"])
    assert resp.status_code == 200
    # 已装 v1（现已废弃）再装 v1 → 仍是"已是当前版本"路径之外的 409：
    # 废弃版本不可再成为安装目标
    resp = client.post(
        f"/api/user/repository/versions/{env['v1'].id}/upgrade",
        headers=env["installer_headers"])
    assert resp.status_code == 409 and "已发布" in resp.json()["error"]["message"]
