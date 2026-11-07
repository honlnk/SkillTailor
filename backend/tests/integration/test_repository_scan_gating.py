"""P18/F1 回归：复扫命中的凭据标记阻断发布/安装/升级/推荐（失败先行）。

问题：scan_flags 只作人工复核展示，不做任何阻断——历史共享包按新规则
复扫命中的版本照样发布、安装、设为推荐。修复口径：凭据类发现（含
JSON 敏感键）进入 scan_flags 后，待验证版本不得发布；已发布版本停止
新安装与升级、不可设为推荐；已安装副本提示风险、不静默删除；业务数据
类标记保持 P08-03 人工复核语义不阻断。
"""

from __future__ import annotations

import json
import uuid

import pytest
from sqlalchemy import delete, select

from app.infrastructure.db import get_session_factory
from app.modules.identity import models as identity_models
from app.modules.identity import service as identity_service
from app.modules.repository import models, service, storage
from app.modules.repository.screening import ScreeningRejected
from app.modules.skills import crud as skill_crud
from app.modules.skills import storage as skill_storage
from tests.fixtures import cleanup_repository, settle_password

PASSWORD = "t-P18g-pw-abcdef-123456"


def _wf() -> dict:
    return {
        "schema_version": "1.0",
        "id": "scan-gate-01",
        "inputs_schema": {"type": "object", "properties": {}, "required": []},
        "dependencies": [{"tool": "query_database", "contract_version": "1"}],
        "entry": "done",
        "nodes": [{"id": "done", "type": "output", "value": {"ok": True}}],
    }


def _files(marker: str) -> dict[str, str]:
    return {
        "SKILL.md": f"# 门禁技能（{marker}）",
        "workflow.json": json.dumps(_wf(), ensure_ascii=False),
    }


def _credential_flags() -> list[dict]:
    """模拟复扫落库的凭据类发现（掩码摘录，无完整密文）。"""
    return [{"path": "examples/config.json",
             "kind": "JSON 敏感键（password）",
             "excerpt": "pass…23"}]


def _inject(session, version, flags: list[dict]) -> None:
    """直接改写版本 scan_flags——复扫脚本 apply 模式的等价产物。"""
    session.execute(
        models.RepositoryVersion.__table__.update()
        .where(models.RepositoryVersion.id == version.id)
        .values(scan_flags=json.dumps(flags, ensure_ascii=False)))
    session.commit()
    session.expire_all()  # 身份映射里的版本对象必须重读（expire_on_commit=False）


@pytest.fixture()
def env():
    session = get_session_factory()()
    prefix = f"t-p18g-{uuid.uuid4().hex[:8]}"
    author, _ = identity_service.create_user(
        session, actor_role="admin", username=f"{prefix}-author",
        password=PASSWORD, display_name="P18 门禁 作者")
    installer, _ = identity_service.create_user(
        session, actor_role="admin", username=f"{prefix}-installer",
        password=PASSWORD, display_name="P18 门禁 安装者")
    stranger, _ = identity_service.create_user(
        session, actor_role="admin", username=f"{prefix}-stranger",
        password=PASSWORD, display_name="P18 门禁 陌生人")
    settle_password(session, [author.id, installer.id, stranger.id])

    repo_name = f"门禁目标技能-{uuid.uuid4().hex[:6]}"
    personal, rev1 = skill_storage.create_skill(
        session, owner_user_id=author.id, name="门禁源技能", files=_files("v1"))
    v1 = service.upload_from_revision(
        session, actor_user_id=author.id, skill_id=personal.id,
        revision_id=rev1.id, display_version="1.0.0", confirm_share=True,
        name=repo_name)
    storage.set_version_status(session, version_id=v1.id, to_status="published")
    rev2 = skill_storage.save_revision(
        session, actor_user_id=author.id, skill_id=personal.id,
        files=_files("v2"), display_version="个人 2")
    v2 = service.upload_from_revision(
        session, actor_user_id=author.id, skill_id=personal.id,
        revision_id=rev2.id, display_version="2.0.0", confirm_share=True,
        repository_skill_id=v1.repository_skill_id)
    session.commit()

    yield {
        "session": session, "author": author, "installer": installer,
        "stranger": stranger, "skill_id": v1.repository_skill_id,
        "v1": v1, "v2": v2, "repo_name": repo_name,
    }

    session.rollback()
    cleanup_repository(session, owner_id=author.id,
                       user_ids=[author.id, installer.id, stranger.id])
    for account in (author, installer, stranger):
        session.execute(delete(identity_models.AuthSession).where(
            identity_models.AuthSession.user_id == account.id))
        session.execute(delete(identity_models.UserCustomerScope).where(
            identity_models.UserCustomerScope.user_id == account.id))
        session.execute(delete(identity_models.User).where(
            identity_models.User.id == account.id))
    session.commit()
    session.close()


