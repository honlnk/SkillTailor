"""model_calls 落库服务（P04-05）。

把统一模型入口（model_entry.ModelCallResult.attempts，每次实际请求一条）
逐条写入 model_calls：

- usage 经内核 normalize_usage 归一化（协议 deepseek_chat）后逐列快照；
  attempt 未成功时 usage 即使部分存在也记 usage_not_final（不完整）。
- 价格按调用发生时的 PriceSnapshot 逐列快照，金额用内核 calculate_cost 的
  Amount（Fraction 分子/分母整数字符串）持久化；有任一 issue 时 final_amount
  为 NULL（待确定），known_amount 保留可计部分——绝不把不完整记成确定的零。
- 归属：普通用户调用记 user_id；系统调用（连接测试）is_system=1 且 user_id
  为 NULL，数据库 CHECK 强制两者互斥，不混入普通用户账目。
- 幂等：id 即唯一调用 ID（主键唯一约束）。重复保存同一次请求在保存点内
  冲突回退并返回已有行——数据库约束是去重机制，不用纯函数重复计算代替。
"""

from __future__ import annotations

from datetime import timezone
from fractions import Fraction
from typing import Iterable

from sqlalchemy.exc import IntegrityError

from app.modules.models.model_entry import (
    STATUS_SUCCEEDED,
    AttemptRecord,
    CallContext,
    ModelCallResult,
    PinnedModelConfig,
)
from app.modules.models.provider_models import ModelCall
from app.modules.models.usage_billing import (
    Amount,
    PriceSnapshot,
    calculate_cost,
    normalize_usage,
)

# 首版唯一协议：DeepSeek 兼容 chat/completions
CALL_PROTOCOL = "deepseek_chat"

AMOUNT_ISSUE_PRICE_MISSING = "price_snapshot_missing"


def _naive_utc(value):
    """带时区时间统一转裸 UTC（MySQL DATETIME 无时区）。"""
    if value is not None and value.tzinfo is not None:
        return value.astimezone(timezone.utc).replace(tzinfo=None)
    return value


def _amount_columns(amount: Amount | None) -> dict:
    if amount is None:
        return {"numerator": None, "denominator": None}
    return {"numerator": str(amount.numerator), "denominator": str(amount.denominator)}


def build_call_row(
    attempt: AttemptRecord,
    *,
    context: CallContext,
    pinned: PinnedModelConfig,
    price_snapshot: PriceSnapshot | None,
) -> ModelCall:
    """把一个 attempt 归一化为 model_calls 行（不负责幂等写库）。"""
    usage = normalize_usage(
        attempt.usage,
        protocol=CALL_PROTOCOL,
        final=attempt.status == STATUS_SUCCEEDED,
    )
    cost = calculate_cost(usage, price_snapshot) if price_snapshot is not None else None

    final_cols = _amount_columns(cost.final_amount if cost is not None else None)
    known_cols = _amount_columns(cost.known_amount if cost is not None else None)

    return ModelCall(
        id=attempt.call_id,
        attempt_no=attempt.attempt_no,
        purpose=context.purpose,
        user_id=None if context.is_system else context.user_id,
        is_system=context.is_system,
        task_ref=context.task_ref,
        step_ref=attempt.step_ref if attempt.step_ref is not None else context.step_ref,
        provider_id=pinned.provider_id,
        provider_revision_id=pinned.revision_id,
        provider_revision_no=pinned.revision_no,
        price_revision_id=pinned.price_revision_id if price_snapshot is not None else None,
        model=pinned.model,
        responded_model=attempt.responded_model,
        status=attempt.status,
        error_code=attempt.error_code,
        started_at=_naive_utc(attempt.started_at),
        finished_at=_naive_utc(attempt.finished_at),
        first_chunk_latency_ms=(
            int(attempt.first_chunk_latency_ms) if attempt.first_chunk_latency_ms is not None else None
        ),
        input_tokens=usage.input_tokens,
        output_tokens=usage.output_tokens,
        total_tokens=usage.total_tokens,
        cache_hit_tokens=usage.cache_hit_tokens,
        cache_miss_tokens=usage.cache_miss_tokens,
        usage_complete=usage.complete,
        usage_issues=",".join(usage.issues) or None,
        usage_raw=attempt.usage,
        price_currency=price_snapshot.currency if price_snapshot is not None else None,
        price_unit_tokens=price_snapshot.unit_tokens if price_snapshot is not None else None,
        price_input_mode=price_snapshot.input_mode if price_snapshot is not None else None,
        price_input_price=price_snapshot.input_price if price_snapshot is not None else None,
        price_output_price=price_snapshot.output_price if price_snapshot is not None else None,
        price_cache_hit_price=price_snapshot.cache_hit_price if price_snapshot is not None else None,
        price_cache_miss_price=price_snapshot.cache_miss_price if price_snapshot is not None else None,
        final_amount_numerator=final_cols["numerator"],
        final_amount_denominator=final_cols["denominator"],
        known_amount_numerator=known_cols["numerator"],
        known_amount_denominator=known_cols["denominator"],
        amount_issues=(
            ",".join(cost.issues) if cost is not None else AMOUNT_ISSUE_PRICE_MISSING
        ) or None,
        request_id=attempt.request_id,
    )


