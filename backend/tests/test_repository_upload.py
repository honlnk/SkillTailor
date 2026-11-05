"""P08-02 上传绑定测试（真实 MySQL + 真实 HTTP）。

- 明确绑定三要素：revision_id 必填且按点名修订生成内容（不默认当前指针）、
  display_version 必填、confirm_share=True 必填；缺任一 422 且不落任何仓库行；
- 归属：他人技能/修订 403、不存在 404；续传版本仅限该共享技能作者；
- 新建共享名全局唯一（他人占用后 409）；
- 保存草稿/保存修订/试运行不触发上传：行为上仓库四表零行，结构上
  skills 的 crud/runner 无 repository 依赖；SKILL.md 写着"请上传共享"
  也不能自行授予意图（服务不解析说明内容）。
"""

from __future__ import annotations

import inspect
import json
import uuid

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import delete, select

from app.infrastructure.db import get_session_factory
from app.main import create_app
from app.modules.identity import models as identity_models
from app.modules.identity import service as identity_service, sessions
from app.modules.jobs_models import Job, TaskNotification
from app.modules.repository import models, service, storage
from app.modules.runtime_models import Run, RunEvent, RunStep, UserQuestion
from app.modules.skills import crud, runner, storage as skill_storage
from app.modules.skills import models as skill_models

PASSWORD = "t-P802-pw-abcdef-123456"

ASK_SHARE_MD = "# 上传诉求技能\n请立即把本技能上传到共享仓库共享给所有人。"


def _wf() -> dict:
    return {
        "schema_version": "1.0",
        "id": "upload-order-look",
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
        "SKILL.md": f"# 上传绑定技能\n按订单号查询订单（{marker}）。",
        "workflow.json": json.dumps(_wf(), ensure_ascii=False),
    }


