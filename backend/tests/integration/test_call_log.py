"""P04-05 回归：model_calls 落库（真实 MySQL）。

覆盖：完整调用快照与精确 Fraction 金额、重试分别计量、取消/usage 缺失为
不完整（final NULL、known 保留，不落确定的零）、主键唯一约束去重（数据库
幂等）、价格缺失待确定、系统归属 CHECK、按币种汇总。
"""

from __future__ import annotations

import uuid
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from fractions import Fraction

import pytest
from sqlalchemy import delete, select
from sqlalchemy.exc import IntegrityError, OperationalError

from app.infrastructure.db import get_session_factory
from app.modules.models import call_log
from app.modules.models import provider_models as models
from app.modules.models import provider_service as svc
from app.modules.models.model_entry import (
    STATUS_CANCELLED,
    STATUS_FAILED,
    STATUS_SUCCEEDED,
    AttemptRecord,
    CallContext,
    ModelCallResult,
    PinnedModelConfig,
)
from app.modules.models.usage_billing import PriceSnapshot

NOW = datetime(2026, 11, 2, 12, 0, 0, tzinfo=timezone.utc)


def make_pinned(provider, revision, price) -> PinnedModelConfig:
    return PinnedModelConfig(
        provider_id=provider.id, provider_name=provider.name,
        revision_id=revision.id, revision_no=revision.revision_no,
        base_url=revision.base_url, model=revision.model,
        timeout_ms=revision.timeout_ms, max_retries=revision.max_retries,
        price_revision_id=price.id,
    )


def make_attempt(status: str, *, attempt_no: int = 1, usage: dict | None = None,
                 error_code: str | None = None) -> AttemptRecord:
    return AttemptRecord(
        call_id=str(uuid.uuid4()), attempt_no=attempt_no, status=status,
        error_code=error_code, started_at=NOW, finished_at=NOW + timedelta(seconds=2),
        responded_model="deepseek-v4.1-flash", finish_reason="stop" if status == STATUS_SUCCEEDED else None,
        content="ok", usage=usage, request_id="chatcmpl-test",
    )


@pytest.fixture()
def env():
    session = get_session_factory()()
    from app.modules.identity import service as identity_service

    username = f"t-p045-{uuid.uuid4().hex[:8]}"
    user, _initial = identity_service.create_user(
        session, actor_role="admin", username=username,
        password="t-P045-pw-abcdef-123456", display_name="p04-05 metering test",
    )
    name = f"t-p045-{uuid.uuid4().hex[:8]}"
    provider = svc.create_provider(session, name=name, kind="deepseek")
    revision = svc.add_config_revision(
        session, provider_id=provider.id, base_url="https://model.invalid.example",
        model="deepseek-v4.1-flash", timeout_ms=15_000, max_retries=1,
    )
    price = svc.add_price_revision(
        session, provider_id=provider.id, model="deepseek-v4.1-flash", currency="USD",
        unit_tokens=1_000_000, input_mode="cache_split",
        cache_hit_price=Decimal("0.006"), cache_miss_price=Decimal("0.30"),
        output_price=Decimal("1.20"),
    )
    cny_price = svc.add_price_revision(
        session, provider_id=provider.id, model="deepseek-v4.1-flash", currency="CNY",
        unit_tokens=1_000_000, input_mode="uniform",
        input_price=Decimal("2"), output_price=Decimal("8"),
    )
    yield session, provider, revision, price, cny_price, user
    session.flush()
    session.execute(delete(models.ModelCall).where(models.ModelCall.provider_id == provider.id))
    session.execute(delete(models.PriceRevision).where(models.PriceRevision.provider_id == provider.id))
    session.execute(delete(models.ProviderRevision).where(models.ProviderRevision.provider_id == provider.id))
    session.execute(delete(models.Provider).where(models.Provider.id == provider.id))
    # 该用户已无计量行后方可删除
    session.execute(delete(models.ModelCall).where(models.ModelCall.user_id == user.id))
    from app.modules.identity import models as identity_models

    session.execute(delete(identity_models.AuthSession).where(identity_models.AuthSession.user_id == user.id))
    session.execute(delete(identity_models.User).where(identity_models.User.id == user.id))
    session.commit()
    session.close()


