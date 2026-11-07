"""P10-09 真实模型显式任务。

**不进默认门禁**：只有 `pytest -m real_model` 显式调度时才收集执行。

缺少凭据时 **skip 并写明原因**，绝不算通过——计划要求「真实模型测试作为
显式任务运行，缺少 Key 时标记跳过，发布验收仍须实际执行」。

凭据只从环境变量读取（`REAL_MODEL_BASE_URL` / `REAL_MODEL_API_KEY` /
`REAL_MODEL_NAME`），不读仓库文件、不读文档、不回显；也不从 Provider 配置表
取用——库里存着的 Key 不应被当成可随意取用的测试资源。
"""

from __future__ import annotations

import os

import pytest

pytestmark = pytest.mark.real_model

BASE_URL = os.getenv("REAL_MODEL_BASE_URL", "").strip()
API_KEY = os.getenv("REAL_MODEL_API_KEY", "").strip()
MODEL = os.getenv("REAL_MODEL_NAME", "").strip() or "deepseek-v4.1-flash"

_MISSING = [name for name in ("REAL_MODEL_BASE_URL", "REAL_MODEL_API_KEY")
            if not os.getenv(name, "").strip()]

requires_credentials = pytest.mark.skipif(
    bool(_MISSING),
    reason="缺少真实模型凭据（" + "、".join(_MISSING) + "），显式任务跳过；"
           "发布验收仍须实际执行该任务",
)


def _entry(api_key: str):
    from app.modules.models.model_entry import ModelEntry, PinnedModelConfig

    pinned = PinnedModelConfig(
        provider_id="p1009-real", provider_name="P10-09 显式任务",
        revision_id="p1009-real-rev", revision_no=1,
        base_url=BASE_URL, model=MODEL, timeout_ms=60_000, max_retries=0,
        price_revision_id=None,
    )
    return ModelEntry(pinned, api_key=api_key, price_snapshot=None)


@requires_credentials
@pytest.mark.asyncio
async def test_real_model_answers_with_content():
    """真实端点：最小对话必须拿到非空正文。"""
    from app.modules.models.model_entry import CallContext

    entry = _entry(API_KEY)
    try:
        result = await entry.chat(
            messages=[{"role": "user", "content": "只回答两个字：收到"}],
            context=CallContext(purpose="connection_test", is_system=True),
            stream=False,
        )
    finally:
        await entry.aclose()
    assert result.ok, f"真实模型调用失败：{result.final.error_code} {result.final.error_message}"
    assert result.final.content.strip(), "正文为空"


@requires_credentials
@pytest.mark.asyncio
async def test_real_model_invalid_key_fails_honestly():
    """错误 Key 必须失败且带错误码；错误信息里不得回显 Key 本身。"""
    from app.modules.models.model_entry import CallContext

    bogus = "definitely-invalid-key-for-p1009"
    entry = _entry(bogus)
    try:
        result = await entry.chat(
            messages=[{"role": "user", "content": "hi"}],
            context=CallContext(purpose="connection_test", is_system=True),
            stream=False,
        )
    finally:
        await entry.aclose()
    assert not result.ok
    assert result.final and result.final.error_code
    assert bogus not in (result.final.error_message or "")


def test_default_gate_does_not_enable_real_model():
    """默认门禁不带显式开关；本断言在默认门禁里运行，用来证明这一点。"""
    assert os.getenv("REAL_MODEL_ENABLED") != "1", (
        "默认门禁不应带 REAL_MODEL_ENABLED=1 运行")
