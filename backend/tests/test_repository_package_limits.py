"""P08-04 包入口限定测试（真实 MySQL）。

平台选择"仅从个人修订上传"，不支持归档导入——本文件固化这一决定：
- 全应用无任何文件/归档上传端点（无 multipart 表单路由），仓库写入口
  唯一：POST /api/user/repository/upload（JSON，内容取自库内修订文件行）；
- 最终包内容在仓库侧再次全量校验（与个人修订同一 validate_file_set）：
  路径穿越/绝对路径/反斜杠/盘符、单文件超限、文件数超限、总字节超限
  一律拒绝且不落版本行——库内文件本就不落磁盘，符号链接无从产生，
  穿越形态在路径规范化时即拒（P06-06 规则，此处锁最终包闸门）；
- 纵深防御：穿越路径在个人修订创建侧即被拒，根本成不了可上传的修订。
"""

from __future__ import annotations

import json
import uuid

import pytest
from fastapi import UploadFile
from sqlalchemy import delete, select

from app.infrastructure.db import get_session_factory
from app.main import create_app
from app.modules.identity import models as identity_models
from app.modules.identity import service as identity_service
from app.modules.repository import models, storage
from app.modules.skills import storage as skill_storage
from app.modules.skills import models as skill_models
from app.modules.skills.storage import SkillFileRejected


def _files() -> dict[str, str]:
    return {
        "SKILL.md": "# 包入口限定技能\n按订单号查询订单。",
        "workflow.json": json.dumps({
            "schema_version": "1.0",
            "id": "pkg-limit-look",
            "inputs_schema": {
                "type": "object",
                "properties": {
                    "order_id": {"type": "integer", "minimum": 1}},
                "required": ["order_id"],
            },
            "dependencies": [
                {"tool": "query_database", "contract_version": "1"}],
            "entry": "lookup",
            "nodes": [
                {"id": "lookup", "type": "tool", "tool": "query_database",
                 "arguments": {"datasource": "demo-business",
                               "resource": "orders",
                               "filters": [{"field": "id", "op": "eq",
                                            "value": {"ref":
                                            "inputs#/order_id"}}],
                               "limit": 1},
                 "next": "done"},
                {"id": "done", "type": "output",
                 "value": {"order": {"ref": "steps.lookup#/data/0"}}},
            ],
        }, ensure_ascii=False),
    }


@pytest.fixture()
def owner():
    session = get_session_factory()()
    user, _ = identity_service.create_user(
        session, actor_role="admin", username=f"t-p804-{uuid.uuid4().hex[:8]}",
        password="t-P804-pw-abcdef-123456", display_name="P08-04 所有者")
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


# ---------------------------------------------------------------- 入口唯一


def _takes_file(dependant) -> bool:
    """该依赖（含子依赖）是否声明了文件/表单上传参数。"""
    buckets = (dependant.body_params, dependant.query_params,
               dependant.header_params, dependant.cookie_params,
               dependant.path_params)
    for param in (p for bucket in buckets for p in bucket):
        annotation = getattr(param, "annotation", None)
        if (isinstance(annotation, type)
                and issubclass(annotation, UploadFile)):
            return True
        if param.field_info.__class__.__name__ == "File":
            return True
    return any(_takes_file(sub) for sub in dependant.dependencies)


def test_no_archive_import_surface():
    """全应用无 multipart 文件上传路由；仓库内容写入口只有 JSON 的
    POST /repository/upload——归档导入（zip/tar 解包）不存在。安装/状态
    等动作型 POST 不携带文件，内容仍来自已入库的版本行。"""
    app = create_app(process="api")
    upload_routes = []
    repository_posts = set()
    for route in app.routes:
        path = getattr(route, "path", "")
        dependant = getattr(route, "dependant", None)
        if dependant is None:
            continue
        if _takes_file(dependant):
            upload_routes.append(path)
        if "repository" in path:
            methods = getattr(route, "methods", set())
            assert methods <= {"GET", "POST", "DELETE"}
            if "POST" in methods:
                repository_posts.add(path)
    assert upload_routes == []
    # 仓库 POST 只有 JSON 上传与无请求体动作（安装/升级/状态/推荐指针）
    assert repository_posts == {
        "/api/user/repository/upload",
        "/api/user/repository/versions/{version_id}/install",
        "/api/user/repository/versions/{version_id}/upgrade",
        "/api/admin/repository/versions/{version_id}/status",
        "/api/admin/repository/skills/{skill_id}/recommended",
    }


# ---------------------------------------------------------------- 最终包闸门


def test_final_package_rejects_traversal_shape_and_limits(owner):
    session = get_session_factory()()
    try:
        skill = storage.create_skill(
            session, name="包闸门技能", uploaded_by=owner)
        for label, files in [
            ("目录穿越", _files() | {"../evil.md": "x"}),
            ("绝对路径", _files() | {"/etc/passwd": "x"}),
            ("反斜杠", _files() | {"references\\x.md": "x"}),
            ("盘符", _files() | {"C:/x.md": "x"}),
            ("单文件超限", _files() | {
                "SKILL.md": "# 大说明\n" + "x" * (64 * 1024)}),
            ("文件数超限", _files() | {
                f"references/r{i}.md": "规则" for i in range(9)}),
        ]:
            with pytest.raises(SkillFileRejected):
                storage.create_version(
                    session, skill=skill, files=files, uploaded_by=owner)
            session.rollback()
        assert storage.list_versions(session, skill.id) == []
    finally:
        session.close()


# ---------------------------------------------------------------- 纵深防御


def test_personal_side_rejects_traversal_before_upload(owner):
    """穿越路径在创建个人技能时即被拒——不可能成为可上传的修订。"""
    session = get_session_factory()()
    try:
        with pytest.raises(SkillFileRejected):
            skill_storage.create_skill(
                session, owner_user_id=owner, name="穿越源技能",
                files=_files() | {"../escape.md": "x"})
        session.rollback()
        mine = session.execute(select(skill_models.Skill.id).where(
            skill_models.Skill.owner_user_id == owner)).scalars().all()
        assert mine == []
    finally:
        session.close()
