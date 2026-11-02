"""P04-04 固定/重建入口语义（真实 MySQL）：新任务取指针快照、子运行/恢复
按固定修订重建、切换只影响之后的新任务、修订缺失或无 Key 明确失败。"""

from __future__ import annotations

import asyncio
import json
import uuid
from decimal import Decimal

import httpx
import pytest
from sqlalchemy import delete

from app.infrastructure.db import get_session_factory
from app.modules.models import provider_models as models
from app.modules.models import provider_service as svc
from app.modules.models.model_entry import (
    CallContext,
    ModelEntryError,
    PinnedModelConfig,
    build_entry,
    pin_current_config,
)

TEMPLATE_IDS = (
    "00000000-0000-0000-0000-ds0000000001",
    "00000000-0000-0000-0000-ds00000000c1",
    "00000000-0000-0000-0000-ds00000000p1",
)


def _cleanup(session, provider_id: str) -> None:
    session.flush()  # autoflush=False：先写出待插入行，删除语句才能覆盖它们
    pointer = session.get(models.ProviderSelection, svc.SELECTION_ROW_ID)
    if pointer is not None and pointer.provider_id == provider_id:
        # 指针恢复指向模板，保证测试间互不影响
        session.execute(delete(models.ProviderSelection).where(models.ProviderSelection.id == 1))
        session.execute(
            models.ProviderSelection.__table__.insert().values(
                id=1, provider_id=TEMPLATE_IDS[0],
                provider_revision_id=TEMPLATE_IDS[1], price_revision_id=TEMPLATE_IDS[2],
            )
        )
    session.execute(delete(models.PriceRevision).where(models.PriceRevision.provider_id == provider_id))
    session.execute(delete(models.ProviderRevision).where(models.ProviderRevision.provider_id == provider_id))
    session.execute(delete(models.Provider).where(models.Provider.id == provider_id))
    session.commit()


@pytest.fixture()
def env():
    session = get_session_factory()()
    name = f"t-p044-{uuid.uuid4().hex[:8]}"
    provider = svc.create_provider(session, name=name, kind="deepseek")
    key = f"sk-synthetic-{uuid.uuid4().hex}"  # 合成 Key：真实 Key 不进测试
    revision = svc.add_config_revision(
        session, provider_id=provider.id, base_url="https://model.invalid.example",
        model="deepseek-v4.1-flash", timeout_ms=15_000, max_retries=1,
        api_key=key, note="p04-04 pin test",
    )
    price = svc.add_price_revision(
        session, provider_id=provider.id, model="deepseek-v4.1-flash", currency="USD",
        unit_tokens=1_000_000, input_mode="cache_split",
        cache_hit_price=Decimal("0.006"), cache_miss_price=Decimal("0.30"),
        output_price=Decimal("1.20"),
    )
    yield session, provider, revision, price, key
    _cleanup(session, provider.id)
    session.close()


def test_pin_current_config_is_pointer_snapshot(env):
    session, provider, revision, price, _key = env
    svc.set_selection(session, provider_revision_id=revision.id, price_revision_id=price.id)
    session.commit()

    pinned = pin_current_config(session)
    assert pinned.revision_id == revision.id
    assert pinned.price_revision_id == price.id
    assert (pinned.base_url, pinned.model) == (revision.base_url, revision.model)
    assert (pinned.timeout_ms, pinned.max_retries) == (revision.timeout_ms, revision.max_retries)
    assert pinned.provider_id == provider.id and pinned.provider_name == provider.name


def test_build_entry_restores_snapshot_and_key(env):
    """子运行/恢复：按固定修订重建入口，Key 解密可用，价格快照还原。"""
    session, provider, revision, price, key = env
    pinned = PinnedModelConfig(
        provider_id=provider.id, provider_name=provider.name,
        revision_id=revision.id, revision_no=revision.revision_no,
        base_url=revision.base_url, model=revision.model,
        timeout_ms=revision.timeout_ms, max_retries=revision.max_retries,
        price_revision_id=price.id,
    )
    entry = build_entry(session, pinned)
    assert entry.pinned.revision_id == revision.id
    snap = entry.price_snapshot
    assert snap is not None and snap.currency == "USD"
    assert snap.cache_miss_price == Decimal("0.30")


