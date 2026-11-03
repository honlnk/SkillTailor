"""P06-05/P06-06 技能存储与受限读取测试（真实 MySQL）。

- 存储模型：skills/skill_revisions/skill_files；修订不可变（只插入）、
  当前修订是指针、文件按修订+路径唯一、内容哈希稳定；
- 路径边界：绝对路径、Windows 盘符、反斜杠、.. 穿越、白名单外扩展、
  深层嵌套、控制字符一律拒绝；读取侧白名单外与不存在同样"不存在"；
- 限制：必选文件、单文件大小、references 数量、总数与总字节；
- 统一校验：保存时经真实工具契约跑 validate_workflow，结构错误带
  错误码/节点/配置路径返回（P06-04 契约）；
- 归属：他人技能读取/保存被拒；未知技能 404。
"""

from __future__ import annotations

import json
import uuid

import pytest
from sqlalchemy import delete, select

from app.infrastructure.db import get_session_factory
from app.infrastructure.errors import ConflictError, NotFoundError, PermissionDeniedError
from app.modules.identity import service as identity_service
from app.modules.skills import models
from app.modules.skills import storage


def _workflow(**overrides) -> dict:
    workflow = {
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
            {
                "id": "lookup", "type": "tool", "tool": "query_database",
                "arguments": {
                    "datasource": "demo-business", "resource": "orders",
                    "filters": [{"field": "id", "op": "eq",
                                 "value": {"ref": "inputs#/order_id"}}],
                    "limit": 1},
                "next": "done",
            },
            {"id": "done", "type": "output",
             "value": {"order": {"ref": "steps.lookup#/data/0"}}},
        ],
    }
    workflow.update(overrides)
    return workflow


def _files(**overrides) -> dict[str, str]:
    files = {
        "SKILL.md": "# 订单查询\n按订单号查询订单。",
        "workflow.json": json.dumps(_workflow(), ensure_ascii=False),
    }
    files.update(overrides)
    return files


@pytest.fixture()
def users():
    """两个真实用户（归属对照）。"""
    session = get_session_factory()()
    prefix = f"t-p506-{uuid.uuid4().hex[:8]}"
    owner, _ = identity_service.create_user(
        session, actor_role="admin", username=f"{prefix}-owner",
        password="t-P605-pw-abcdef-123456", display_name="P06-05 所有者")
    other, _ = identity_service.create_user(
        session, actor_role="admin", username=f"{prefix}-other",
        password="t-P605-pw-abcdef-123456", display_name="P06-05 他人")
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


# ---------------------------------------------------------------- 存储与不可变性


def test_create_and_revise_immutable(users):
    owner, _ = users
    session = _session()
    try:
        skill, rev1 = storage.create_skill(
            session, owner_user_id=owner, name="订单查询",
            files=_files(**{"references/rules.md": "说明一",
                            "references/codes.txt": "状态码"}))
        session.commit()
        assert rev1.revision_no == 1 and rev1.file_count == 4
        assert skill.current_revision_id == rev1.id
        assert rev1.protocol_version == "1.0" and rev1.workflow_id == "order-look"

        rev2 = storage.save_revision(
            session, actor_user_id=owner, skill_id=skill.id,
            files=_files(**{"references/rules.md": "说明二（更新）"}),
            display_version="v2")
        session.commit()
        assert rev2.revision_no == 2 and skill.current_revision_id == rev2.id

        # 旧修订文件行原样保留（不可变），内容哈希不同
        old = session.execute(
            select(models.SkillFile.content).where(
                models.SkillFile.revision_id == rev1.id,
                models.SkillFile.path == "references/rules.md")).scalar_one()
        assert old == "说明一"
        assert rev1.content_hash != rev2.content_hash

        # 相同内容再次保存：哈希一致（幂等信号），但仍产生新修订号
        rev3 = storage.save_revision(
            session, actor_user_id=owner, skill_id=skill.id,
            files=_files(**{"references/rules.md": "说明二（更新）"}))
        session.commit()
        assert rev3.revision_no == 3 and rev3.content_hash == rev2.content_hash
    finally:
        session.close()


