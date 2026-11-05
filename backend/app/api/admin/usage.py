"""管理端用量查询（P04-08 建立，P09-03 加筛选）：近期模型调用计量 + 按币种精确汇总。

展示规则（P04-07 落地）：final_amount 仅完整且计价时非 NULL；NULL 一律
渲染为"待确定"，绝不渲染确定的 0。响应不含 content/tool_calls/usage_raw
（业务内容不出现在计量视图），金额为精确小数字符串（由 Fraction 换算）。

筛选（P09-03）：user_id/日期/Provider/模型/币种同时作用于明细页与汇总
（汇总在全量匹配行上计算，不受 limit 影响），币种汇总卡片可下钻——
currency=UNKNOWN 对应未计价行（price_currency NULL）。
"""

from __future__ import annotations

from datetime import date, datetime, time, timedelta
from decimal import Decimal, localcontext

from fastapi import APIRouter, Depends, Query
from sqlalchemy import select

from app.infrastructure.db import session_scope
from app.infrastructure.security import require_admin_session
from app.modules.identity import models as identity_models
from app.modules.models import call_log, provider_models as models

router = APIRouter(prefix="/model-calls")


def _decimal_string(numerator: str | None, denominator: str | None,
                    precision: int = 12) -> str | None:
    """内核 Amount 的 Fraction 精确换算为小数字符串；NULL 传递 NULL（待确定）。"""
    if numerator is None or denominator is None:
        return None
    with localcontext() as ctx:
        ctx.prec = precision
        value = Decimal(numerator) / Decimal(denominator)
    text = format(value, "f")
    if "." in text:
        text = text.rstrip("0").rstrip(".")
    return text or "0"


def _price_string(value) -> str | None:
    """价格快照列（Numeric 定长小数）转简洁小数字符串；NULL 传递 NULL（未计价）。"""
    if value is None:
        return None
    text = format(value, "f")
    if "." in text:
        text = text.rstrip("0").rstrip(".")
    return text or "0"


def _call_view(row: models.ModelCall, username: str | None, provider_name: str | None) -> dict:
    return {
        "call_id": row.id,
        "attempt_no": row.attempt_no,
        "purpose": row.purpose,
        "is_system": row.is_system,
        "user_id": row.user_id,
        "username": username,
        "provider_id": row.provider_id,
        "provider_name": provider_name,
        "provider_revision_no": row.provider_revision_no,
        "model": row.model,
        "responded_model": row.responded_model,
        "status": row.status,
        "error_code": row.error_code,
        "task_ref": row.task_ref,
        "step_ref": row.step_ref,
        "usage": {
            "input_tokens": row.input_tokens,
            "output_tokens": row.output_tokens,
            "total_tokens": row.total_tokens,
            "cache_hit_tokens": row.cache_hit_tokens,
            "cache_miss_tokens": row.cache_miss_tokens,
            "complete": row.usage_complete,
            "issues": row.usage_issues,
        },
        "amount": {
            "currency": row.price_currency,
            "final": _decimal_string(row.final_amount_numerator, row.final_amount_denominator),
            "known": _decimal_string(row.known_amount_numerator, row.known_amount_denominator),
            "issues": row.amount_issues,
        },
        # 当时价格快照（P09-04）：调用落库时钉住的单价，与金额同源；未计价行全 NULL
        "price": {
            "revision_id": row.price_revision_id,
            "currency": row.price_currency,
            "unit_tokens": row.price_unit_tokens,
            "input_mode": row.price_input_mode,
            "input_price": _price_string(row.price_input_price),
            "cache_hit_price": _price_string(row.price_cache_hit_price),
            "cache_miss_price": _price_string(row.price_cache_miss_price),
            "output_price": _price_string(row.price_output_price),
        },
        "started_at": row.started_at.isoformat() if row.started_at else None,
        "finished_at": row.finished_at.isoformat() if row.finished_at else None,
        "first_chunk_latency_ms": row.first_chunk_latency_ms,
        "created_at": row.created_at.isoformat() if row.created_at else None,
    }


