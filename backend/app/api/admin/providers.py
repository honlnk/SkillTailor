"""管理端 Provider API（P04-03：保存、连接测试、明确切换）。

纪律（计划 §5 P04-03）：
- 保存（新配置修订/价格修订）不自动切换，切换必须显式调用 /switch；
- 不做自动故障转移；
- 连接测试覆盖基础响应与结构化工具调用（connection_test.py），结果不含
  任何凭据；测试请求归属系统管理（P04-05 起随 model_calls 计量）；
- 响应视图永不包含 api_key_ciphertext 或明文 Key（revision_public_fields）。

P09-07 起写操作（新建/配置修订/价格修订/切换）成败均落 admin_audit_log；
连接测试是只读探测且已随 model_calls 计量留痕，不重复落审计。
"""

from __future__ import annotations

from decimal import Decimal

from fastapi import APIRouter, Depends
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.infrastructure.db import session_scope
from app.infrastructure.errors import AppError, NotFoundError, ValidationAppError
from app.infrastructure.security import require_admin_session
from app.modules.audit import service as audit
from app.modules.identity import models as identity_models
from app.modules.models import call_log, chat_runner, connection_test, provider_service as svc
from app.modules.models.model_entry import CallContext, ModelCallResult, PinnedModelConfig

router = APIRouter(prefix="/providers")


class CreateProviderBody(BaseModel):
    name: str = Field(min_length=1, max_length=64)
    kind: str = Field(pattern="^(deepseek)$")


class SaveConfigRevisionBody(BaseModel):
    base_url: str = Field(min_length=1, max_length=255)
    model: str = Field(min_length=1, max_length=128)
    timeout_ms: int = Field(default=120000, gt=0, le=600000)
    max_retries: int = Field(default=2, ge=0, le=10)
    """仅本次保存请求携带；落库为密文，响应永不回显。"""
    api_key: str | None = Field(default=None, min_length=8, max_length=256)
    note: str | None = Field(default=None, max_length=255)


class SavePriceRevisionBody(BaseModel):
    model: str = Field(min_length=1, max_length=128)
    currency: str = Field(min_length=3, max_length=3)
    unit_tokens: int = Field(gt=0)
    input_mode: str = Field(pattern="^(uniform|cache_split)$")
    input_price: Decimal | None = Field(default=None, ge=0)
    output_price: Decimal | None = Field(default=None, ge=0)
    cache_hit_price: Decimal | None = Field(default=None, ge=0)
    cache_miss_price: Decimal | None = Field(default=None, ge=0)
    note: str | None = Field(default=None, max_length=255)


class SwitchBody(BaseModel):
    provider_revision_id: str = Field(min_length=1)
    price_revision_id: str = Field(min_length=1)


class ConnectionTestBody(BaseModel):
    revision_id: str = Field(min_length=1)


@router.post("", status_code=201)
def create_provider(
    body: CreateProviderBody,
    admin: identity_models.User = Depends(require_admin_session),
) -> dict:
    try:
        with session_scope() as session:
            provider = svc.create_provider(session, name=body.name, kind=body.kind)
            view = _provider_view(session, provider)
        audit.record(actor=admin, action="provider.create",
                     target_type="provider", target_id=provider.id,
                     target_label=provider.name, ok=True,
                     detail={"kind": provider.kind})
        return view
    except ValueError as exc:
        err = ValidationAppError(str(exc))
        audit.record(actor=admin, action="provider.create",
                     target_type="provider", target_id="",
                     target_label=body.name, ok=False, error=err,
                     detail={"kind": body.kind})
        raise err from exc


@router.get("")
def list_providers(admin: identity_models.User = Depends(require_admin_session)) -> dict:
    with session_scope() as session:
        providers = list(session.execute(select(svc.models.Provider)).scalars())
        return {"providers": [_provider_view(session, p) for p in providers],
                "current": _current_view(session)}


