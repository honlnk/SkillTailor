"""P08-05 版本状态机测试（真实 MySQL）。

- 流转表：pending→published / pending→draft（必须记原因）/
  draft→pending / published→deprecated；其余一律拒绝——同状态重复、
  published 回退（已发布内容不原地覆盖，修改=上传新版本）、draft 直达
  published、deprecated 复活；
- status_note 追加不覆盖：退回原因、废弃原因按时间序累积；
- 推荐指针保护：废弃被推荐版本须先切换或清空指针（推荐始终指向明确
  已发布版本，A20）；
- 内容不可变：任何状态流转后内容哈希/文件行/版本号/版本标识不变；
  修改=新上传产生新 version_no，旧版本行原样保留。
"""

from __future__ import annotations

import json
import uuid

import pytest
from sqlalchemy import delete, select

from app.infrastructure.db import get_session_factory
from app.modules.identity import models as identity_models
from app.modules.identity import service as identity_service
from app.modules.repository import models, storage
from app.modules.repository.storage import RepositoryVersionRejected
from app.modules.skills import storage as skill_storage
from app.modules.skills import models as skill_models


def _wf(workflow_id: str) -> dict:
    return {
        "schema_version": "1.0",
        "id": workflow_id,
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


def _files(marker: str = "v1") -> dict[str, str]:
    return {
        "SKILL.md": f"# 状态机技能\n按订单号查询订单（{marker}）。",
        "workflow.json": json.dumps(_wf("status-look"), ensure_ascii=False),
    }


@pytest.fixture()
def owner():
    session = get_session_factory()()
    user, _ = identity_service.create_user(
        session, actor_role="admin", username=f"t-p805-{uuid.uuid4().hex[:8]}",
        password="t-P805-pw-abcdef-123456", display_name="P08-05 上传者")
    session.commit()
    yield user.id
    session.rollback()
    session.execute(models.RepositorySkill.__table__.update().values(
        recommended_version_id=None))
    session.execute(delete(models.Installation))
    session.execute(delete(skill_models.Skill).where(
        skill_models.Skill.owner_user_id == user.id))
    for table in (models.RepositoryFile, models.RepositoryVersion,
                  models.RepositorySkill):
        session.execute(delete(table))
    session.execute(delete(identity_models.User).where(
        identity_models.User.id == user.id))
    session.commit()
    session.close()


def _skill_with_versions(session, owner, count=2):
    skill = storage.create_skill(
        session, name=f"状态机技能-{uuid.uuid4().hex[:6]}", uploaded_by=owner)
    versions = [
        storage.create_version(
            session, skill=skill, files=_files(f"v{i}"), uploaded_by=owner,
            display_version=f"{i}.0.0")
        for i in range(1, count + 1)]
    session.commit()
    return skill, versions


# ---------------------------------------------------------------- 流转表


def test_transition_table(owner):
    session = get_session_factory()()
    try:
        skill, (v1, v2) = _skill_with_versions(session, owner)

        # 退回草稿必须记原因
        with pytest.raises(RepositoryVersionRejected):
            storage.set_version_status(
                session, version_id=v1.id, to_status="draft")
        session.rollback()

        # pending → draft（记原因）→ pending → published；同状态重复拒绝
        storage.set_version_status(
            session, version_id=v1.id, to_status="draft",
            note="示例引用疑似客户数据，请改用合成样例")
        session.commit()
        assert v1.status == "draft"
        assert "疑似客户数据" in v1.status_note

        with pytest.raises(RepositoryVersionRejected):
            storage.set_version_status(
                session, version_id=v1.id, to_status="draft")  # draft→draft
        session.rollback()

        storage.set_version_status(
            session, version_id=v1.id, to_status="pending",
            note="已替换为合成样例，重新提交")
        session.commit()
        storage.set_version_status(
            session, version_id=v1.id, to_status="published")
        session.commit()
        assert v1.status == "published"

        with pytest.raises(RepositoryVersionRejected):
            storage.set_version_status(  # published→published
                session, version_id=v1.id, to_status="published")
        session.rollback()

        # published 不回退：改内容=上传新版本；draft 不能直达 published
        with pytest.raises(RepositoryVersionRejected):
            storage.set_version_status(
                session, version_id=v1.id, to_status="draft")
        session.rollback()
        with pytest.raises(RepositoryVersionRejected):
            storage.set_version_status(
                session, version_id=v1.id, to_status="pending")
        session.rollback()
        # draft 不能直达 published：先把 v2 退回草稿再试
        storage.set_version_status(
            session, version_id=v2.id, to_status="draft", note="复核中退回")
        session.commit()
        with pytest.raises(RepositoryVersionRejected):
            storage.set_version_status(  # draft→published
                session, version_id=v2.id, to_status="published")
        session.rollback()

        # 未知状态拒绝
        with pytest.raises(RepositoryVersionRejected):
            storage.set_version_status(
                session, version_id=v2.id, to_status="archived")
        session.rollback()
    finally:
        session.close()


def test_status_note_accumulates(owner):
    session = get_session_factory()()
    try:
        skill, (v1,) = _skill_with_versions(session, owner, count=1)
        storage.set_version_status(
            session, version_id=v1.id, to_status="draft", note="第一次原因")
        storage.set_version_status(
            session, version_id=v1.id, to_status="pending", note="重新提交")
        storage.set_version_status(
            session, version_id=v1.id, to_status="published")
        storage.set_version_status(
            session, version_id=v1.id, to_status="deprecated", note="v2 接替")
        session.commit()
        note = v1.status_note
        assert "[draft] 第一次原因" in note
        assert "[pending] 重新提交" in note
        assert "[published]" in note
        assert "[deprecated] v2 接替" in note
        assert note.index("draft") < note.index("deprecated")  # 按时间追加
    finally:
        session.close()


# ---------------------------------------------------------------- 指针保护


def test_deprecating_recommended_requires_pointer_move(owner):
    session = get_session_factory()()
    try:
        skill, (v1, v2) = _skill_with_versions(session, owner)
        for v in (v1, v2):
            storage.set_version_status(
                session, version_id=v.id, to_status="published")
        storage.set_recommended_version(
            session, skill_id=skill.id, version_id=v1.id)
        session.commit()

        # 废弃被推荐版本：拒绝（推荐必须始终指向明确已发布版本）
        with pytest.raises(RepositoryVersionRejected) as exc:
            storage.set_version_status(
                session, version_id=v1.id, to_status="deprecated")
        assert "推荐" in str(exc.value)
        session.rollback()

        # 切换指针到 v2 后可废弃 v1；清空指针同样可
        storage.set_recommended_version(
            session, skill_id=skill.id, version_id=v2.id)
        storage.set_version_status(
            session, version_id=v1.id, to_status="deprecated", note="旧版下线")
        session.commit()
        assert v1.status == "deprecated"

        storage.set_recommended_version(
            session, skill_id=skill.id, version_id=v2.id)
        storage.clear_recommended_version(session, skill_id=skill.id)
        session.commit()
        assert skill.recommended_version_id is None
        storage.set_version_status(  # 指针已清空，可废弃
            session, version_id=v2.id, to_status="deprecated")
        session.commit()
    finally:
        session.close()


# ---------------------------------------------------------------- 内容不可变


def test_transitions_never_touch_content(owner):
    session = get_session_factory()()
    try:
        skill, (v1,) = _skill_with_versions(session, owner, count=1)
        before = (v1.content_hash, v1.version_no, v1.display_version,
                  v1.file_count, v1.total_bytes, v1.source_revision_id,
                  v1.scan_flags)
        files_before = dict(storage.version_files(session, v1.id))

        storage.set_version_status(
            session, version_id=v1.id, to_status="draft", note="复核退回")
        storage.set_version_status(
            session, version_id=v1.id, to_status="pending")
        storage.set_version_status(
            session, version_id=v1.id, to_status="published")
        session.commit()

        assert (v1.content_hash, v1.version_no, v1.display_version,
                v1.file_count, v1.total_bytes, v1.source_revision_id,
                v1.scan_flags) == before
        assert storage.version_files(session, v1.id) == files_before

        # 修改=上传新版本：旧版本行原样、新行新号
        v2 = storage.create_version(
            session, skill=skill, files=_files("v2"), uploaded_by=owner,
            display_version="2.0.0")
        session.commit()
        assert v2.version_no == 2 and v2.content_hash != v1.content_hash
        assert v1.status == "published" and v1.content_hash == before[0]
    finally:
        session.close()