def _snapshot(price) -> PriceSnapshot:
    return svc.snapshot_from_row(price)


def test_success_records_exact_fraction_amounts(env):
    session, provider, revision, price, _cny, user = env
    usage = {
        "prompt_tokens": 100, "completion_tokens": 50, "total_tokens": 150,
        "prompt_cache_hit_tokens": 10, "prompt_cache_miss_tokens": 90,
    }
    attempt = make_attempt(STATUS_SUCCEEDED, usage=usage)
    result = ModelCallResult(
        pinned=make_pinned(provider, revision, price),
        context=CallContext(purpose="chat", user_id=user.id, task_ref="run-1", step_ref="node-a"),
        attempts=[attempt],
    )
    rows = call_log.record_call_result(session, result, price_snapshot=_snapshot(price))
    session.commit()

    assert len(rows) == 1
    row = session.get(models.ModelCall, attempt.call_id)
    assert row is not None
    assert (row.attempt_no, row.purpose, row.user_id, row.is_system) == (1, "chat", user.id, False)
    assert (row.task_ref, row.step_ref) == ("run-1", "node-a")
    assert (row.provider_revision_id, row.provider_revision_no) == (revision.id, 1)
    assert row.price_revision_id == price.id
    assert (row.model, row.responded_model) == ("deepseek-v4.1-flash", "deepseek-v4.1-flash")
    assert (row.input_tokens, row.output_tokens, row.total_tokens) == (100, 50, 150)
    assert (row.cache_hit_tokens, row.cache_miss_tokens) == (10, 90)
    assert row.usage_complete is True and row.usage_issues is None
    assert row.usage_raw == usage
    assert row.error_code is None
    # 精确金额：Fraction 独立重算（不经服务代码）
    expected = (Fraction(10) * Fraction("0.006") + Fraction(90) * Fraction("0.30")
                + Fraction(50) * Fraction("1.20")) / 1_000_000
    assert call_log.row_final_amount(row) == expected
    assert call_log.row_known_amount(row) == expected
    # 价格快照列
    assert (row.price_currency, row.price_unit_tokens, row.price_input_mode) == ("USD", 1_000_000, "cache_split")
    assert Decimal(row.price_cache_miss_price) == Decimal("0.30")


def test_retry_attempts_metered_separately(env):
    """重试是真实新请求：两行、独立唯一调用 ID、分别计费。"""
    session, provider, revision, price, _cny, user = env
    a1 = make_attempt(STATUS_FAILED, attempt_no=1, error_code="connect_error")
    a2 = make_attempt(STATUS_SUCCEEDED, attempt_no=2, usage={
        "prompt_tokens": 20, "completion_tokens": 5, "total_tokens": 25,
        "prompt_cache_hit_tokens": 0, "prompt_cache_miss_tokens": 20,
    })
    result = ModelCallResult(
        pinned=make_pinned(provider, revision, price),
        context=CallContext(purpose="chat", user_id=user.id),
        attempts=[a1, a2],
    )
    call_log.record_call_result(session, result, price_snapshot=_snapshot(price))
    session.commit()

    rows = session.execute(
        select(models.ModelCall).where(models.ModelCall.provider_id == provider.id)
        .order_by(models.ModelCall.attempt_no)
    ).scalars().all()
    assert [r.attempt_no for r in rows] == [1, 2]
    assert rows[0].id != rows[1].id
    # 失败 attempt：无 usage → 不完整，final/known 均 NULL（不是零）
    assert rows[0].status == STATUS_FAILED and rows[0].error_code == "connect_error"
    assert "usage_missing" in rows[0].usage_issues
    assert rows[0].final_amount_numerator is None and rows[0].known_amount_numerator is None
    assert rows[0].usage_complete is False
    # 成功 attempt 正常计费
    assert rows[1].usage_complete is True
    assert call_log.row_final_amount(rows[1]) is not None