def _filter_conditions(
    user_id: str | None, date_from: date | None, date_to: date | None,
    provider_id: str | None, model: str | None, currency: str | None,
) -> list:
    """筛选条件（明细与汇总共用）。日期按 UTC 解释（created_at 存储口径），date_to 含当日。"""
    conditions = []
    if user_id:
        # 系统调用（user_id NULL）不归属任何用户，按用户过滤时自然排除
        conditions.append(models.ModelCall.user_id == user_id)
    if date_from is not None:
        conditions.append(models.ModelCall.created_at >= datetime.combine(date_from, time.min))
    if date_to is not None:
        conditions.append(
            models.ModelCall.created_at < datetime.combine(date_to + timedelta(days=1), time.min))
    if provider_id:
        conditions.append(models.ModelCall.provider_id == provider_id)
    if model:
        conditions.append(models.ModelCall.model == model)
    if currency:
        if currency == "UNKNOWN":
            # 未计价行（无价格快照）汇总时归入"未知币种"，下钻用同一口径
            conditions.append(models.ModelCall.price_currency.is_(None))
        else:
            conditions.append(models.ModelCall.price_currency == currency)
    return conditions


@router.get("")
def list_model_calls(
    limit: int = Query(default=50, ge=1, le=200),
    user_id: str | None = Query(default=None),
    date_from: date | None = Query(default=None),
    date_to: date | None = Query(default=None),
    provider_id: str | None = Query(default=None),
    model: str | None = Query(default=None),
    currency: str | None = Query(default=None),
    admin: identity_models.User = Depends(require_admin_session),
) -> dict:
    """近期计量行（新在前）与同筛选范围内的按币种精确汇总（展示层入口）。

    汇总在全量匹配行上计算（不受 limit 影响）；filter_options.models 给出
    其余筛选条件下去重模型名（排除 model 自身，切换模型不塌缩下拉）。
    """
    conditions = _filter_conditions(user_id, date_from, date_to, provider_id, model, currency)
    base_conditions = _filter_conditions(user_id, date_from, date_to, provider_id, None, currency)
    with session_scope() as session:
        rows = list(session.execute(
            select(models.ModelCall).where(*conditions)
            .order_by(models.ModelCall.created_at.desc(),
                      models.ModelCall.started_at.desc())
            .limit(limit)).scalars())
        user_ids = {r.user_id for r in rows if r.user_id}
        usernames: dict[str, str] = {}
        if user_ids:
            usernames = dict(session.execute(
                select(identity_models.User.id, identity_models.User.username)
                .where(identity_models.User.id.in_(user_ids))).all())
        provider_ids = {r.provider_id for r in rows}
        provider_names: dict[str, str] = {}
        if provider_ids:
            provider_names = dict(session.execute(
                select(models.Provider.id, models.Provider.name)
                .where(models.Provider.id.in_(provider_ids))).all())
        calls = [_call_view(r, usernames.get(r.user_id), provider_names.get(r.provider_id))
                 for r in rows]
        summary_rows = list(session.execute(
            select(models.ModelCall).where(*conditions)).scalars())
        summary: dict[str, dict] = {}
        for currency_key, stats in call_log.summarize_amounts(summary_rows).items():
            label = "未知币种" if currency_key == "UNKNOWN" else currency_key
            summary[label] = {
                "count": stats["count"],
                "incomplete": stats["incomplete"],
                "final": _decimal_string(
                    str(stats["final"].numerator), str(stats["final"].denominator))
                if stats["final"] is not None else None,
                "known": _decimal_string(
                    str(stats["known"].numerator), str(stats["known"].denominator))
                if stats["known"] is not None else None,
            }
        model_options = list(session.execute(
            select(models.ModelCall.model).where(*base_conditions)
            .distinct().order_by(models.ModelCall.model)).scalars())
        return {"calls": calls, "summary": summary,
                "filter_options": {"models": model_options}}
