"""P04-01 回归：Provider 修订链、单行指针与模板种子（真实 MySQL）。"""

from __future__ import annotations

import uuid
from decimal import Decimal

import pytest
from sqlalchemy import delete, select
from sqlalchemy.exc import IntegrityError, OperationalError

from app.infrastructure.db import get_session_factory
from app.modules.models import provider_models as models
from app.modules.models import provider_service as svc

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
    name = f"t-p041-{uuid.uuid4().hex[:8]}"
    provider = svc.create_provider(session, name=name, kind="deepseek")
    yield session, provider
    _cleanup(session, provider.id)
    session.close()


def test_template_seeded():
    session = get_session_factory()()
    try:
        current = svc.get_current(session)
        assert current.provider.name == "deepseek"
        assert current.provider.id == TEMPLATE_IDS[0]
        assert current.revision.base_url == "https://api.deepseek.com"
        assert current.revision.model == current.price_revision.model
        assert current.revision.api_key_ciphertext is None
        snap = current.price_snapshot
        assert (snap.currency, snap.unit_tokens, snap.input_mode) == ("USD", 1_000_000, "cache_split")
        assert snap.input_price is None
        assert (snap.cache_hit_price, snap.cache_miss_price, snap.output_price) == (
            Decimal("0.006"), Decimal("0.30"), Decimal("1.20"))
    finally:
        session.close()


def test_revision_chain_immutable(env):
    session, provider = env
    r1 = svc.add_config_revision(
        session, provider_id=provider.id, base_url="https://api.deepseek.com",
        model="deepseek-flash", timeout_ms=60_000, max_retries=1, note="first",
    )
    assert r1.revision_no == 1
    before = (r1.base_url, r1.model, r1.timeout_ms, r1.max_retries, r1.note, r1.created_at)

    r2 = svc.add_config_revision(
        session, provider_id=provider.id, base_url="https://api.deepseek.com:8443",
        model="deepseek-v4-pro", timeout_ms=90_000, max_retries=3, note="second",
    )
    assert r2.revision_no == 2
    session.expire_all()
    r1_after = session.get(models.ProviderRevision, r1.id)
    assert (r1_after.base_url, r1_after.model, r1_after.timeout_ms,
            r1_after.max_retries, r1_after.note, r1_after.created_at) == before

    p1 = svc.add_price_revision(
        session, provider_id=provider.id, model="deepseek-flash", currency="USD",
        unit_tokens=1_000_000, input_mode="uniform",
        input_price=Decimal("0.50"), output_price=Decimal("2"),
    )
    p2 = svc.add_price_revision(
        session, provider_id=provider.id, model="deepseek-v4-pro", currency="CNY",
        unit_tokens=1_000_000, input_mode="cache_split",
        cache_hit_price=Decimal("1"), cache_miss_price=Decimal("5"), output_price=Decimal("10"),
    )
    assert (p1.revision_no, p2.revision_no) == (1, 2)
    # 每条价格修订都能还原为内核快照
    for row in (p1, p2):
        snap = svc.snapshot_from_row(row)
        assert snap.currency == row.currency and snap.unit_tokens == row.unit_tokens


