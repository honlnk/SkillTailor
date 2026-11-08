"""R3.2 离线回归：前置保存失败的结构化问题三暴露面等价，草稿不变。

只使用进程内 SQLite 与纯函数校验器；不读取应用配置、不连接业务数据库。
页面 HTTP 信封透传（errors.error_body）与端到端等价性归独立测试库集成套件
（test_user_skills_api F5/问题 8 节）；这里锁定服务层契约：保存路径拒绝携带
的问题数组与独立校验 validate_files_structured 完全一致。
"""

from __future__ import annotations

import json

import pytest
from sqlalchemy import MetaData, Text, create_engine, func, select
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.infrastructure.db import Base
from app.modules.agent.skill_tools import validate_files_structured
from app.modules.skills import crud, storage
from app.modules.skills import models as skill_models


def _workflow(**overrides) -> dict:
    wf = {
        "schema_version": "1.0", "id": "structured",
        "inputs_schema": {"type": "object"}, "dependencies": [],
        "entry": "main",
        "nodes": [{"id": "main", "type": "output", "value": {"ok": True}}],
    }
    wf.update(overrides)
    return wf


def _files(**overrides) -> dict[str, str]:
    files = {
        "SKILL.md": "# 结构化校验\n把输入原样返回。",
        "workflow.json": json.dumps(_workflow(), ensure_ascii=False),
    }
    files.update(overrides)
    return files


def test_illegal_workflow_json_rejection_carries_structured_issue():
    """非法 workflow.json 的保存拒绝必须带问题码/路径/原因/修正提示。"""
    files = _files(**{"workflow.json": "{ 不是合法 JSON"})
    with pytest.raises(storage.SkillFileRejected) as excinfo:
        storage.validate_file_set(files)
    issues = excinfo.value.issues
    assert issues, "保存拒绝必须携带结构化问题数组（与独立校验等价）"
    issue = issues[0]
    assert issue["code"] == "invalid_workflow_json"
    assert issue["config_path"] == "workflow.json"
    assert "不是合法 JSON" in issue["reason"]
    assert issue["fix_hint"]


def test_save_rejection_issues_equal_independent_validation():
    """保存拒绝的 issues 与独立校验逐项相等，且收集全部问题不快速失败。"""
    bad = _files(**{
        "references/../evil.txt": "穿越",
        "workflow.json": "{ 不是合法 JSON",
        "examples.json": "[",
    })
    with pytest.raises(storage.SkillFileRejected) as excinfo:
        storage.validate_file_set(bad)
    assert excinfo.value.issues == validate_files_structured(bad)
    assert {i["code"] for i in excinfo.value.issues} == {
        "file_rejected", "invalid_examples", "invalid_workflow_json"}


def test_missing_required_file_issues_equal_independent_validation():
    bad = {"workflow.json": json.dumps(_workflow(), ensure_ascii=False)}
    with pytest.raises(storage.SkillFileRejected) as excinfo:
        storage.validate_file_set(bad)
    independent = validate_files_structured(bad)
    assert excinfo.value.issues == independent
    assert [i["code"] for i in independent] == ["missing_required_file"]
    assert independent[0]["config_path"] == "SKILL.md"


def test_graph_issue_save_rejection_equals_independent_validation():
    """流程图问题既有等价性保留：问题码/路径/原因/提示与消息契约不变。"""
    wf = _workflow(entry="no_such_node")
    bad = _files(**{"workflow.json": json.dumps(wf, ensure_ascii=False)})
    with pytest.raises(storage.SkillFileRejected) as excinfo:
        storage.validate_file_set(bad)
    independent = validate_files_structured(bad)
    assert any(i["code"] == "entry_missing" for i in independent)
    assert excinfo.value.issues == independent
    entry = next(i for i in excinfo.value.issues if i["code"] == "entry_missing")
    assert entry["config_path"] == "entry" and entry["reason"] and entry["fix_hint"]
    assert "未通过程序校验" in str(excinfo.value)