def test_switch_after_pin_does_not_affect_pinned_entry(env):
    """固定语义：任务启动后切换指针，旧任务的入口仍用原修订。"""
    session, provider, revision, price, _key = env
    svc.set_selection(session, provider_revision_id=revision.id, price_revision_id=price.id)
    session.commit()
    pinned_before = pin_current_config(session)

    r2 = svc.add_config_revision(
        session, provider_id=provider.id, base_url="https://other.invalid.example",
        model="deepseek-v4.1-flash", timeout_ms=30_000, max_retries=0,
    )
    p2 = svc.add_price_revision(
        session, provider_id=provider.id, model="deepseek-v4.1-flash", currency="USD",
        unit_tokens=1_000_000, input_mode="uniform", input_price=Decimal("0.4"),
        output_price=Decimal("1.6"),
    )
    svc.set_selection(session, provider_revision_id=r2.id, price_revision_id=p2.id)
    session.commit()

    # 指针已指向 r2；按旧 pinned 重建仍得到 r1，且能真实发起请求（打到 mock 传输）
    entry = build_entry(session, pinned_before)
    assert entry.pinned.base_url == revision.base_url
    seen: dict = {}

    def handler(request: httpx.Request) -> httpx.Response:
        seen["url"] = str(request.url)
        seen["auth"] = request.headers.get("Authorization")
        seen["model"] = json.loads(request.content)["model"]
        body = {"id": "x", "model": revision.model,
                "choices": [{"index": 0, "finish_reason": "stop",
                             "message": {"role": "assistant", "content": "ok"}}],
                "usage": {"prompt_tokens": 1, "completion_tokens": 1, "total_tokens": 2}}
        return httpx.Response(200, json=body)

    async def run():
        try:
            return await entry.chat(
                messages=[{"role": "user", "content": "hi"}], stream=False,
                context=CallContext(purpose="chat", user_id="u1"),
                transport=httpx.MockTransport(handler),
            )
        finally:
            await entry.aclose()

    result = asyncio.run(run())
    assert result.ok
    assert seen["url"].startswith(revision.base_url)
    assert seen["model"] == revision.model  # 旧修订的模型，不因切换变
    assert seen["auth"] == f"Bearer {_key}"  # 解密链路真实可用（合成 Key）


def test_build_entry_missing_revision_fails_explicitly(env):
    """旧任务引用的修订不存在：明确失败，不回落当前指针。"""
    session, provider, revision, _price, _key = env
    ghost = PinnedModelConfig(
        provider_id=provider.id, provider_name=provider.name,
        revision_id=str(uuid.uuid4()), revision_no=99,
        base_url=revision.base_url, model=revision.model,
        timeout_ms=1000, max_retries=0, price_revision_id=None,
    )
    with pytest.raises(ModelEntryError, match="已不存在"):
        build_entry(session, ghost)


def test_build_entry_keyless_revision_fails(env):
    """未保存 Key 的修订不能发起调用（模板默认即此状态）。"""
    session, provider, _revision, _price, _key = env
    keyless = svc.add_config_revision(
        session, provider_id=provider.id, base_url="https://model.invalid.example",
        model="deepseek-v4.1-flash", timeout_ms=10_000, max_retries=0,
    )
    pinned = PinnedModelConfig(
        provider_id=provider.id, provider_name=provider.name,
        revision_id=keyless.id, revision_no=keyless.revision_no,
        base_url=keyless.base_url, model=keyless.model,
        timeout_ms=keyless.timeout_ms, max_retries=keyless.max_retries,
        price_revision_id=None,
    )
    with pytest.raises(ModelEntryError, match="API Key"):
        build_entry(session, pinned)


def test_build_entry_snapshot_mismatch_rejected(env):
    """修订内容与固定快照不一致（修订应不可变）：拒绝继续。"""
    session, provider, revision, price, _key = env
    tampered = PinnedModelConfig(
        provider_id=provider.id, provider_name=provider.name,
        revision_id=revision.id, revision_no=revision.revision_no,
        base_url="https://tampered.invalid.example", model=revision.model,
        timeout_ms=revision.timeout_ms, max_retries=revision.max_retries,
        price_revision_id=price.id,
    )
    with pytest.raises(ModelEntryError, match="不一致"):
        build_entry(session, tampered)


def test_price_revision_unknown_yields_pending_price(env):
    """价格修订未知/缺失：入口可用但价格快照为 None（P04-05 记待确定金额）。"""
    session, provider, revision, _price, _key = env
    pinned = PinnedModelConfig(
        provider_id=provider.id, provider_name=provider.name,
        revision_id=revision.id, revision_no=revision.revision_no,
        base_url=revision.base_url, model=revision.model,
        timeout_ms=revision.timeout_ms, max_retries=revision.max_retries,
        price_revision_id=str(uuid.uuid4()),
    )
    entry = build_entry(session, pinned)
    assert entry.price_snapshot is None