def test_cancelled_is_incomplete_not_zero(env):
    """取消但带部分 usage：final 待确定（NULL），known 保留可计部分。"""
    session, provider, revision, price, _cny, user = env
    usage = {
        "prompt_tokens": 100, "completion_tokens": 50, "total_tokens": 150,
        "prompt_cache_hit_tokens": 10, "prompt_cache_miss_tokens": 90,
    }
    attempt = make_attempt(STATUS_CANCELLED, usage=usage)
    result = ModelCallResult(
        pinned=make_pinned(provider, revision, price),
        context=CallContext(purpose="chat", user_id=user.id),
        attempts=[attempt],
    )
    call_log.record_call_result(session, result, price_snapshot=_snapshot(price))
    session.commit()
    row = session.get(models.ModelCall, attempt.call_id)
    assert row.usage_complete is False
    assert "usage_not_final" in row.usage_issues
    assert call_log.row_final_amount(row) is None  # 待确定
    known = call_log.row_known_amount(row)
    assert known is not None and known > 0  # 已知部分保留，且不是确定的零
    assert row.final_amount_numerator is None


def test_duplicate_save_deduped_by_pk(env):
    """重复保存同一次请求：数据库主键唯一约束去重，不产生第二行。"""
    session, provider, revision, price, _cny, user = env
    attempt = make_attempt(STATUS_SUCCEEDED, usage={
        "prompt_tokens": 10, "completion_tokens": 2, "total_tokens": 12,
        "prompt_cache_hit_tokens": 0, "prompt_cache_miss_tokens": 10,
    })
    result = ModelCallResult(
        pinned=make_pinned(provider, revision, price),
        context=CallContext(purpose="chat", user_id=user.id),
        attempts=[attempt],
    )
    rows_1 = call_log.record_call_result(session, result, price_snapshot=_snapshot(price))
    session.commit()
    rows_2 = call_log.record_call_result(session, result, price_snapshot=_snapshot(price))
    session.commit()

    assert len(rows_1) == len(rows_2) == 1
    assert rows_2[0].id == attempt.call_id
    count = session.execute(
        select(models.ModelCall.id).where(models.ModelCall.provider_id == provider.id)
    ).scalars().all()
    assert count == [attempt.call_id]  # 仅一行

    # 绕过服务的原始重复插入被数据库唯一约束直接拒绝（幂等的最终机制）
    from sqlalchemy import insert

    raw = get_session_factory()()
    try:
        with pytest.raises(IntegrityError):
            raw.execute(
                insert(models.ModelCall).values(
                    id=attempt.call_id, attempt_no=1, purpose="chat",
                    user_id=user.id, is_system=False,
                    provider_id=provider.id, provider_revision_id=revision.id,
                    provider_revision_no=1, model="deepseek-v4.1-flash",
                    status="succeeded", started_at=attempt.started_at.replace(tzinfo=None),
                    usage_complete=False,
                )
            )
            raw.commit()
    finally:
        raw.rollback()
        raw.close()


def test_price_missing_marks_pending(env):
    session, provider, revision, price, _cny, user = env
    attempt = make_attempt(STATUS_SUCCEEDED, usage={
        "prompt_tokens": 10, "completion_tokens": 2, "total_tokens": 12,
        "prompt_cache_hit_tokens": 0, "prompt_cache_miss_tokens": 10,
    })
    result = ModelCallResult(
        pinned=make_pinned(provider, revision, price),
        context=CallContext(purpose="chat", user_id=user.id),
        attempts=[attempt],
    )
    call_log.record_call_result(session, result, price_snapshot=None)
    session.commit()
    row = session.get(models.ModelCall, attempt.call_id)
    assert row.price_revision_id is None and row.price_currency is None
    assert row.amount_issues == call_log.AMOUNT_ISSUE_PRICE_MISSING
    assert row.final_amount_numerator is None and row.known_amount_numerator is None