@router.post("/{provider_id}/config-revisions", status_code=201)
def save_config_revision(
    provider_id: str,
    body: SaveConfigRevisionBody,
    admin: identity_models.User = Depends(require_admin_session),
) -> dict:
    """保存新配置修订：不自动切换（当前指针保持不变）。"""
    try:
        with session_scope() as session:
            revision = svc.add_config_revision(
                session,
                provider_id=provider_id,
                base_url=body.base_url,
                model=body.model,
                timeout_ms=body.timeout_ms,
                max_retries=body.max_retries,
                api_key=body.api_key,
                note=body.note,
                created_by=admin.id,
            )
            provider = session.get(svc.models.Provider, provider_id)
            view = {"revision": svc.revision_public_fields(revision),
                    "switched": False}
        audit.record(actor=admin, action="provider.config_revision",
                     target_type="provider", target_id=provider_id,
                     target_label=(provider.name if provider else None),
                     ok=True,
                     detail={"revision_no": revision.revision_no,
                             "model": revision.model})
        return view
    except ValueError as exc:
        err = _as_app_error(exc)
        audit.record(actor=admin, action="provider.config_revision",
                     target_type="provider", target_id=provider_id,
                     ok=False, error=err, detail={"model": body.model})
        raise err from exc


@router.post("/{provider_id}/price-revisions", status_code=201)
def save_price_revision(
    provider_id: str,
    body: SavePriceRevisionBody,
    admin: identity_models.User = Depends(require_admin_session),
) -> dict:
    """保存新价格修订：不自动切换；修改价格不改历史（旧修订原样保留）。"""
    try:
        with session_scope() as session:
            revision = svc.add_price_revision(
                session,
                provider_id=provider_id,
                model=body.model,
                currency=body.currency,
                unit_tokens=body.unit_tokens,
                input_mode=body.input_mode,
                input_price=body.input_price,
                output_price=body.output_price,
                cache_hit_price=body.cache_hit_price,
                cache_miss_price=body.cache_miss_price,
                note=body.note,
                created_by=admin.id,
            )
            provider = session.get(svc.models.Provider, provider_id)
            view = {"price_revision": _price_revision_view(revision),
                    "switched": False}
        audit.record(actor=admin, action="provider.price_revision",
                     target_type="provider", target_id=provider_id,
                     target_label=(provider.name if provider else None),
                     ok=True,
                     detail={"revision_no": revision.revision_no,
                             "model": revision.model,
                             "currency": revision.currency,
                             "unit_tokens": revision.unit_tokens,
                             "input_mode": revision.input_mode})
        return view
    except ValueError as exc:
        err = ValidationAppError(str(exc))
        audit.record(actor=admin, action="provider.price_revision",
                     target_type="provider", target_id=provider_id,
                     ok=False, error=err, detail={"model": body.model})
        raise err from exc


@router.post("/switch")
def switch_selection(
    body: SwitchBody,
    admin: identity_models.User = Depends(require_admin_session),
) -> dict:
    """明确切换当前指针（同 Provider 且模型一致才允许）。"""
    try:
        with session_scope() as session:
            svc.set_selection(
                session,
                provider_revision_id=body.provider_revision_id,
                price_revision_id=body.price_revision_id,
                updated_by=admin.id,
            )
            current = svc.get_current(session)
            view = _current_view(session)
        audit.record(actor=admin, action="provider.switch",
                     target_type="provider", target_id=current.provider.id,
                     target_label=current.provider.name, ok=True,
                     detail={"provider_revision_id": body.provider_revision_id,
                             "price_revision_id": body.price_revision_id,
                             "provider_revision_no": current.revision.revision_no,
                             "price_revision_no": current.price_revision.revision_no})
        return view
    except ValueError as exc:
        err = ValidationAppError(str(exc))
        audit.record(actor=admin, action="provider.switch",
                     target_type="provider", target_id=body.provider_revision_id,
                     ok=False, error=err,
                     detail={"provider_revision_id": body.provider_revision_id,
                             "price_revision_id": body.price_revision_id})
        raise err from exc