def test_run_graph_checks_false_skips_graph_but_keeps_structured_file_issues():
    wf = _workflow(entry="no_such_node")
    info = storage.validate_file_set(
        _files(**{"workflow.json": json.dumps(wf, ensure_ascii=False)}),
        run_graph_checks=False)
    assert info.workflow_id == "structured"
    with pytest.raises(storage.SkillFileRejected) as excinfo:
        storage.validate_file_set(_files(**{"SKILL.md": ""}), run_graph_checks=False)
    assert [i["code"] for i in excinfo.value.issues] == ["blank_skill_md"]


@pytest.fixture()
def session(monkeypatch):
    """进程内独立库；全局会话工厂定向测试库（防 records 等回退应用配置）。"""
    engine = create_engine(
        "sqlite+pysqlite:///:memory:",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    # MEDIUMTEXT 为 MySQL 专有类型：离线夹具按列副本降为 TEXT 建表
    from app.modules.identity import models as identity_models

    metadata = MetaData()
    tables = [identity_models.User.__table__.to_metadata(metadata),
              skill_models.Skill.__table__.to_metadata(metadata),
              skill_models.SkillRevision.__table__.to_metadata(metadata)]
    files_table = skill_models.SkillFile.__table__.to_metadata(metadata)
    files_table.columns["content"].type = Text()
    tables.append(files_table)
    Base.metadata.create_all(engine, tables=tables)
    factory = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)
    from app.infrastructure import db as app_db

    monkeypatch.setattr(app_db, "_session_factory", factory)
    db_session = factory()
    try:
        yield db_session
    finally:
        db_session.close()
        engine.dispose()


def test_failed_save_keeps_draft_and_pointer(session):
    """前置校验失败：草稿与当前指针不变，不产生新修订（离线服务层锁定）。"""
    skill, _ = storage.create_skill(
        session, owner_user_id="owner", name="草稿不变", files=_files())
    session.commit()
    bad = _files(**{"workflow.json": "{ 不是合法 JSON"})
    crud.save_draft(session, actor_user_id="owner", skill_id=skill.id, files=bad)
    session.commit()
    pointer = skill.current_revision_id

    with pytest.raises(storage.SkillFileRejected) as excinfo:
        crud.save_revision_from_draft(
            session, actor_user_id="owner", skill_id=skill.id)
    assert excinfo.value.issues
    session.rollback()

    session.expire_all()
    fresh = session.get(skill_models.Skill, skill.id)
    assert fresh.current_revision_id == pointer
    assert fresh.draft_files is not None
    count = session.execute(
        select(func.count()).select_from(skill_models.SkillRevision)
        .where(skill_models.SkillRevision.skill_id == skill.id)).scalar_one()
    assert count == 1


def test_manage_tool_save_revision_result_carries_issues(session):
    """模型工具保存失败：结果回填与独立校验等价的 issues（草稿同样不变）。"""
    from app.modules.agent.skill_tools import make_manage_workflows_executor
    from app.modules.tools.authorization import ActorScope

    skill, _ = storage.create_skill(
        session, owner_user_id="owner", name="工具回填", files=_files())
    session.commit()
    crud.save_draft(
        session, actor_user_id="owner", skill_id=skill.id,
        files=_files(**{"workflow.json": "{ 不是合法 JSON"}))
    session.commit()

    executor = make_manage_workflows_executor(
        ActorScope(user="owner", customer_ids=frozenset()))
    result = json.loads(executor("manage_workflows", json.dumps({
        "action": "save_revision", "skill_id": skill.id})))
    independent = validate_files_structured(
        _files(**{"workflow.json": "{ 不是合法 JSON"}))
    assert result["error"] == "app_error"
    assert result["issues"] == independent
    assert crud.get_draft(
        session, actor_user_id="owner", skill_id=skill.id) is not None