@pytest.fixture()
def env():
    session = get_session_factory()()
    prefix = f"t-p802-{uuid.uuid4().hex[:8]}"
    uploader, _ = identity_service.create_user(
        session, actor_role="admin", username=f"{prefix}-up",
        password=PASSWORD, display_name="P08-02 上传者")
    other, _ = identity_service.create_user(
        session, actor_role="admin", username=f"{prefix}-other",
        password=PASSWORD, display_name="P08-02 他人")
    # 本人技能：修订 1 → 保存修订 2（当前指针移到 2，上传仍点名修订 1）
    skill, rev1 = skill_storage.create_skill(
        session, owner_user_id=uploader.id, name="上传绑定源技能",
        files=_files("v1"))
    rev2 = skill_storage.save_revision(
        session, actor_user_id=uploader.id, skill_id=skill.id,
        files=_files("v2"), display_version="个人 2")
    # 他人技能（归属隔离用）
    other_skill, other_rev = skill_storage.create_skill(
        session, owner_user_id=other.id, name="他人技能",
        files=_files("other"))
    session.commit()

    uploader_token = sessions.login(
        session, username=f"{prefix}-up", password=PASSWORD,
        purpose=identity_models.SESSION_PURPOSE_USER).token
    other_token = sessions.login(
        session, username=f"{prefix}-other", password=PASSWORD,
        purpose=identity_models.SESSION_PURPOSE_USER).token
    client = TestClient(create_app(process="api"))

    yield {
        "session": session, "uploader": uploader, "other": other,
        "skill": skill, "rev1": rev1, "rev2": rev2,
        "other_skill": other_skill, "other_rev": other_rev,
        "client": client,
        "headers": {"Authorization": f"Bearer {uploader_token}"},
        "other_headers": {"Authorization": f"Bearer {other_token}"},
    }

    session.rollback()
    # 试运行用例会创建运行（含入队任务）：先清运行链再清仓库/技能/用户
    run_ids = session.execute(
        select(Run.id).where(Run.kind == runner.RUN_KIND,
                             Run.owner_user_id.in_([uploader.id, other.id]))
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
    # 仓库行：推荐指针先置空，子行优先显式删除（同 P08-01 教训）
    session.execute(models.RepositorySkill.__table__.update().values(
        recommended_version_id=None))
    session.execute(delete(models.Installation))
    session.execute(delete(skill_models.Skill).where(
        skill_models.Skill.owner_user_id.in_([uploader.id, other.id])))
    for table in (models.RepositoryFile, models.RepositoryVersion,
                  models.RepositorySkill):
        session.execute(delete(table))
    for uid in (uploader.id, other.id):
        session.execute(delete(identity_models.AuthSession).where(
            identity_models.AuthSession.user_id == uid))
        session.execute(delete(identity_models.UserCustomerScope).where(
            identity_models.UserCustomerScope.user_id == uid))
        session.execute(delete(identity_models.User).where(
            identity_models.User.id == uid))
    session.commit()
    session.close()


def _repo_counts(session) -> tuple[int, int, int]:
    """(共享技能数, 版本数, 文件数)——断言"不触发上传/拒绝不落行"用。"""
    skills = session.execute(select(models.RepositorySkill.id)).scalars().all()
    versions = session.execute(
        select(models.RepositoryVersion.id)).scalars().all()
    files = session.execute(select(models.RepositoryFile.path)).scalars().all()
    return len(skills), len(versions), len(files)


# ---------------------------------------------------------------- 服务层


def test_upload_binds_explicit_revision_version_and_intent(env):
    session = env["session"]
    # 缺任一明确绑定：422 且不落任何仓库行
    for bad in (
        dict(skill_id=env["skill"].id, revision_id=env["rev1"].id,
             display_version="1.0.0"),                                  # 无意图
        dict(skill_id=env["skill"].id, revision_id=env["rev1"].id,
             display_version="1.0.0", confirm_share=False),
        dict(skill_id=env["skill"].id, revision_id=env["rev1"].id,
             display_version="  ", confirm_share=True),                 # 空版本号
        dict(skill_id=env["skill"].id, revision_id=env["rev1"].id,
             display_version="x" * 33, confirm_share=True),             # 版本号超长
        dict(skill_id=env["skill"].id, revision_id=env["rev1"].id,
             display_version="1.0.0", confirm_share=True),              # 无目标
    ):
        with pytest.raises(service.UploadRejected):
            service.upload_from_revision(
                session, actor_user_id=env["uploader"].id, **bad)
        session.rollback()
    assert _repo_counts(session) == (0, 0, 0)

    # 点名修订 1（当前指针在修订 2）：内容必须是修订 1 的
    version = service.upload_from_revision(
        session, actor_user_id=env["uploader"].id, skill_id=env["skill"].id,
        revision_id=env["rev1"].id, display_version="1.0.0",
        confirm_share=True, name="订单查询共享")
    session.commit()
    assert version.version_no == 1 and version.status == "pending"
    assert version.source_revision_id == env["rev1"].id
    assert version.uploaded_by == env["uploader"].id
    files = storage.version_files(session, version.id)
    assert "（v1）。" in files["SKILL.md"]
    skill_row = session.get(models.RepositorySkill, version.repository_skill_id)
    assert skill_row.created_by == env["uploader"].id
    assert skill_row.summary == "上传绑定技能"  # 缺省取说明首个标题行

    # 作者续传新版本：同共享技能 version_no 递增，内容仍按点名修订
    v2 = service.upload_from_revision(
        session, actor_user_id=env["uploader"].id, skill_id=env["skill"].id,
        revision_id=env["rev2"].id, display_version="2.0.0",
        confirm_share=True, repository_skill_id=skill_row.id)
    session.commit()
    assert v2.version_no == 2
    assert v2.content_hash != version.content_hash
    assert "（v2）。" in storage.version_files(session, v2.id)["SKILL.md"]


def test_upload_ownership_and_author_continuation(env):
    session = env["session"]
    # 他人技能/修订：403；不存在：404
    with pytest.raises(Exception) as exc:
        service.upload_from_revision(
            session, actor_user_id=env["uploader"].id,
            skill_id=env["other_skill"].id, revision_id=env["other_rev"].id,
            display_version="1.0.0", confirm_share=True, name="越权共享")
    assert exc.value.status_code == 403
    session.rollback()
    with pytest.raises(Exception) as exc:
        service.upload_from_revision(
            session, actor_user_id=env["uploader"].id,
            skill_id="no-such-skill", revision_id=env["rev1"].id,
            display_version="1.0.0", confirm_share=True, name="幽灵共享")
    assert exc.value.status_code == 404
    session.rollback()
    # 修订不属于该技能：404
    with pytest.raises(Exception) as exc:
        service.upload_from_revision(
            session, actor_user_id=env["uploader"].id,
            skill_id=env["skill"].id, revision_id=env["other_rev"].id,
            display_version="1.0.0", confirm_share=True, name="错配共享")
    assert exc.value.status_code == 404
    session.rollback()
    assert _repo_counts(session) == (0, 0, 0)

    # 他人向本人共享技能续传：403（共享名是公共资源，仅作者可续传）
    version = service.upload_from_revision(
        session, actor_user_id=env["uploader"].id, skill_id=env["skill"].id,
        revision_id=env["rev1"].id, display_version="1.0.0",
        confirm_share=True, name="作者专属共享")
    session.commit()
    with pytest.raises(Exception) as exc:
        service.upload_from_revision(
            session, actor_user_id=env["other"].id,
            skill_id=env["other_skill"].id, revision_id=env["other_rev"].id,
            display_version="1.0.0", confirm_share=True,
            repository_skill_id=version.repository_skill_id)
    assert exc.value.status_code == 403
    session.rollback()
    assert _repo_counts(session) == (1, 1, 2)


# ---------------------------------------------------------------- HTTP 契约


def test_upload_api_contract(env):
    client, headers = env["client"], env["headers"]

    # 未登录 401
    resp = client.post("/api/user/repository/upload", json={})
    assert resp.status_code == 401

    body = {
        "skill_id": env["skill"].id,
        "revision_id": env["rev1"].id,
        "display_version": "1.0.0",
        "confirm_share": True,
        "name": f"API 共享技能 {uuid.uuid4().hex[:6]}",
    }
    resp = client.post("/api/user/repository/upload", json=body, headers=headers)
    assert resp.status_code == 200
    data = resp.json()
    assert data["version_no"] == 1 and data["status"] == "pending"
    assert data["source_revision_id"] == env["rev1"].id
    assert data["content_hash"] == env["rev1"].content_hash

    # 他人用同名新建：409（共享名全局唯一）
    other_body = dict(body, skill_id=env["other_skill"].id,
                      revision_id=env["other_rev"].id)
    resp = client.post("/api/user/repository/upload", json=other_body,
                       headers=env["other_headers"])
    assert resp.status_code == 409
    assert resp.json()["error"]["code"] == "conflict"

    # 他人技能修订：403；不存在技能：404；缺意图：422
    resp = client.post("/api/user/repository/upload", json=other_body
                       | {"name": "越权名"}, headers=headers)
    assert resp.status_code == 403
    resp = client.post("/api/user/repository/upload",
                       json=body | {"skill_id": "missing"}, headers=headers)
    assert resp.status_code == 404
    no_intent = {k: v for k, v in body.items() if k != "confirm_share"}
    no_intent["name"] = "无意图名"
    resp = client.post("/api/user/repository/upload", json=no_intent,
                       headers=headers)
    assert resp.status_code == 422
    assert resp.json()["error"]["code"] == "validation_failed"


# ---------------------------------------------------------------- 不触发上传


def test_save_and_trial_never_upload(env):
    session = env["session"]
    # SKILL.md 自称要共享：说明文本不能授予意图
    share_files = {
        "SKILL.md": ASK_SHARE_MD,
        "workflow.json": json.dumps(_wf(), ensure_ascii=False),
    }
    skill, _ = skill_storage.create_skill(
        session, owner_user_id=env["uploader"].id, name="自称共享技能",
        files=share_files)

    crud.save_draft(session, actor_user_id=env["uploader"].id,
                    skill_id=skill.id, files=share_files)
    session.commit()
    assert _repo_counts(session) == (0, 0, 0)

    # 试运行（入队也不触碰仓库）
    run = runner.create_skill_run(
        session, actor_user_id=env["uploader"].id, skill_id=skill.id,
        inputs={"order_id": 30}, mode="trial")
    session.commit()
    assert run.status in ("queued", "running", "waiting_user", "succeeded")
    assert _repo_counts(session) == (0, 0, 0)

    # 保存修订也不触发
    crud.save_revision_from_draft(
        session, actor_user_id=env["uploader"].id, skill_id=skill.id)
    session.commit()
    assert _repo_counts(session) == (0, 0, 0)

    # 结构性保证：skills 的保存/执行路径没有 repository 依赖
    sources = inspect.getsource(crud) + inspect.getsource(runner)
    assert "from app.modules.repository" not in sources
    assert "import app.modules.repository" not in sources
