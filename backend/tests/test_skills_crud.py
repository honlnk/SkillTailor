"""P06-07 技能 CRUD/草稿/启停/删除测试（真实 MySQL）。

- 草稿是技能行上的可变工作副本：可存不完整/未过图校验的文件集（仍受
  路径/类型/数量/大小限制），不产生修订行、不动指针；从草稿正式保存必过
  完整校验并清空草稿；无草稿保存报错；discard 幂等；
- 列表与修订历史：归属过滤、更新时间倒序、草稿标记、当前修订摘要；
- 改名：同所有者唯一、跨所有者不冲突；启停幂等；删除级联清理修订/文件/
  草稿，且不触碰他人技能与（未来的）共享版本；
- 归属：所有写操作拒绝他人。
"""

from __future__ import annotations

import json
import uuid

import pytest
from sqlalchemy import delete, func, select

from app.infrastructure.db import get_session_factory
from app.infrastructure.errors import ConflictError, NotFoundError, PermissionDeniedError
from app.modules.identity import service as identity_service
from app.modules.skills import crud, models, storage


def _workflow() -> dict:
    return {
        "schema_version": "1.0",
        "id": "order-look",
        "inputs_schema": {
            "type": "object",
            "properties": {"order_id": {"type": "integer", "minimum": 1}},
            "required": ["order_id"],
            "additionalProperties": False,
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


def _files() -> dict[str, str]:
    return {
        "SKILL.md": "# 订单查询\n按订单号查询订单。",
        "workflow.json": json.dumps(_workflow(), ensure_ascii=False),
    }


@pytest.fixture()
def users():
    session = get_session_factory()()
    prefix = f"t-p607-{uuid.uuid4().hex[:8]}"
    owner, _ = identity_service.create_user(
        session, actor_role="admin", username=f"{prefix}-owner",
        password="t-P607-pw-abcdef-123456", display_name="P06-07 所有者")
    other, _ = identity_service.create_user(
        session, actor_role="admin", username=f"{prefix}-other",
        password="t-P607-pw-abcdef-123456", display_name="P06-07 他人")
    yield owner.id, other.id
    for table in (models.SkillFile, models.SkillRevision, models.Skill):
        session.execute(delete(table))
    for user in (owner.id, other.id):
        session.execute(
            delete(identity_service.models.User).where(
                identity_service.models.User.id == user))
    session.commit()
    session.close()


def _session():
    return get_session_factory()()


# ---------------------------------------------------------------- 草稿


def test_draft_lifecycle(users):
    owner, _ = users
    session = _session()
    try:
        skill, _ = storage.create_skill(session, owner_user_id=owner,
                                        name="草稿技能", files=_files())
        session.commit()

        # 草稿允许不完整文件集（只有 SKILL.md），且不产生修订行
        crud.save_draft(session, actor_user_id=owner, skill_id=skill.id,
                        files={"SKILL.md": "# 改到一半"})
        session.commit()
        assert crud.get_draft(session, actor_user_id=owner,
                              skill_id=skill.id) == {"SKILL.md": "# 改到一半"}
        count = session.execute(
            select(func.count(models.SkillRevision.id)).where(
                models.SkillRevision.skill_id == skill.id)).scalar_one()
        assert count == 1  # 仍是创建时的修订

        # 草稿仍受路径/数量/大小限制
        with pytest.raises(storage.SkillFileRejected):
            crud.save_draft(session, actor_user_id=owner, skill_id=skill.id,
                            files={"run.py": "x"})
        session.rollback()
        with pytest.raises(storage.SkillFileRejected):
            crud.save_draft(session, actor_user_id=owner, skill_id=skill.id,
                            files={"SKILL.md": "y" * (64 * 1024 + 1)})
        session.rollback()

        # 从草稿正式保存：完整文件集 + 全图校验，成功后草稿清空、指针移动
        with pytest.raises(storage.SkillFileRejected):
            crud.save_revision_from_draft(session, actor_user_id=owner,
                                          skill_id=skill.id)  # 草稿缺 workflow.json
        session.rollback()
        crud.save_draft(session, actor_user_id=owner, skill_id=skill.id,
                        files={**_files(), "references/r.md": "参考"})
        revision = crud.save_revision_from_draft(session, actor_user_id=owner,
                                                 skill_id=skill.id,
                                                 display_version="v2")
        session.commit()
        assert revision.revision_no == 2
        assert crud.get_draft(session, actor_user_id=owner,
                              skill_id=skill.id) is None
        assert skill.current_revision_id == revision.id

        # 无草稿时正式保存报错；discard 幂等
        with pytest.raises(NotFoundError):
            crud.save_revision_from_draft(session, actor_user_id=owner,
                                          skill_id=skill.id)
        session.rollback()
        crud.discard_draft(session, actor_user_id=owner, skill_id=skill.id)
        crud.discard_draft(session, actor_user_id=owner, skill_id=skill.id)
        session.commit()
    finally:
        session.close()


# ---------------------------------------------------------------- 列表与历史


def test_list_skills_and_revisions(users):
    owner, other = users
    session = _session()
    try:
        skill_a, rev = storage.create_skill(session, owner_user_id=owner,
                                            name="技能A", files=_files())
        skill_b, _ = storage.create_skill(session, owner_user_id=owner,
                                          name="技能B", files=_files(),
                                          display_version="b1")
        crud.save_draft(session, actor_user_id=owner, skill_id=skill_b.id,
                        files={"SKILL.md": "草"})
        # 他人技能不出现在本人清单；他人也看不到本人技能
        assert {s["name"] for s in crud.list_skills(session, actor_user_id=owner)} >= {"技能A", "技能B"}
        assert crud.list_skills(session, actor_user_id=other) == []
        listed = {s["skill_id"]: s for s in crud.list_skills(session, actor_user_id=owner)}
        assert listed[skill_a.id]["current_revision_no"] == 1
        assert listed[skill_a.id]["has_draft"] is False
        assert listed[skill_b.id]["has_draft"] is True
        assert listed[skill_b.id]["display_version"] == "b1"

        history = crud.list_revisions(session, actor_user_id=owner,
                                      skill_id=skill_a.id)
        assert [r["revision_no"] for r in history] == [1]
        assert history[0]["is_current"] is True and history[0]["file_count"] == 2
        with pytest.raises(PermissionDeniedError):
            crud.list_revisions(session, actor_user_id=other,
                                skill_id=skill_a.id)
        assert rev.id
    finally:
        session.close()


# ---------------------------------------------------------------- 改名 / 启停 / 删除


def test_rename_status_delete(users):
    owner, other = users
    session = _session()
    try:
        skill, _ = storage.create_skill(session, owner_user_id=owner,
                                        name="原名", files=_files())
        other_skill, _ = storage.create_skill(session, owner_user_id=owner,
                                              name="占用名", files=_files())
        session.commit()

        crud.rename_skill(session, actor_user_id=owner, skill_id=skill.id,
                          name="新名")
        session.commit()
        assert skill.name == "新名"
        with pytest.raises(ConflictError):  # 与本人其他技能重名
            crud.rename_skill(session, actor_user_id=owner, skill_id=skill.id,
                              name="占用名")
        session.rollback()

        assert crud.set_skill_status(session, actor_user_id=owner,
                                     skill_id=skill.id, status="disabled") == "disabled"
        assert crud.set_skill_status(session, actor_user_id=owner,
                                     skill_id=skill.id, status="disabled") == "disabled"  # 幂等
        session.commit()
        with pytest.raises(storage.SkillFileRejected):
            crud.set_skill_status(session, actor_user_id=owner,
                                  skill_id=skill.id, status="paused")
        session.rollback()
        with pytest.raises(PermissionDeniedError):  # 他人不得启停/改名/删除
            crud.set_skill_status(session, actor_user_id=other,
                                  skill_id=skill.id, status="enabled")
        session.rollback()
        with pytest.raises(PermissionDeniedError):
            crud.rename_skill(session, actor_user_id=other, skill_id=skill.id,
                              name="偷改")
        session.rollback()
        with pytest.raises(PermissionDeniedError):
            crud.delete_skill(session, actor_user_id=other, skill_id=skill.id)
        session.rollback()

        # 删除：级联修订/文件/草稿；他人技能不受影响
        crud.save_draft(session, actor_user_id=owner, skill_id=skill.id,
                        files={"SKILL.md": "待删"})
        session.commit()
        revisions = session.execute(
            select(models.SkillRevision.id).where(
                models.SkillRevision.skill_id == skill.id)).scalars().all()
        assert revisions
        crud.delete_skill(session, actor_user_id=owner, skill_id=skill.id)
        session.commit()
        assert session.execute(
            select(models.SkillRevision).where(
                models.SkillRevision.skill_id == skill.id)).scalar_one_or_none() is None
        assert session.execute(
            select(models.SkillFile).where(
                models.SkillFile.revision_id.in_(revisions))).first() is None
        assert session.get(models.Skill, skill.id) is None
        assert session.get(models.Skill, other_skill.id) is not None
        with pytest.raises(NotFoundError):  # 再删报不存在
            crud.delete_skill(session, actor_user_id=owner, skill_id=skill.id)
        session.rollback()
    finally:
        session.close()
