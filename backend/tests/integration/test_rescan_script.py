"""P18/F1 回归：复扫脚本 rescan_repository_packages 的行为（失败先行）。

覆盖：预演不写入；apply 合并 scan_flags（掩码）、撤销命中版本的推荐指针、
追加 rescan_block 审计、保留已安装副本；门禁在 apply 后真实生效（安装被拒）；
输出不回显完整密文；SKILLTAILOR_TEST_MODE 拒绝运行。

脚本以子进程运行、指向独立测试库（--allow-test-database 仅供本测试），
并从子进程环境中剥离 SKILLTAILOR_TEST_MODE（生产语义：测试模式禁止复扫）。
"""

from __future__ import annotations

import json
import os
import pathlib
import subprocess
import sys
import uuid

import pytest
from sqlalchemy import delete, select

from app.infrastructure.db import get_session_factory
from app.modules.identity import models as identity_models
from app.modules.identity import service as identity_service
from app.modules.repository import models, service, storage
from app.modules.skills import storage as skill_storage
from tests.fixtures import cleanup_repository, settle_password

PASSWORD = "t-P18r-pw-abcdef-123456"
SECRET = "super-secret-value-123456"

SCRIPT = pathlib.Path(__file__).resolve().parents[3] / \
    "scripts" / "rescan_repository_packages.py"


def _wf() -> dict:
    return {
        "schema_version": "1.0",
        "id": "rescan-01",
        "inputs_schema": {"type": "object", "properties": {}, "required": []},
        "dependencies": [{"tool": "query_database", "contract_version": "1"}],
        "entry": "done",
        "nodes": [{"id": "done", "type": "output", "value": {"ok": True}}],
    }


def _files() -> dict[str, str]:
    return {
        "SKILL.md": "# 复扫技能\n查询演示数据。",
        "workflow.json": json.dumps(_wf(), ensure_ascii=False),
        # 旧规则入库的形态：标准 JSON 带引号键 + 敏感值（上传时旧正则漏过）
        "examples.json": json.dumps(
            {"db": {"password": SECRET}}, ensure_ascii=False),
    }


def _test_db_url() -> str:
    return (f"mysql+pymysql://{os.environ['TEST_MYSQL_USER']}:"
            f"{os.environ['TEST_MYSQL_PASSWORD']}@{os.environ['TEST_MYSQL_HOST']}:"
            f"{os.environ['TEST_MYSQL_PORT']}/{os.environ['TEST_MYSQL_DATABASE']}"
            "?charset=utf8mb4")


def _run(*extra: str, with_test_mode: bool = False) -> subprocess.CompletedProcess:
    env = {k: v for k, v in os.environ.items() if k != "PYTEST_CURRENT_TEST"}
    if not with_test_mode:
        env.pop("SKILLTAILOR_TEST_MODE", None)
    backend = str(pathlib.Path(__file__).resolve().parents[2] / "backend")
    env["PYTHONPATH"] = backend + (os.pathsep + env["PYTHONPATH"]
                                   if env.get("PYTHONPATH") else "")
    return subprocess.run(
        [sys.executable, str(SCRIPT), "--database-url", _test_db_url(), *extra],
        capture_output=True, text=True, env=env, timeout=120)


