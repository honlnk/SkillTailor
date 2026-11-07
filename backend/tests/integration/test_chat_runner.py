"""P04-07 回归：聊天/流程运行与计量接线（真实 MySQL + MockTransport 网络）。

覆盖：A/B 用户调用分别归属、系统用途不混入普通用户、取消/中断计量为
不完整（final 待确定，非零）、pinned 继承（切换指针后旧 pinned 仍生效）、
落库行与入口结果一一对应。
"""

from __future__ import annotations

import asyncio
import json
import uuid
from decimal import Decimal

import httpx
import pytest
from sqlalchemy import delete, select

from app.infrastructure.db import get_session_factory
from app.modules.identity import models as identity_models
from app.modules.identity import service as identity_service
from app.modules.models import provider_models as pmodels
from app.modules.models import provider_service as svc
from app.modules.models.chat_runner import execute_metered_call
from app.modules.models.model_entry import CallContext

TEMPLATE_IDS = (
    "00000000-0000-0000-0000-ds0000000001",
    "00000000-0000-0000-0000-ds00000000c1",
    "00000000-0000-0000-0000-ds00000000p1",
)


def _sse_body() -> bytes:
    chunks = [
        {"id": "chatcmpl-r", "model": "deepseek-v4.1-flash",
         "choices": [{"delta": {"role": "assistant"}, "index": 0}],
         "usage": {"prompt_tokens": 10, "completion_tokens": 3, "total_tokens": 13,
                   "prompt_cache_hit_tokens": 0, "prompt_cache_miss_tokens": 10}},
        {"id": "chatcmpl-r", "choices": [{"delta": {"content": "hi"}, "index": 0}]},
        {"id": "chatcmpl-r", "choices": [{"delta": {}, "finish_reason": "stop", "index": 0}]},
    ]
    parts = [f"data: {json.dumps(c, ensure_ascii=False)}\n\n".encode() for c in chunks]
    parts.append(b"data: [DONE]\n\n")
    return b"".join(parts)


def _mock_transport(seen: dict | None = None):
    def handler(request: httpx.Request) -> httpx.Response:
        if seen is not None:
            seen["model"] = json.loads(request.content)["model"]
        return httpx.Response(200, content=_abyte(_sse_body()))
    return httpx.MockTransport(handler)


def _abyte(*parts: bytes):
    async def gen():
        for p in parts:
            yield p
    return gen()


@pytest.fixture()
def env():
    session = get_session_factory()()
    prefix = f"t-p047-{uuid.uuid4().hex[:8]}"
    user_a, _ = identity_service.create_user(
        session, actor_role="admin", username=f"{prefix}-a",
        password="t-P047-pw-abcdef-123456", display_name="A")
    user_b, _ = identity_service.create_user(
        session, actor_role="admin", username=f"{prefix}-b",
        password="t-P047-pw-abcdef-123456", display_name="B")
    provider = svc.create_provider(session, name=f"{prefix}-prov", kind="deepseek")
    secret = f"sk-synthetic-{uuid.uuid4().hex}"
    revision = svc.add_config_revision(
        session, provider_id=provider.id, base_url="https://model.invalid.example",
        model="deepseek-v4.1-flash", timeout_ms=15_000, max_retries=0,
        api_key=secret,
    )
    price = svc.add_price_revision(
        session, provider_id=provider.id, model="deepseek-v4.1-flash", currency="USD",
        unit_tokens=1_000_000, input_mode="cache_split",
        cache_hit_price=Decimal("0.006"), cache_miss_price=Decimal("0.30"),
        output_price=Decimal("1.20"),
    )
    svc.set_selection(session, provider_revision_id=revision.id, price_revision_id=price.id)
    session.commit()
    yield session, provider, revision, price, user_a, user_b
    session.flush()
    session.execute(delete(pmodels.ModelCall).where(pmodels.ModelCall.provider_id == provider.id))
    pointer = session.get(pmodels.ProviderSelection, svc.SELECTION_ROW_ID)
    if pointer is not None and pointer.provider_id == provider.id:
        session.execute(delete(pmodels.ProviderSelection).where(pmodels.ProviderSelection.id == 1))
        session.execute(
            pmodels.ProviderSelection.__table__.insert().values(
                id=1, provider_id=TEMPLATE_IDS[0],
                provider_revision_id=TEMPLATE_IDS[1], price_revision_id=TEMPLATE_IDS[2]))
    session.execute(delete(pmodels.PriceRevision).where(pmodels.PriceRevision.provider_id == provider.id))
    session.execute(delete(pmodels.ProviderRevision).where(pmodels.ProviderRevision.provider_id == provider.id))
    session.execute(delete(pmodels.Provider).where(pmodels.Provider.id == provider.id))
    for user in (user_a, user_b):
        session.execute(delete(identity_models.AuthSession).where(identity_models.AuthSession.user_id == user.id))
        session.execute(delete(identity_models.User).where(identity_models.User.id == user.id))
    session.commit()
    session.close()