def record_call_result(
    session,
    result: ModelCallResult,
    *,
    price_snapshot: PriceSnapshot | None = None,
) -> list[ModelCall]:
    """把一次逻辑调用的全部 attempt 逐条落库（重试分别计量）。

    同一 call_id 重复保存时由主键唯一约束去重：保存点内插入冲突即回退并
    返回既有行，不产生第二行计量。
    """
    rows: list[ModelCall] = []
    for attempt in result.attempts:
        existing = session.get(ModelCall, attempt.call_id)
        if existing is not None:
            # 同一次请求已计量：唯一约束已保证的既有行直接复用（幂等）
            rows.append(existing)
            continue
        row = build_call_row(
            attempt, context=result.context, pinned=result.pinned, price_snapshot=price_snapshot
        )
        try:
            with session.begin_nested():
                session.add(row)
                session.flush()
            rows.append(row)
        except IntegrityError:
            # 并发或本事务外已写入同一调用 ID：数据库唯一约束兜底去重
            existing = session.get(ModelCall, attempt.call_id)
            if existing is None:
                raise
            rows.append(existing)
    return rows


def row_final_amount(row: ModelCall) -> Fraction | None:
    """确定金额（完整可计才有）；不完整返回 None，调用方展示待确定。"""
    if row.final_amount_numerator is None or row.final_amount_denominator is None:
        return None
    return Fraction(int(row.final_amount_numerator), int(row.final_amount_denominator))


def row_known_amount(row: ModelCall) -> Fraction | None:
    if row.known_amount_numerator is None or row.known_amount_denominator is None:
        return None
    return Fraction(int(row.known_amount_numerator), int(row.known_amount_denominator))


def summarize_amounts(rows: Iterable[ModelCall]) -> dict[str, dict]:
    """按币种分别汇总（精确 Fraction）：final 仅当全部完整；known 是已观测
    可计部分的合计——整组没有任何非空已知金额时 known 为 None（未知），
    绝不落成确定的零（F5/问题 5，真实观测零保持零）。"""
    groups: dict[str, dict] = {}
    for row in rows:
        currency = row.price_currency or "UNKNOWN"
        g = groups.setdefault(currency, {"count": 0, "incomplete": 0, "final": None, "known": None})
        g["count"] += 1
        known = row_known_amount(row)
        if known is not None:
            g["known"] = known if g["known"] is None else g["known"] + known
        if row_final_amount(row) is None:
            g["incomplete"] += 1
    for g in groups.values():
        if g["incomplete"] == 0 and g["count"] > 0:
            g["final"] = g["known"]
    return groups