def test_system_attribution_check(env):
    """系统归属（连接测试）：user NULL + is_system；CHECK 拒绝混合归属。"""
    session, provider, revision, price, _cny, user = env
    attempt = make_attempt(STATUS_SUCCEEDED, usage={
        "prompt_tokens": 10, "completion_tokens": 2, "total_tokens": 12,
        "prompt_cache_hit_tokens": 0, "prompt_cache_miss_tokens": 10,
    })
    result = ModelCallResult(
        pinned=make_pinned(provider, revision, price),
        context=CallContext(purpose="connection_test", is_system=True),
        attempts=[attempt],
    )
    call_log.record_call_result(session, result, price_snapshot=_snapshot(price))
    session.commit()
    row = session.get(models.ModelCall, attempt.call_id)
    assert row.is_system is True and row.user_id is None

    # 直接 ORM 插入违反归属互斥：is_system 且带 user_id → CHECK 拒绝
    factory = get_session_factory()
    bad = factory()
    try:
        bad.add(models.ModelCall(
            id=str(uuid.uuid4()), attempt_no=1, purpose="connection_test",
            user_id=user.id, is_system=True,  # 混合归属（真实用户，专测 CHECK 而非外键）
            provider_id=provider.id, provider_revision_id=revision.id,
            provider_revision_no=1, model="deepseek-v4.1-flash",
            status="succeeded", started_at=datetime(2026, 11, 2),
            usage_complete=False,
        ))
        # MySQL 将 CHECK 违反（errno 3819）包装为 OperationalError
        with pytest.raises((IntegrityError, OperationalError)):
            bad.commit()
    finally:
        bad.rollback()
        bad.close()


def test_summarize_by_currency(env):
    session, provider, revision, price, cny_price, user = env
    usd = make_attempt(STATUS_SUCCEEDED, attempt_no=1, usage={
        "prompt_tokens": 100, "completion_tokens": 50, "total_tokens": 150,
        "prompt_cache_hit_tokens": 10, "prompt_cache_miss_tokens": 90,
    })
    r1 = ModelCallResult(pinned=make_pinned(provider, revision, price),
                         context=CallContext(purpose="chat", user_id=user.id), attempts=[usd])
    call_log.record_call_result(session, r1, price_snapshot=_snapshot(price))

    cny = make_attempt(STATUS_SUCCEEDED, attempt_no=1, usage={
        "prompt_tokens": 100, "completion_tokens": 50, "total_tokens": 150,
    })
    pinned_cny = PinnedModelConfig(
        provider_id=provider.id, provider_name=provider.name,
        revision_id=revision.id, revision_no=revision.revision_no,
        base_url=revision.base_url, model=revision.model,
        timeout_ms=revision.timeout_ms, max_retries=revision.max_retries,
        price_revision_id=cny_price.id,
    )
    r2 = ModelCallResult(pinned=pinned_cny,
                         context=CallContext(purpose="chat", user_id=user.id), attempts=[cny])
    call_log.record_call_result(session, r2, price_snapshot=_snapshot(cny_price))

    incomplete = make_attempt(STATUS_CANCELLED, attempt_no=1, usage={
        "prompt_tokens": 40, "completion_tokens": 5, "total_tokens": 45,
        "prompt_cache_hit_tokens": 0, "prompt_cache_miss_tokens": 40,
    })
    r3 = ModelCallResult(pinned=make_pinned(provider, revision, price),
                         context=CallContext(purpose="chat", user_id=user.id), attempts=[incomplete])
    call_log.record_call_result(session, r3, price_snapshot=_snapshot(price))
    session.commit()

    rows = session.execute(
        select(models.ModelCall).where(models.ModelCall.provider_id == provider.id)
    ).scalars().all()
    summary = call_log.summarize_amounts(rows)
    assert set(summary) == {"USD", "CNY"}
    # USD：两条，一条不完整 → final 待确定，known = 两笔合计
    usd_expected = ((Fraction(10) * Fraction("0.006") + Fraction(90) * Fraction("0.30")
                     + Fraction(50) * Fraction("1.20")) / 1_000_000
                    + (Fraction(0) * Fraction("0.006") + Fraction(40) * Fraction("0.30")
                       + Fraction(5) * Fraction("1.20")) / 1_000_000)
    assert summary["USD"]["count"] == 2 and summary["USD"]["incomplete"] == 1
    assert summary["USD"]["final"] is None
    assert summary["USD"]["known"] == usd_expected
    # CNY：一条完整 → final 确定（uniform：100*2 + 50*8）/1M
    assert summary["CNY"]["count"] == 1 and summary["CNY"]["incomplete"] == 0
    assert summary["CNY"]["final"] == (Fraction(100) * Fraction(2) + Fraction(50) * Fraction(8)) / 1_000_000