def test_rescan_credential_flags_block_publish(env):
    session, v2 = env["session"], env["v2"]
    _inject(session, v2, _credential_flags())
    with pytest.raises(Exception) as err:
        storage.set_version_status(session, version_id=v2.id,
                                   to_status="published")
    assert err.value.status_code == 409
    assert "凭据" in err.value.message


def test_business_data_flags_keep_manual_review_semantics(env):
    """业务数据类标记（P08-03）仍不阻断发布。"""
    session, v2 = env["session"], env["v2"]
    _inject(session, v2, [{"path": "data.csv", "kind": "疑似客户名单",
                           "excerpt": "138…99"}])
    storage.set_version_status(session, version_id=v2.id, to_status="published")
    session.commit()


def test_flagged_published_version_stops_new_install(env):
    session, v1 = env["session"], env["v1"]
    service.install_version(session, actor_user_id=env["installer"].id,
                            version_id=v1.id)  # 命中前安装成功
    _inject(session, v1, _credential_flags())
    with pytest.raises(service.InstallRejected):
        service.install_version(session, actor_user_id=env["stranger"].id,
                                version_id=v1.id)


def test_flagged_target_version_blocks_upgrade(env):
    session = env["session"]
    service.install_version(session, actor_user_id=env["installer"].id,
                            version_id=env["v1"].id)
    storage.set_version_status(session, version_id=env["v2"].id,
                               to_status="published")
    session.commit()
    _inject(session, env["v2"], _credential_flags())
    with pytest.raises(service.UpgradeRejected):
        service.upgrade_version(session, actor_user_id=env["installer"].id,
                                version_id=env["v2"].id)


def test_flagged_version_cannot_be_recommended(env):
    session, v2 = env["session"], env["v2"]
    storage.set_version_status(session, version_id=v2.id, to_status="published")
    _inject(session, v2, _credential_flags())
    with pytest.raises(Exception) as err:
        storage.set_recommended_version(
            session, skill_id=env["skill_id"], version_id=v2.id)
    assert err.value.status_code == 409


def test_installed_copy_gets_risk_flag_without_deletion(env):
    """已安装副本：来源版本命中后提示风险，副本不删除、不静默改写。"""
    session, v1 = env["session"], env["v1"]
    installed = service.install_version(
        session, actor_user_id=env["installer"].id, version_id=v1.id)
    _inject(session, v1, _credential_flags())

    listing = skill_crud.list_skills(session, actor_user_id=env["installer"].id)
    from app.modules.repository import service as repo_service
    listing = repo_service.annotate_credential_risk(session, listing)
    entry = next(s for s in listing if s["skill_id"] == installed["skill_id"])
    assert entry.get("repository_credential_risk") is True  # 风险提示

    from app.modules.skills import models as skill_models
    copy = session.get(skill_models.Skill, installed["skill_id"])
    assert copy is not None and copy.status != "deleted"  # 不静默删除

    detail = service.version_detail(
        session, actor_user_id=env["installer"].id, version_id=v1.id)
    assert detail.get("credential_blocked") is True


def test_upload_with_json_credential_rejected_at_source(env):
    """含标准 JSON 凭据的上传在源头即阻断（服务层真实路径）。"""
    session, author = env["session"], env["author"]
    leak = _files("leak")
    leak["examples.json"] = json.dumps({
        "db": {"password": "super-secret-value-123456"}}, ensure_ascii=False)
    personal, rev = skill_storage.create_skill(
        session, owner_user_id=author.id, name="带密上传", files=leak)
    with pytest.raises(ScreeningRejected):
        service.upload_from_revision(
            session, actor_user_id=author.id, skill_id=personal.id,
            revision_id=rev.id, display_version="9.9.9", confirm_share=True,
            name=f"带密技能-{uuid.uuid4().hex[:6]}")