def test_duplicate_name_rejected(users):
    owner, _ = users
    session = _session()
    try:
        storage.create_skill(session, owner_user_id=owner, name="同名", files=_files())
        session.commit()
        with pytest.raises(ConflictError):
            storage.create_skill(session, owner_user_id=owner, name="同名",
                                 files=_files())
        session.rollback()
        # 不同所有者可同名
        _, other = users
        skill2, _ = storage.create_skill(session, owner_user_id=other,
                                         name="同名", files=_files())
        session.commit()
        assert skill2.id
    finally:
        session.close()


# ---------------------------------------------------------------- 路径边界


@pytest.mark.parametrize("path", [
    "/etc/passwd",                       # 绝对路径
    "C:/x/SKILL.md", "c:\\x",            # Windows 盘符
    "a\\b",                              # 反斜杠
    "../SKILL.md", "references/../SKILL.md", "references/../../x.md",
    "./SKILL.md", "references//a.md", "references/a/",  # 空/当前段
    "references/sub/a.md",               # 深层嵌套
    "references/a.md\x00", "references/\ta.md",         # 控制字符
    "run.py", "img.png", "references/a.json",           # 白名单外类型
    "references/.md", "references/-a.md",               # 引用名首字符非法
    "x" * 257,                           # 超长
])
def test_path_rejections(users, path):
    owner, _ = users
    session = _session()
    try:
        with pytest.raises(storage.SkillFileRejected):
            storage.create_skill(session, owner_user_id=owner, name="路径",
                                 files=_files(**{path: "x"}))
        session.rollback()
    finally:
        session.close()


def test_read_path_probe_returns_not_found(users):
    """读取侧白名单外与不存在同样返回不存在，不提供探测通道。"""
    owner, _ = users
    session = _session()
    try:
        skill, _ = storage.create_skill(
            session, owner_user_id=owner, name="读取探测", files=_files())
        session.commit()
        for path in ("../../etc/passwd", "run.py", "references/absent.md",
                     "SKILL.md2", ""):
            with pytest.raises(NotFoundError):
                storage.read_file(session, actor_user_id=owner,
                                  skill_id=skill.id, path=path)
    finally:
        session.close()


# ---------------------------------------------------------------- 文件集限制


def test_required_and_blank_rejections(users):
    owner, _ = users
    session = _session()
    try:
        files = _files()
        del files["SKILL.md"]
        with pytest.raises(storage.SkillFileRejected, match="SKILL.md"):
            storage.create_skill(session, owner_user_id=owner, name="缺说明",
                                 files=files)
        session.rollback()
        with pytest.raises(storage.SkillFileRejected, match="workflow.json"):
            storage.create_skill(
                session, owner_user_id=owner, name="缺流程",
                files={"SKILL.md": "# x"})
        session.rollback()
        with pytest.raises(storage.SkillFileRejected, match="空白"):
            storage.create_skill(
                session, owner_user_id=owner, name="空说明",
                files=_files(**{"SKILL.md": "  \n"}))
        session.rollback()
    finally:
        session.close()


def test_size_and_count_limits(users):
    owner, _ = users
    session = _session()
    try:
        with pytest.raises(storage.SkillFileRejected, match="单文件"):
            storage.create_skill(
                session, owner_user_id=owner, name="超限说明",
                files=_files(**{"SKILL.md": "x" * (64 * 1024 + 1)}))
        session.rollback()
        # references 数量上限 8
        files = _files(**{f"references/r{i}.md": f"r{i}" for i in range(9)})
        with pytest.raises(storage.SkillFileRejected, match="references"):
            storage.create_skill(session, owner_user_id=owner, name="引用过多",
                                 files=files)
        session.rollback()
        # 总大小上限（9 个接近上限的 references 同时超数量与总字节，用
        # 8 个 × 256KiB 检总字节；构造精确 2MiB+ 边界用 workflow 填充）
        big = "y" * (256 * 1024)
        files = _files(**{f"references/r{i}.md": big for i in range(8)})
        with pytest.raises(storage.SkillFileRejected, match="总大小"):
            storage.create_skill(session, owner_user_id=owner, name="总超限",
                                 files=files)
        session.rollback()
    finally:
        session.close()


