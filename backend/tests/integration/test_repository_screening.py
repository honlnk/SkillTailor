"""P08-03 上传包内容筛查测试（真实 MySQL）。

- 凭据阻断：私钥块/AKIA/sk- 模型 Key/ghp_ 令牌/带长值的密码赋值/Bearer/
  JWT/带凭据连接串——出现在任一允许文件（含 workflow.json 参数）都阻断
  上传（422），不产生版本行；错误反馈只含路径+类型+掩码摘录，不回显密文；
- 疑似业务数据标记：手机号/身份证号形态/长数字卡号/非合成域邮箱不阻断，
  随版本 scan_flags 落库（管理员人工复核的输入）；合成域邮箱与说明性
  文本（提到字段名而无值）不标记；
- 包来源限定：上传包文件路径 = 选定修订的允许文件路径（会话、执行日志、
  模型 Key 无进入通道——白名单外路径在个人修订侧即被拒）。
"""

from __future__ import annotations

import json
import uuid

import pytest
from sqlalchemy import delete, select

from app.infrastructure.db import get_session_factory
from app.modules.identity import models as identity_models
from app.modules.identity import service as identity_service
from app.modules.repository import models, screening, service, storage
from app.modules.repository.screening import ScreeningRejected
from app.modules.skills import storage as skill_storage
from app.modules.skills import models as skill_models