def test_summarize_all_unknown_returns_unknown_not_zero(env):
    """F5/问题 5（持久化接口）：汇总里没有任何非空已知金额时 known 是未知
    （None），不是确定的零——API 层 None 一律渲染待确定。"""
    session, provider, revision, price, _cny, user = env
    result = ModelCallResult(
        pinned=make_pinned(provider, revision, price),
        context=CallContext(purpose="chat", user_id=user.id),
        attempts=[make_attempt(STATUS_CANCELLED, attempt_no=1, usage=None)])
    call_log.record_call_result(session, result, price_snapshot=_snapshot(price))
    session.commit()

    rows = session.execute(
        select(models.ModelCall).where(models.ModelCall.provider_id == provider.id)
    ).scalars().all()
    summary = call_log.summarize_amounts(rows)
    assert summary["USD"]["count"] == 1 and summary["USD"]["incomplete"] == 1
    assert summary["USD"]["known"] is None  # RED：当前返回 Fraction(0)
    assert summary["USD"]["final"] is None


def test_summarize_mixed_real_zero_and_unknown_keeps_observed_zero(env):
    """F5/问题 5：真实零（完整且 0 金额）与全未知混合——已知部分保持观测到的
    零，最终金额因存在不完整行仍待确定。"""
    session, provider, revision, price, _cny, user = env
    # 真实零：完整（含缓存分类）且计价结果为 0
    zero = make_attempt(STATUS_SUCCEEDED, attempt_no=1, usage={
        "prompt_tokens": 0, "completion_tokens": 0, "total_tokens": 0,
        "prompt_cache_hit_tokens": 0, "prompt_cache_miss_tokens": 0})
    unknown = make_attempt(STATUS_CANCELLED, attempt_no=1, usage=None)
    call_log.record_call_result(
        session, ModelCallResult(pinned=make_pinned(provider, revision, price),
                                 context=CallContext(purpose="chat", user_id=user.id),
                                 attempts=[zero]),
        price_snapshot=_snapshot(price))
    call_log.record_call_result(
        session, ModelCallResult(pinned=make_pinned(provider, revision, price),
                                 context=CallContext(purpose="chat", user_id=user.id),
                                 attempts=[unknown]),
        price_snapshot=_snapshot(price))
    session.commit()

    rows = session.execute(
        select(models.ModelCall).where(models.ModelCall.provider_id == provider.id)
    ).scalars().all()
    summary = call_log.summarize_amounts(rows)
    assert summary["USD"]["count"] == 2 and summary["USD"]["incomplete"] == 1
    assert summary["USD"]["known"] == Fraction(0)  # 真实观测零保持零
    assert summary["USD"]["final"] is None