def test_selection_pointer_and_invariants(env):
    session, provider = env
    revision = svc.add_config_revision(
        session, provider_id=provider.id, base_url="https://api.deepseek.com",
        model="deepseek-flash", timeout_ms=30_000, max_retries=0,
    )
    price = svc.add_price_revision(
        session, provider_id=provider.id, model="deepseek-flash", currency="USD",
        unit_tokens=1_000_000, input_mode="cache_split",
        cache_hit_price=Decimal("0.006"), cache_miss_price=Decimal("0.30"),
        output_price=Decimal("1.20"),
    )
    other_price = svc.add_price_revision(  # 模型不一致的价格修订
        session, provider_id=provider.id, model="deepseek-v4-pro", currency="USD",
        unit_tokens=1_000_000, input_mode="uniform",
        input_price=Decimal("1"), output_price=Decimal("4"),
    )
    template_revision = session.get(models.ProviderRevision, TEMPLATE_IDS[1])

    with pytest.raises(ValueError, match="model does not match"):
        svc.set_selection(session, provider_revision_id=revision.id, price_revision_id=other_price.id)
    with pytest.raises(ValueError, match="different providers"):
        svc.set_selection(session, provider_revision_id=template_revision.id, price_revision_id=price.id)

    svc.set_selection(session, provider_revision_id=revision.id, price_revision_id=price.id)
    session.commit()
    current = svc.get_current(session)
    assert current.revision.id == revision.id and current.price_revision.id == price.id
    # 指针仍是单行（id=1），切换是原地更新
    pointers = session.execute(select(models.ProviderSelection)).scalars().all()
    assert len(pointers) == 1 and pointers[0].id == 1


def test_price_validation_reuses_kernel(env):
    session, provider = env
    common = dict(provider_id=provider.id, model="deepseek-flash", currency="usd")
    with pytest.raises(ValueError, match="currency"):
        svc.add_price_revision(session, unit_tokens=1000, input_mode="uniform",
                               input_price=Decimal("1"), **common)
    with pytest.raises(ValueError, match="input_mode"):
        svc.add_price_revision(session, currency="USD", unit_tokens=1000, input_mode="auto",
                               input_price=Decimal("1"), model="deepseek-flash", provider_id=provider.id)
    with pytest.raises(ValueError, match="unit_tokens"):
        svc.add_price_revision(session, currency="USD", unit_tokens=0, input_mode="uniform",
                               input_price=Decimal("1"), model="deepseek-flash", provider_id=provider.id)
    with pytest.raises(ValueError, match="uniform mode requires"):
        svc.add_price_revision(session, currency="USD", unit_tokens=1000, input_mode="uniform",
                               input_price=None, model="deepseek-flash", provider_id=provider.id)
    with pytest.raises(ValueError, match="cache_split mode requires"):
        svc.add_price_revision(session, currency="USD", unit_tokens=1000, input_mode="cache_split",
                               cache_hit_price=Decimal("1"), model="deepseek-flash", provider_id=provider.id)
    with pytest.raises(ValueError, match="nonnegative"):
        svc.add_price_revision(session, currency="USD", unit_tokens=1000, input_mode="uniform",
                               input_price=Decimal("-1"), model="deepseek-flash", provider_id=provider.id)
    # 全部被拒：库里没有任何该 Provider 的价格修订
    count = session.execute(
        select(models.PriceRevision.revision_no).where(models.PriceRevision.provider_id == provider.id)
    ).scalars().all()
    assert count == []


def test_db_level_constraints(env):
    session, provider = env
    revision = svc.add_config_revision(
        session, provider_id=provider.id, base_url="https://api.deepseek.com",
        model="deepseek-flash", timeout_ms=30_000, max_retries=0,
    )
    session.commit()

    factory = get_session_factory()
    # 唯一约束：同 Provider 同修订号只能有一行
    dup = factory()
    try:
        dup.add(models.ProviderRevision(
            id=str(uuid.uuid4()), provider_id=provider.id, revision_no=revision.revision_no,
            base_url="https://api.deepseek.com", model="deepseek-flash",
            timeout_ms=30_000, max_retries=0))
        with pytest.raises(IntegrityError):
            dup.commit()
    finally:
        dup.rollback()
        dup.close()

    # 单行指针：CHECK id=1 拒绝第二行
    second = factory()
    try:
        second.add(models.ProviderSelection(
            id=2, provider_id=provider.id,
            provider_revision_id=revision.id, price_revision_id=TEMPLATE_IDS[2]))
        # MySQL 将 CHECK 违反（errno 3819）包装为 OperationalError
        with pytest.raises((IntegrityError, OperationalError)):
            second.commit()
    finally:
        second.rollback()
        second.close()