@router.post("/{provider_id}/connection-test")
def connection_test_revision(
    provider_id: str,
    body: ConnectionTestBody,
    admin: identity_models.User = Depends(require_admin_session),
) -> dict:
    """对已保存配置修订执行真实连接测试（基础响应 + 结构化工具调用）。

    每次实际请求计量入 model_calls：归属系统管理（is_system，不带普通
    用户），价格快照未知 → 金额待确定，不显示确定零（P04-07）。
    """
    with session_scope() as session:
        revision = session.get(svc.models.ProviderRevision, body.revision_id)
        if revision is None or revision.provider_id != provider_id:
            raise NotFoundError("provider revision not found")
        provider = session.get(svc.models.Provider, provider_id)
        api_key = svc.resolve_api_key(session, revision)
        revision_view = svc.revision_public_fields(revision)
        provider_name = provider.name if provider is not None else ""
    # 测试在事务外执行（网络耗时不可持锁）
    try:
        result = connection_test.run_connection_test(revision, api_key)
    except connection_test.ConnectionTestError as exc:
        raise ValidationAppError(str(exc)) from exc
    # 计量落库：归属系统管理，不混入普通用户
    pinned = PinnedModelConfig(
        provider_id=provider_id, provider_name=provider_name,
        revision_id=revision.id, revision_no=revision.revision_no,
        base_url=revision.base_url, model=revision.model,
        timeout_ms=revision.timeout_ms, max_retries=revision.max_retries,
        price_revision_id=None,
    )
    metered = ModelCallResult(
        pinned=pinned,
        context=CallContext(purpose="connection_test", is_system=True),
        attempts=chat_runner.attempts_from_connection_test(result.get("requests", [])),
    )
    with session_scope() as session:
        recorded = call_log.record_call_result(session, metered, price_snapshot=None)
    return {
        "revision": revision_view,
        "result": result,
        # 契约（AdminConnectionTestResult）与页面在顶层读 tested_at；
        # 内核把它放在 result 内，这里提升到顶层（P10-01 界面核对修复）。
        "tested_at": result.get("tested_at"),
        "attribution": "system_admin",
        "actor_user_id": admin.id,
        "recorded_calls": len(recorded),
    }


def _as_app_error(exc: ValueError) -> AppError:
    """服务层 ValueError → HTTP 错误（not found / 校验失败）。"""
    message = str(exc)
    if "not found" in message:
        return NotFoundError(message)
    return ValidationAppError(message)


def _price_revision_view(row: svc.models.PriceRevision) -> dict:
    return {
        "price_revision_id": row.id,
        "revision_no": row.revision_no,
        "model": row.model,
        "currency": row.currency,
        "unit_tokens": row.unit_tokens,
        "input_mode": row.input_mode,
        "input_price": str(row.input_price) if row.input_price is not None else None,
        "output_price": str(row.output_price) if row.output_price is not None else None,
        "cache_hit_price": str(row.cache_hit_price) if row.cache_hit_price is not None else None,
        "cache_miss_price": str(row.cache_miss_price) if row.cache_miss_price is not None else None,
        "note": row.note,
        "created_by": row.created_by,
        "created_at": row.created_at.isoformat() if row.created_at else None,
    }


def _provider_view(session: Session, provider: svc.models.Provider) -> dict:
    revisions = list(session.execute(
        select(svc.models.ProviderRevision)
        .where(svc.models.ProviderRevision.provider_id == provider.id)
        .order_by(svc.models.ProviderRevision.revision_no)
    ).scalars())
    prices = list(session.execute(
        select(svc.models.PriceRevision)
        .where(svc.models.PriceRevision.provider_id == provider.id)
        .order_by(svc.models.PriceRevision.revision_no)
    ).scalars())
    return {
        "provider_id": provider.id,
        "name": provider.name,
        "kind": provider.kind,
        "config_revisions": [svc.revision_public_fields(r) for r in revisions],
        "price_revisions": [_price_revision_view(p) for p in prices],
    }


def _current_view(session: Session) -> dict:
    current = svc.get_current(session)
    return {
        "provider_id": current.provider.id,
        "provider_name": current.provider.name,
        "provider_revision": svc.revision_public_fields(current.revision),
        "price_revision": _price_revision_view(current.price_revision),
    }