def test_workflow_structure_rejections(users):
    owner, _ = users
    session = _session()
    try:
        cases = {
            "非 JSON": "{not json",
            "非对象": "[1, 2]",
            "缺版本": json.dumps({"id": "x"}),
            "非法 id": json.dumps({"schema_version": "1.0", "id": "9bad"}),
        }
        for name, content in cases.items():
            with pytest.raises(storage.SkillFileRejected):
                storage.create_skill(
                    session, owner_user_id=owner, name=f"结构-{name}",
                    files=_files(**{"workflow.json": content}))
            session.rollback()
        with pytest.raises(storage.SkillFileRejected, match="examples"):
            storage.create_skill(
                session, owner_user_id=owner, name="示例非 JSON",
                files=_files(**{"examples.json": "{oops"}))
        session.rollback()
    finally:
        session.close()


def test_graph_validation_wired_with_real_contract(users):
    """保存时统一校验：结构/图错误带错误码与配置路径；真实契约限制资源名。"""
    owner, _ = users
    session = _session()
    try:
        # 断头路（tool.next 指向不存在节点）
        broken = _workflow()
        broken["nodes"][0]["next"] = "missing"
        with pytest.raises(storage.SkillFileRejected, match="target_missing"):
            storage.create_skill(
                session, owner_user_id=owner, name="断头",
                files=_files(**{"workflow.json": json.dumps(broken)}))
        session.rollback()
        # 真实契约：resource 不在目录可用项内
        bad_resource = _workflow()
        bad_resource["nodes"][0]["arguments"]["resource"] = "no_such_resource"
        with pytest.raises(storage.SkillFileRejected, match="schema_invalid"):
            storage.create_skill(
                session, owner_user_id=owner, name="坏资源",
                files=_files(**{"workflow.json": json.dumps(bad_resource)}))
        session.rollback()
        # 真实契约：datasource 非固定值
        bad_ds = _workflow()
        bad_ds["nodes"][0]["arguments"]["datasource"] = "other-source"
        with pytest.raises(storage.SkillFileRejected):
            storage.create_skill(
                session, owner_user_id=owner, name="坏数据源",
                files=_files(**{"workflow.json": json.dumps(bad_ds)}))
        session.rollback()
        # run_graph_checks=False 只做文件集/结构校验（供草稿场景，P06-07）
        skill, _ = storage.create_skill(
            session, owner_user_id=owner, name="草稿态",
            files=_files(**{"workflow.json": json.dumps(broken)}),
            run_graph_checks=False)
        session.commit()
        assert skill.id
    finally:
        session.close()


# ---------------------------------------------------------------- 归属与读取


def test_ownership_and_summary_read(users):
    owner, other = users
    session = _session()
    try:
        skill, rev = storage.create_skill(
            session, owner_user_id=owner, name="归属技能",
            files=_files(**{"references/guide.md": "参考"}))
        session.commit()

        with pytest.raises(PermissionDeniedError):
            storage.skill_summary(session, actor_user_id=other, skill_id=skill.id)
        with pytest.raises(PermissionDeniedError):
            storage.read_file(session, actor_user_id=other, skill_id=skill.id,
                              path="SKILL.md")
        with pytest.raises(PermissionDeniedError):
            storage.save_revision(session, actor_user_id=other, skill_id=skill.id,
                                  files=_files())
        session.rollback()
        with pytest.raises(NotFoundError):
            storage.skill_summary(session, actor_user_id=owner,
                                  skill_id="nonexistent")
        with pytest.raises(NotFoundError):
            storage.skill_summary(session, actor_user_id=owner,
                                  skill_id=skill.id, revision_id="nonexistent")

        summary = storage.skill_summary(session, actor_user_id=owner,
                                        skill_id=skill.id)
        assert summary["name"] == "归属技能" and summary["revision_no"] == 1
        assert sorted(f["path"] for f in summary["files"]) == [
            "SKILL.md", "references/guide.md", "workflow.json"]
        assert all("content" not in f for f in summary["files"])  # 摘要不含内容

        # 指定历史修订读取 + 按需 references
        assert storage.read_file(
            session, actor_user_id=owner, skill_id=skill.id,
            path="references/guide.md", revision_id=rev.id) == "参考"
        workflow = storage.read_workflow(session, actor_user_id=owner,
                                         skill_id=skill.id)
        assert workflow["entry"] == "lookup"
    finally:
        session.close()
