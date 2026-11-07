"""P18/F1 回归：上传筛查的 JSON 键值识别（失败先行）。

赋值型正则要求值内无空格/引号，标准 JSON 里的带引号密码、转义键名、
嵌套数组中的敏感键全部可绕过——结构化解析必须补上这个盲区，同时
普通说明文字与合法短样例不能误报，错误反馈不得回显完整密文。
"""

from __future__ import annotations

import json

import pytest

from app.modules.repository import screening


def _files(workflow_extra: dict | None = None) -> dict[str, str]:
    wf = {
        "schema_version": "1.0",
        "id": "scan-test",
        "inputs_schema": {"type": "object"},
        "nodes": [{"id": "o", "type": "output", "value": None}],
    }
    if workflow_extra:
        wf.update(workflow_extra)
    return {
        "SKILL.md": "# 扫描测试技能\n按订单号查询订单。",
        "workflow.json": json.dumps(wf, ensure_ascii=False),
    }


# ---------------------------------------------------------------- 必须阻断


def test_quoted_json_password_value_blocked():
    """带引号且含空格的 JSON 密码值：赋值型正则匹配不到，结构化扫描必须命中。"""
    files = _files()
    files["config.json"] = json.dumps({"password": "hunter2 secret stable"})
    with pytest.raises(screening.ScreeningRejected) as exc:
        screening.screen_upload_files(files)
    assert "hunter2 secret stable" not in str(exc.value)


def test_escaped_unicode_key_name_blocked():
    """键名用 \\u 转义（json.loads 解析后即敏感键）不得绕过。"""
    files = _files()
    files["config.json"] = '{"\\u0061pi_key": "sk-escaped-key-1234567890"}'
    with pytest.raises(screening.ScreeningRejected):
        screening.screen_upload_files(files)


def test_nested_array_objects_blocked():
    """嵌套数组对象里的敏感键与值同样命中。"""
    files = _files()
    files["examples.json"] = json.dumps({
        "cases": [
            {"order_id": 10248, "expect": "存在"},
            {"note": "备用连接", "client_secret": "nested-secret-value-9876"},
        ]})
    with pytest.raises(screening.ScreeningRejected) as exc:
        screening.screen_upload_files(files)
    assert "nested-secret-value-9876" not in str(exc.value)


def test_deeply_nested_dict_blocked():
    files = _files()
    files["workflow.json"] = json.dumps({
        "schema_version": "1.0",
        "id": "x",
        "inputs_schema": {"type": "object"},
        "nodes": [{"id": "o", "type": "output", "value": {
            "auth": {"access_token": "deep-token-abcdef123456"}}}],
    })
    with pytest.raises(screening.ScreeningRejected):
        screening.screen_upload_files(files)


# ---------------------------------------------------------------- 不得误报


def test_normal_prose_and_legal_samples_not_flagged():
    """说明文字提到字段名、合法短样例与合成域邮箱不阻断不标记。"""
    files = _files()
    files["SKILL.md"] = (
        "# 扫描测试技能\n"
        "本技能不存储 password 或 api_key 字段；示例账号 a@synthetic.local。\n"
        "演示值：order_id=10248，短密码示例 \"abc\" 不构成凭据。")
    flags = screening.screen_upload_files(files)
    assert flags == []


def test_legal_json_package_passes():
    """合法 workflow.json（无敏感键）不受结构化扫描影响。"""
    assert screening.screen_upload_files(_files()) == []


def test_non_json_file_still_text_scanned():
    """非 JSON 文本文件仍走全文本扫描兜底（既有行为不回退）。"""
    files = _files()
    files["references/conn.md"] = "postgres://user:password123@db.internal/x"
    with pytest.raises(screening.ScreeningRejected):
        screening.screen_upload_files(files)


def test_malformed_json_falls_back_to_text_scan():
    """解析失败的文件退回全文本扫描，不因解析异常而漏扫或崩溃。"""
    files = _files()
    files["broken.json"] = '{"api_key": "broken-but-really-long-secret-value"'
    # 赋值型正则仍应命中（值无空格）
    with pytest.raises(screening.ScreeningRejected):
        screening.screen_upload_files(files)


# ---------------------------------------------------------------- 反馈掩码


def test_error_feedback_masks_values():
    files = _files()
    files["config.json"] = json.dumps(
        {"password": "plaintext-should-never-appear"})
    with pytest.raises(screening.ScreeningRejected) as exc:
        screening.screen_upload_files(files)
    message = str(exc.value)
    assert "plaintext-should-never-appear" not in message
    assert "config.json" in message  # 路径与类型仍要给出


def test_finding_excerpts_masked_in_payload():
    """JSON 命中的 Finding 摘录同样只含掩码。"""
    files = _files()
    files["config.json"] = json.dumps({"secret": "mask-me-please-123456"})
    hits = screening.scan_json_key_credentials(files)
    assert hits and all(
        "mask-me-please-123456" not in h.excerpt for h in hits)
    assert all(h.path == "config.json" for h in hits)
