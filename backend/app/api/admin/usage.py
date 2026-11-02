"""管理端用量查询（P04-08）：近期模型调用计量 + 按币种精确汇总。

展示规则（P04-07 落地）：final_amount 仅完整且计价时非 NULL；NULL 一律
渲染为"待确定"，绝不渲染确定的 0。响应不含 content/tool_calls/usage_raw
（业务内容不出现在计量视图），金额为精确小数字符串（由 Fraction 换算）。
"""

from __future__ import annotations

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
        "started_at": row.started_at.isoformat() if row.started_at else None,
        "finished_at": row.finished_at.isoformat() if row.finished_at else None,
        "first_chunk_latency_ms": row.first_chunk_latency_ms,
        "created_at": row.created_at.isoformat() if row.created_at else None,
    }


@router.get("")
def list_model_calls(
    limit: int = Query(default=50, ge=1, le=200),
    admin: identity_models.User = Depends(require_admin_session),
) -> dict:
    """近期计量行（新在前）与全量按币种精确汇总（展示层入口）。"""
    with session_scope() as session:
        rows = list(session.execute(
            select(models.ModelCall).order_by(models.ModelCall.created_at.desc(),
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
        summary_rows = list(session.execute(select(models.ModelCall)).scalars())
        summary: dict[str, dict] = {}
        for currency, stats in call_log.summarize_amounts(summary_rows).items():
            label = "未知币种" if currency == "UNKNOWN" else currency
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
        return {"calls": calls, "summary": summary}