def _wf(**overrides) -> dict:
    workflow = {
        "schema_version": "1.0",
        "id": "screen-order-look",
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
    workflow.update(overrides)
    return workflow


def _files(**overrides) -> dict[str, str]:
    files = {
        "SKILL.md": "# 筛查技能\n按订单号查询订单。",
        "workflow.json": json.dumps(_wf(), ensure_ascii=False),
    }
    files.update(overrides)
    return files


@pytest.fixture()
def uploader():
    session = get_session_factory()()
    user, _ = identity_service.create_user(
        session, actor_role="admin", username=f"t-p803-{uuid.uuid4().hex[:8]}",
        password="t-P803-pw-abcdef-123456", display_name="P08-03 上传者")
    session.commit()
    yield user.id
    session.rollback()
    from tests.fixtures import cleanup_repository
    cleanup_repository(session, user.id)
    session.execute(delete(identity_models.User).where(
        identity_models.User.id == user.id))
    session.commit()
    session.close()


def _upload(session, user_id: str, files: dict[str, str],
            name: str | None = None):
    """建个人技能（修订 1）→ 显式上传该修订；返回共享版本或抛筛查异常。"""
    if not name:
        name = f"筛查共享技能-{uuid.uuid4().hex[:6]}"
    skill, revision = skill_storage.create_skill(
        session, owner_user_id=user_id, name=f"筛查源-{uuid.uuid4().hex[:6]}",
        files=files)
    return service.upload_from_revision(
        session, actor_user_id=user_id, skill_id=skill.id,
        revision_id=revision.id, display_version="1.0.0",
        confirm_share=True, name=name)


def _count_versions(session, uploader_id: str) -> int:
    """只数本用例上传者名下的共享版本——独立库是持久的，不能假设全表为空。"""
    return len(session.execute(
        select(models.RepositoryVersion.id).join(
            models.RepositorySkill,
            models.RepositorySkill.id
            == models.RepositoryVersion.repository_skill_id
        ).where(models.RepositorySkill.created_by == uploader_id)
    ).scalars().all())


# ---------------------------------------------------------------- 凭据阻断


@pytest.mark.parametrize("label,files", [
    ("私钥块", _files(**{
        "references/ops.md": "运维备用：\n-----BEGIN RSA PRIVATE KEY-----\nMIIB\n-----END RSA PRIVATE KEY-----"})),
    ("云访问密钥", _files(**{
        "examples.json": json.dumps(
            [{"note": "AKIAIOSFODNN7EXAMPLE"}], ensure_ascii=False)})),
    ("模型服务 Key", _files(**{
        "SKILL.md": "# 筛查技能\n按订单号查询订单。备用 Key sk-abc123def456ghi789jklmnop"})),
    ("托管令牌", _files(**{
        "SKILL.md": "# 筛查技能\n按订单号查询订单。ghp_16CharsPlusToken123456"})),
    ("密码赋值", _files(**{
        "references/conf.md": "password=Sup3rS3cretValue999"})),
    ("Bearer 头", _files(**{
        "examples.json": json.dumps(
            [{"header": "Authorization: Bearer abcdef1234567890abcdef"}],
            ensure_ascii=False)})),
    ("JWT", _files(**{
        "SKILL.md": "# 筛查技能\n按订单号查询订单。"
                    "eyJhbGciOiJIUzI1NiJ9.eyJzdWIiOiIxMjM0NTY3ODkwIn0.SflKxwRJSMeKKF2QT4fwpMeJf36POk6yJV"})),
    ("带凭据连接串", _files(**{
        "references/conf.md": "mysql://prod_reader:PWsup3rS3cret@10.0.0.8/skilltailor"})),
])
def test_credentials_blocked_before_any_row(uploader, label, files):
    session = get_session_factory()()
    try:
        with pytest.raises(ScreeningRejected) as exc:
            _upload(session, uploader, files)
        message = str(exc.value.message) + (exc.value.detail or "")
        assert "疑似凭据" in exc.value.message
        # 反馈不回显完整密文：掩码摘录只保留首尾少数字符
        for secret_fragment in ("MIIB", "AKIAIOSFODNN7EXAMPLE",
                                "sk-abc123def456ghi789jklmnop",
                                "Sup3rS3cretValue999", "PWsup3rS3cret",
                                "SflKxwRJSMeKKF2QT4fwpMeJf36POk6yJV"):
            assert secret_fragment not in message
        session.rollback()
        assert _count_versions(session, uploader) == 0
    finally:
        session.close()


def test_model_key_in_workflow_text_blocked(uploader):
    """模型 Key 藏在 workflow.json 自由文本（描述字段）里同样阻断——
    全文件同权扫描；而塞进参数名会在个人修订侧就被 schema 拒绝。"""
    session = get_session_factory()()
    try:
        bad_workflow = _wf()
        bad_workflow["inputs_schema"]["properties"]["order_id"][
            "description"] = "备用 sk-workflowKey1234567890abcd"
        files = _files(**{"workflow.json": json.dumps(
            bad_workflow, ensure_ascii=False)})
        with pytest.raises(ScreeningRejected):
            _upload(session, uploader, files)
        session.rollback()
        assert _count_versions(session, uploader) == 0

        # 对照：未声明参数字段（api_key）过不了个人修订的 schema 校验——
        # 模型 Key 连"合法字段"通道都没有
        undeclared = _wf()
        undeclared["nodes"][0]["arguments"]["api_key"] = "sk-anykey1234567890"
        with pytest.raises(skill_storage.SkillFileRejected):
            skill_storage.validate_file_set(_files(**{
                "workflow.json": json.dumps(undeclared, ensure_ascii=False)}))
        session.rollback()
    finally:
        session.close()


# ---------------------------------------------------------------- 业务数据标记


def test_business_data_flagged_not_blocked(uploader):
    session = get_session_factory()()
    try:
        version = _upload(session, uploader, _files(**{
            "SKILL.md": "# 筛查技能\n按订单号查询订单。联系人 13812345678。",
            "references/rule.md": "大客户证件号示例 11010119900307867X。",
            "examples.json": json.dumps(
                [{"contact": "zhang.san@realcorp.cn"}], ensure_ascii=False),
        }), name=f"业务数据标记技能-{uuid.uuid4().hex[:6]}")
        session.commit()
        assert version.status == "pending"  # 标记不阻断
        flags = json.loads(version.scan_flags)
        kinds = {(f["path"], f["kind"]) for f in flags}
        assert ("SKILL.md", "手机号") in kinds
        assert ("references/rule.md", "身份证号形态") in kinds
        assert ("examples.json", "非合成域邮箱") in kinds
        # 摘录掩码：完整号码不落库
        assert all("13812345678" not in f["excerpt"] for f in flags)
    finally:
        session.close()


def test_synthetic_examples_not_flagged(uploader):
    session = get_session_factory()()
    try:
        version = _upload(session, uploader, _files(**{
            "SKILL.md": "# 筛查技能\n按订单号查询订单。输入 api_key 字段说明。",
            "examples.json": json.dumps(
                [{"user": "alice@example.com", "order_id": 10248,
                  "date": "2026-01-15"}], ensure_ascii=False),
        }), name=f"合成样例技能")
        session.commit()
        assert version.scan_flags is None  # 合成域/说明文本不标记
    finally:
        session.close()


# ---------------------------------------------------------------- 包来源限定


def test_package_is_exactly_revision_files(uploader):
    """上传包文件路径 = 选定修订的允许文件路径；多余内容无进入通道。"""
    session = get_session_factory()()
    try:
        files = _files(**{"references/extra.md": "补充规则",
                          "examples.json": "[]"})
        skill, revision = skill_storage.create_skill(
            session, owner_user_id=uploader,
            name=f"来源限定-{uuid.uuid4().hex[:6]}", files=files)
        version = service.upload_from_revision(
            session, actor_user_id=uploader, skill_id=skill.id,
            revision_id=revision.id, display_version="1.0.0",
            confirm_share=True, name=f"来源限定共享")
        session.commit()
        assert set(storage.version_files(session, version.id)) == set(files)
        assert version.file_count == len(files)
        assert version.total_bytes == sum(
            len(c.encode("utf-8")) for c in files.values())
    finally:
        session.close()


# ---------------------------------------------------------------- 筛查单元


def test_screener_mask_and_patterns():
    assert screening.mask("AKIAIOSFODNN7EXAMPLE") == "AKIA…LE"
    assert screening.mask("short") == "sh…"
    # 说明性文字不命中：字段名无值、短值、纯介绍
    clean = screening.scan_credentials({
        "SKILL.md": "# 说明\napi_key 与 password 由运行时注入，请勿写入包内。"})
    assert clean == []
    flags = screening.scan_business_data({
        "SKILL.md": "订单日期 2026-01-15，金额 200.5。"})
    assert flags == []  # 日期金额非业务数据形态
