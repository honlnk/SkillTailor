"""P08-01 共享仓库存储测试（真实 MySQL）。

- 表结构：四张表关键约束（共享名全局唯一、版本号技能内唯一、状态
  CHECK、外键含 skills.source_repository_version_id / runs.installed_version_id
  的 P08 兑现）；
- 不可变版本：create_version 只插入、version_no 递增、内容哈希与个人修订
  同一算法、文件副本独立可读；
- 推荐指针：只能指向该技能的已发布版本，跨技能/未发布拒绝；
- 分开保存：删除来源个人技能不删共享版本（来源置空）、删除安装副本不删
  安装记录（skill_id 置空）、安装事实行固定内容哈希；
- 上传包与个人修订同一文件集校验（白名单/必选文件/契约校验）。
"""

from __future__ import annotations

import json
import uuid

import pytest
from sqlalchemy import delete, text

from app.infrastructure.db import get_session_factory
from app.infrastructure.errors import ConflictError
from app.modules.identity import service as identity_service
from app.modules.repository import models, storage
from app.modules.skills import models as skill_models
from app.modules.skills import storage as skill_storage
from app.modules.skills.storage import SkillFileRejected


def _workflow(**overrides) -> dict:
    workflow = {
        "schema_version": "1.0",
        "id": "repo-order-look",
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
    workflow.update(overrides)
    return workflow


def _files(**overrides) -> dict[str, str]:
    files = {
        "SKILL.md": "# 仓库订单查询\n按订单号查询订单。",
        "workflow.json": json.dumps(_workflow(), ensure_ascii=False),
    }
    files.update(overrides)
    return files


@pytest.fixture()
def users():
    """两个真实用户：上传者与安装者。"""
    session = get_session_factory()()
    prefix = f"t-p801-{uuid.uuid4().hex[:8]}"
    uploader, _ = identity_service.create_user(
        session, actor_role="admin", username=f"{prefix}-up",
        password="t-P801-pw-abcdef-123456", display_name="P08-01 上传者")
    installer, _ = identity_service.create_user(
        session, actor_role="admin", username=f"{prefix}-in",
        password="t-P801-pw-abcdef-123456", display_name="P08-01 安装者")
    yield uploader.id, installer.id
    # 子行优先显式删除（不依赖级联）：推荐指针先置空——同语句级联删版本
    # 时 InnoDB 不跳过本语句中待删行的引用，会撞 fk_repo_skills_recommended；
    # 个人技能先删（source_repository_version_id 引用仓库版本）
    session.execute(models.RepositorySkill.__table__.update().values(
        recommended_version_id=None))
    session.execute(delete(models.Installation))
    session.execute(delete(skill_models.Skill).where(
        skill_models.Skill.owner_user_id.in_([uploader.id, installer.id])))
    for table in (models.RepositoryFile, models.RepositoryVersion,
                  models.RepositorySkill):
        session.execute(delete(table))
    for user in (uploader.id, installer.id):
        session.execute(
            delete(identity_service.models.User).where(
                identity_service.models.User.id == user))
    session.commit()
    session.close()


def _session():
    return get_session_factory()()


# ---------------------------------------------------------------- 表结构


def test_repository_tables_structure():
    """迁移结构核对：约束与补上的两个外键逐项存在。"""
    session = _session()
    try:
        skills_ddl = session.execute(
            text("SHOW CREATE TABLE repository_skills")).one()[-1]
        assert "uq_repository_skills_name" in skills_ddl
        assert "fk_repo_skills_recommended" in skills_ddl

        versions_ddl = session.execute(
            text("SHOW CREATE TABLE repository_versions")).one()[-1]
        assert "uq_repository_versions_no" in versions_ddl
        assert "ck_repository_versions_status" in versions_ddl
        assert "ON DELETE SET NULL" in versions_ddl  # source_revision_id 软化

        skills_ddl = session.execute(
            text("SHOW CREATE TABLE skills")).one()[-1]
        assert "fk_skills_source_repo_version" in skills_ddl
        runs_ddl = session.execute(
            text("SHOW CREATE TABLE runs")).one()[-1]
        assert "fk_runs_installed_version" in runs_ddl

        install_ddl = session.execute(
            text("SHOW CREATE TABLE installations")).one()[-1]
        assert "ck_installations_status" in install_ddl
        assert "fk_installations_skill" in install_ddl
        assert "ON DELETE SET NULL" in install_ddl  # 副本删除记录保留
    finally:
        session.close()


# ---------------------------------------------------------------- 存储语义


def test_create_skill_and_immutable_versions(users):
    uploader, _ = users
    session = _session()
    try:
        skill = storage.create_skill(
            session, name="仓库订单查询", uploaded_by=uploader,
            summary="按订单号查询订单")
        session.commit()
        assert skill.recommended_version_id is None  # 指针初始为空

        v1 = storage.create_version(
            session, skill=skill, files=_files(), uploaded_by=uploader,
            display_version="v1")
        v2 = storage.create_version(
            session, skill=skill, files=_files(**{
                "SKILL.md": "# 仓库订单查询\n按订单号查询订单（v2）。"}),
            uploaded_by=uploader, display_version="v2",
            source_revision_id=None)
        session.commit()
        assert v1.version_no == 1 and v1.status == "pending"  # 上传即待验证
        assert v2.version_no == 2 and v2.file_count == 2

        # 内容哈希与个人修订同一算法：同一文件集在两侧得到同一哈希
        info = skill_storage.validate_file_set(_files())
        assert v1.content_hash == info.content_hash

        # 文件副本独立保存且可读
        files = storage.version_files(session, v1.id)
        assert set(files) == {"SKILL.md", "workflow.json"}
        assert files["SKILL.md"].startswith("# 仓库订单查询")

        # 共享名全局唯一
        with pytest.raises(ConflictError):
            storage.create_skill(
                session, name="仓库订单查询", uploaded_by=uploader)
        session.rollback()
    finally:
        session.close()


def test_recommended_pointer_requires_published_own_version(users):
    uploader, _ = users
    session = _session()
    try:
        skill = storage.create_skill(
            session, name="指针校验技能", uploaded_by=uploader)
        other = storage.create_skill(
            session, name="另一技能", uploaded_by=uploader)
        v1 = storage.create_version(
            session, skill=skill, files=_files(), uploaded_by=uploader)
        other_v = storage.create_version(
            session, skill=other, files=_files(), uploaded_by=uploader)
        session.commit()

        # 未发布不能推荐
        with pytest.raises(ConflictError):
            storage.set_recommended_version(
                session, skill_id=skill.id, version_id=v1.id)
        session.rollback()
        # 跨技能不能推荐
        with pytest.raises(ConflictError):
            storage.set_recommended_version(
                session, skill_id=skill.id, version_id=other_v.id)
        session.rollback()

        v1.status = "published"
        session.commit()
        skill = storage.set_recommended_version(
            session, skill_id=skill.id, version_id=v1.id)
        session.commit()
        assert skill.recommended_version_id == v1.id
    finally:
        session.close()


def test_installation_records_and_separation(users):
    uploader, installer = users
    session = _session()
    try:
        # 来源个人修订（删除个人技能后共享版本须独立保留）
        personal, rev1 = skill_storage.create_skill(
            session, owner_user_id=uploader, name="个人源技能",
            files=_files())

        skill = storage.create_skill(
            session, name="安装分离技能", uploaded_by=uploader)
        version = storage.create_version(
            session, skill=skill, files=_files(**{
                "references/note.md": "安装说明"}), uploaded_by=uploader,
            source_revision_id=rev1.id)
        version.status = "published"
        session.commit()

        # 安装产生个人副本 + 事实行（固定内容哈希）
        copy, copy_rev = skill_storage.create_skill(
            session, owner_user_id=installer, name="安装副本",
            files=storage.version_files(session, version.id))
        copy.source_repository_version_id = version.id
        installation = storage.record_installation(
            session, user_id=installer, version=version, skill_id=copy.id)
        session.commit()
        assert installation.content_hash == version.content_hash
        assert installation.status == "installed"

        # 删除来源个人技能：共享版本保留、来源置空
        session.execute(delete(skill_models.SkillFile).where(
            skill_models.SkillFile.revision_id == rev1.id))
        session.execute(delete(skill_models.SkillRevision).where(
            skill_models.SkillRevision.id == rev1.id))
        session.execute(delete(skill_models.Skill).where(
            skill_models.Skill.id == personal.id))
        session.commit()
        session.expire_all()  # expire_on_commit=False：清身份映射里的旧属性
        fresh = storage.get_version(session, version.id)
        assert fresh.source_revision_id is None
        assert fresh.status == "published"  # 内容与状态不受影响
        assert storage.version_files(session, version.id)[
            "references/note.md"] == "安装说明"

        # 删除安装副本：安装记录保留、skill_id 置空、状态可标记 removed
        session.execute(delete(skill_models.SkillFile).where(
            skill_models.SkillFile.revision_id == copy_rev.id))
        session.execute(delete(skill_models.SkillRevision).where(
            skill_models.SkillRevision.id == copy_rev.id))
        session.execute(delete(skill_models.Skill).where(
            skill_models.Skill.id == copy.id))
        session.commit()
        session.expire_all()
        removed = storage.mark_installation_removed(
            session, installation.id)
        session.commit()
        assert removed.status == "removed"
        assert removed.skill_id is None
        assert removed.content_hash == version.content_hash  # 历史哈希不变
        # 幂等
        assert storage.mark_installation_removed(
            session, installation.id).status == "removed"
    finally:
        session.close()


def test_upload_reuses_personal_file_set_validation(users):
    uploader, _ = users
    session = _session()
    try:
        skill = storage.create_skill(
            session, name="校验复用技能", uploaded_by=uploader)
        # 白名单外路径：与个人修订同一拒绝
        with pytest.raises(SkillFileRejected):
            storage.create_version(
                session, skill=skill,
                files=_files(**{"secrets.env": "AKIAxxxx"}, ),
                uploaded_by=uploader)
        session.rollback()
        # 缺必选文件
        with pytest.raises(SkillFileRejected):
            storage.create_version(
                session, skill=skill, files={"SKILL.md": "# 只有说明"},
                uploaded_by=uploader)
        session.rollback()
        # workflow.json 未过真实契约校验（引用未声明依赖的工具）
        with pytest.raises(SkillFileRejected):
            storage.create_version(
                session, skill=skill,
                files=_files(**{"workflow.json": json.dumps(
                    _workflow(dependencies=[]), ensure_ascii=False)}),
                uploaded_by=uploader)
        session.rollback()
        # 均未产生版本行
        assert storage.list_versions(session, skill.id) == []
    finally:
        session.close()