def test_ab_users_attributed_separately(env):
    """A/B 用户各一次调用：计量行分别归属，互不混入。"""
    session, provider, revision, price, user_a, user_b = env
    for user in (user_a, user_b):
        pinned, result, rows = asyncio.run(execute_metered_call(
            session,
            messages=[{"role": "user", "content": "hi"}],
            context=CallContext(purpose="chat", user_id=user.id, task_ref=f"run-{user.id[:6]}"),
            transport=_mock_transport(),
        ))
        session.commit()
        assert result.ok and len(rows) == 1
        assert rows[0].user_id == user.id and rows[0].is_system is False
        assert rows[0].usage_complete is True
        assert rows[0].final_amount_numerator is not None  # 完整可计
        assert rows[0].price_revision_id == price.id
        assert pinned.revision_id == revision.id

    rows = session.execute(
        select(pmodels.ModelCall).where(pmodels.ModelCall.provider_id == provider.id)
    ).scalars().all()
    assert {r.user_id for r in rows} == {user_a.id, user_b.id}
    assert all(r.purpose == "chat" for r in rows)


def test_cancel_metered_incomplete_not_zero(env):
    """首个增量后取消：计量行 cancelled + 不完整 + 金额待确定（非零）。"""
    session, provider, revision, price, user_a, _user_b = env
    cancel = asyncio.Event()
    seen_deltas = []

    def on_chunk(event: dict) -> None:
        if event["type"] == "content_delta":
            seen_deltas.append(event["text"])
            cancel.set()

    async def run():
        return await execute_metered_call(
            session,
            messages=[{"role": "user", "content": "hi"}],
            context=CallContext(purpose="chat", user_id=user_a.id),
            on_chunk=on_chunk,
            cancel_event=cancel,
            transport=_mock_transport(),
        )

    _pinned, result, rows = asyncio.run(run())
    session.commit()
    assert result.final.status == "cancelled"
    assert len(rows) == 1
    row = rows[0]
    assert row.status == "cancelled"
    assert row.usage_complete is False and "usage_not_final" in row.usage_issues
    assert row.final_amount_numerator is None  # 待确定，不是确定的零
    assert row.known_amount_numerator is not None  # 已知部分保留（miss+out 可计）
    assert seen_deltas  # 消费者确实收到过增量


def test_pinned_inherited_across_switch(env):
    """任务固定的 pinned 在指针切换后仍生效（切换只影响新任务）。"""
    session, provider, revision, price, user_a, _user_b = env
    pinned_1, _r1, rows1 = asyncio.run(execute_metered_call(
        session,
        messages=[{"role": "user", "content": "hi"}],
        context=CallContext(purpose="chat", user_id=user_a.id, task_ref="run-x"),
        transport=_mock_transport(),
    ))
    session.commit()
    assert rows1[0].provider_revision_id == revision.id

    # 新修订 r2（模型不同 → 价格也要配套）并切换指针
    revision_2 = svc.add_config_revision(
        session, provider_id=provider.id, base_url="https://model2.invalid.example",
        model="deepseek-v4.1-flash", timeout_ms=20_000, max_retries=0,
        api_key=f"sk-synthetic-{uuid.uuid4().hex}",
    )
    price_2 = svc.add_price_revision(
        session, provider_id=provider.id, model="deepseek-v4.1-flash", currency="USD",
        unit_tokens=1_000_000, input_mode="uniform", input_price=Decimal("0.4"),
        output_price=Decimal("1.6"),
    )
    svc.set_selection(session, provider_revision_id=revision_2.id, price_revision_id=price_2.id)
    session.commit()

    # 子运行继承父任务 pinned：仍用 r1（含其价格快照），不受切换影响
    seen: dict = {}
    _pinned_2, result_2, rows2 = asyncio.run(execute_metered_call(
        session,
        messages=[{"role": "user", "content": "hi"}],
        context=CallContext(purpose="workflow", user_id=user_a.id, task_ref="run-x"),
        pinned=pinned_1,
        transport=_mock_transport(seen),
    ))
    session.commit()
    assert result_2.ok
    assert rows2[0].provider_revision_id == revision.id  # 旧修订
    assert rows2[0].price_revision_id == price.id  # 旧价格快照（uniform? 不，cache_split 原价）
    assert rows2[0].price_input_mode == "cache_split"
    assert seen["model"] == revision.model

    # 不传 pinned 的新任务才用新指针
    _p, result_3, rows3 = asyncio.run(execute_metered_call(
        session,
        messages=[{"role": "user", "content": "hi"}],
        context=CallContext(purpose="chat", user_id=user_a.id, task_ref="run-y"),
        transport=_mock_transport(),
    ))
    session.commit()
    assert rows3[0].provider_revision_id == revision_2.id
    assert rows3[0].price_input_mode == "uniform"