@pytest.fixture()
def env():
    """一个「旧规则时期入库」的共享版本：含 JSON 凭据但 scan_flags 为空。

    经 storage.create_version 直接入库（绕过上传筛查），模拟规则收紧前
    的历史包；v1 发布并设为推荐，installer 已安装。
    """
    session = get_session_factory()()
    prefix = f"t-p18r-{uuid.uuid4().hex[:8]}"
    author, _ = identity_service.create_user(
        session, actor_role="admin", username=f"{prefix}-author",
        password=PASSWORD, display_name="P18 复扫 作者")
    installer, _ = identity_service.create_user(
        session, actor_role="admin", username=f"{prefix}-installer",
        password=PASSWORD, display_name="P18 复扫 安装者")
    settle_password(session, [author.id, installer.id])

    files = _files()
    repo_skill = storage.create_skill(
        session, name=f"复扫目标技能-{uuid.uuid4().hex[:6]}",
        uploaded_by=author.id, summary="复扫验证用")
    version = storage.create_version(
        session, skill=repo_skill, files=files, uploaded_by=author.id,
        display_version="1.0.0")
    storage.set_version_status(session, version_id=version.id,
                               to_status="published")
    storage.set_recommended_version(
        session, skill_id=repo_skill.id, version_id=version.id)
    session.commit()
    installed = service.install_version(
        session, actor_user_id=installer.id, version_id=version.id)
    session.commit()

    yield {
        "session": session, "author": author, "installer": installer,
        "skill": repo_skill, "version": version,
        "installed_skill_id": installed["skill_id"],
    }

    session.rollback()
    cleanup_repository(session, owner_id=author.id,
                       user_ids=[author.id, installer.id])
    for account in (author, installer):
        session.execute(delete(identity_models.AuthSession).where(
            identity_models.AuthSession.user_id == account.id))
        session.execute(delete(identity_models.UserCustomerScope).where(
            identity_models.UserCustomerScope.user_id == account.id))
        session.execute(delete(identity_models.User).where(
            identity_models.User.id == account.id))
    session.commit()
    session.close()


def test_test_mode_refused(env):
    result = _run("--allow-test-database", with_test_mode=True)
    assert result.returncode == 2
    assert "测试模式禁止复扫" in result.stderr


def test_dry_run_reports_without_writing(env):
    result = _run("--allow-test-database")
    assert result.returncode == 0, result.stderr
    assert "命中" in result.stdout
    assert SECRET not in result.stdout and SECRET not in result.stderr  # 不回显密文
    assert "…" in result.stdout  # 摘录已掩码

    session = env["session"]
    session.expire_all()
    version = session.get(models.RepositoryVersion, env["version"].id)
    assert not version.scan_flags  # 预演未写入
    skill = session.get(models.RepositorySkill, env["skill"].id)
    assert skill.recommended_version_id == version.id  # 推荐指针未动


def test_apply_blocks_and_audits(env):
    result = _run("--allow-test-database", "--apply")
    assert result.returncode == 0, result.stderr
    assert SECRET not in result.stdout and SECRET not in result.stderr
    assert "撤销推荐指针" in result.stdout

    session = env["session"]
    session.expire_all()
    version = session.get(models.RepositoryVersion, env["version"].id)
    flags = json.loads(version.scan_flags)
    assert any(f["kind"].startswith("JSON 敏感键") for f in flags)
    assert all(SECRET not in str(f.get("excerpt")) for f in flags)
    assert "rescan_block" in version.status_note  # 审计保留

    skill = session.get(models.RepositorySkill, env["skill"].id)
    assert skill.recommended_version_id is None  # 撤销推荐

    # 已安装副本保留 + 技能清单带风险提示（API 组合面：crud + repository 标注）
    from app.modules.skills import crud as skill_crud
    from app.modules.repository import service as repo_service
    listing = skill_crud.list_skills(session, actor_user_id=env["installer"].id)
    listing = repo_service.annotate_credential_risk(session, listing)
    entry = next(s for s in listing
                 if s["skill_id"] == env["installed_skill_id"])
    assert entry["repository_credential_risk"] is True

    # 门禁生效：新用户安装被拒
    session.expire_all()
    with pytest.raises(service.InstallRejected):
        service.install_version(
            session, actor_user_id=env["author"].id, version_id=version.id)


def test_apply_idempotent_on_rerun(env):
    assert _run("--allow-test-database", "--apply").returncode == 0
    first = _run("--allow-test-database", "--apply")
    assert first.returncode == 0, first.stderr
    assert "既有" in first.stdout  # 第二次命中计为既有，不重复追加
    session = env["session"]
    session.expire_all()
    version = session.get(models.RepositoryVersion, env["version"].id)
    assert version.status_note.count("rescan_block") == 1  # 审计不重复
