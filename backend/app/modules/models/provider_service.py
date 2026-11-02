"""Provider 服务层：修订创建、指针切换与当前配置读取。

不可变纪律：本模块对 provider_revisions / price_revisions 只有 INSERT，
没有任何 UPDATE/DELETE 路径；“修改”一律产生新修订 + 更新指针。
价格字段在入库前经 usage_billing.PriceSnapshot 校验，保证库内任何一行
价格修订都能还原为内核可用的快照。
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass
from decimal import Decimal

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.modules.models import keycrypto
from app.modules.models import provider_models as models
from app.modules.models.usage_billing import PriceSnapshot

SELECTION_ROW_ID = 1

# 预置模板（迁移 p04 种子行使用同一组值，保持一致）
TEMPLATE_NAME = "deepseek"
TEMPLATE_BASE_URL = "https://api.deepseek.com"
TEMPLATE_MODEL = "deepseek-flash"
TEMPLATE_TIMEOUT_MS = 120_000
TEMPLATE_MAX_RETRIES = 2
TEMPLATE_CURRENCY = "USD"
TEMPLATE_UNIT_TOKENS = 1_000_000
TEMPLATE_INPUT_MODE = models.INPUT_MODE_CACHE_SPLIT


@dataclass(frozen=True)
class CurrentSelection:
    provider: models.Provider
    revision: models.ProviderRevision
    price_revision: models.PriceRevision
    price_snapshot: PriceSnapshot


def new_id() -> str:
    return str(uuid.uuid4())


def create_provider(session: Session, *, name: str, kind: str) -> models.Provider:
    name = (name or "").strip()
    if not name or len(name) > 64:
        raise ValueError("provider name must be 1-64 chars")
    if kind not in models.PROVIDER_KINDS:
        raise ValueError(f"unsupported provider kind: {kind}")
    if session.execute(select(models.Provider).where(models.Provider.name == name)).scalar_one_or_none():
        raise ValueError(f"provider name already exists: {name}")
    provider = models.Provider(id=new_id(), name=name, kind=kind)
    session.add(provider)
    session.flush()
    return provider


def _next_revision_no(session: Session, model_cls, provider_id: str) -> int:
    current = session.execute(
        select(func.max(model_cls.revision_no)).where(model_cls.provider_id == provider_id)
    ).scalar_one_or_none()
    return (current or 0) + 1


def add_config_revision(
    session: Session,
    *,
    provider_id: str,
    base_url: str,
    model: str,
    timeout_ms: int,
    max_retries: int,
    api_key: str | None = None,
    note: str | None = None,
    created_by: str | None = None,
) -> models.ProviderRevision:
    """新建配置修订；api_key 只在服务端加密后落库（P04-02），明文不返回不落日志。"""
    if not session.get(models.Provider, provider_id):
        raise ValueError(f"provider not found: {provider_id}")
    base_url = (base_url or "").strip()
    model = (model or "").strip()
    if not base_url.startswith(("http://", "https://")) or len(base_url) > 255:
        raise ValueError("base_url must be an http(s) URL")
    if not model or len(model) > 128:
        raise ValueError("model must be 1-128 chars")
    if type(timeout_ms) is not int or timeout_ms <= 0:
        raise ValueError("timeout_ms must be a positive int")
    if type(max_retries) is not int or not 0 <= max_retries <= 10:
        raise ValueError("max_retries must be an int in [0, 10]")
    ciphertext = None
    fingerprint = None
    if api_key is not None:
        ciphertext = keycrypto.encrypt_api_key(api_key)
        fingerprint = keycrypto.key_fingerprint(api_key)
    revision = models.ProviderRevision(
        id=new_id(),
        provider_id=provider_id,
        revision_no=_next_revision_no(session, models.ProviderRevision, provider_id),
        base_url=base_url,
        model=model,
        timeout_ms=timeout_ms,
        max_retries=max_retries,
        api_key_ciphertext=ciphertext,
        key_fingerprint=fingerprint,
        note=note,
        created_by=created_by,
    )
    session.add(revision)
    session.flush()
    return revision


def _validated_snapshot(
    *,
    snapshot_id: str,
    currency: str,
    unit_tokens: int,
    input_mode: str,
    input_price: Decimal | None,
    output_price: Decimal | None,
    cache_hit_price: Decimal | None,
    cache_miss_price: Decimal | None,
) -> PriceSnapshot:
    """入库前经内核 PriceSnapshot 校验；cache_split 必须给出分项价，uniform 必须给出输入价。"""
    if input_mode == models.INPUT_MODE_UNIFORM and input_price is None:
        raise ValueError("uniform mode requires input_price")
    if input_mode == models.INPUT_MODE_CACHE_SPLIT and (cache_hit_price is None or cache_miss_price is None):
        raise ValueError("cache_split mode requires cache_hit_price and cache_miss_price")
    return PriceSnapshot(
        snapshot_id=snapshot_id,
        currency=currency,
        unit_tokens=unit_tokens,
        input_mode=input_mode,
        input_price=input_price,
        output_price=output_price,
        cache_hit_price=cache_hit_price,
        cache_miss_price=cache_miss_price,
    )


def add_price_revision(
    session: Session,
    *,
    provider_id: str,
    model: str,
    currency: str,
    unit_tokens: int,
    input_mode: str,
    input_price: Decimal | None = None,
    output_price: Decimal | None = None,
    cache_hit_price: Decimal | None = None,
    cache_miss_price: Decimal | None = None,
    note: str | None = None,
    created_by: str | None = None,
) -> models.PriceRevision:
    if not session.get(models.Provider, provider_id):
        raise ValueError(f"provider not found: {provider_id}")
    model = (model or "").strip()
    if not model or len(model) > 128:
        raise ValueError("model must be 1-128 chars")
    revision = models.PriceRevision(
        id=new_id(),
        provider_id=provider_id,
        revision_no=_next_revision_no(session, models.PriceRevision, provider_id),
        model=model,
        currency=currency,
        unit_tokens=unit_tokens,
        input_mode=input_mode,
        input_price=input_price,
        output_price=output_price,
        cache_hit_price=cache_hit_price,
        cache_miss_price=cache_miss_price,
        note=note,
        created_by=created_by,
    )
    # 校验失败则不落库（未 flush 的对象直接丢弃）
    _validated_snapshot(
        snapshot_id=revision.id,
        currency=currency,
        unit_tokens=unit_tokens,
        input_mode=input_mode,
        input_price=input_price,
        output_price=output_price,
        cache_hit_price=cache_hit_price,
        cache_miss_price=cache_miss_price,
    )
    session.add(revision)
    session.flush()
    return revision


def snapshot_from_row(row: models.PriceRevision) -> PriceSnapshot:
    return _validated_snapshot(
        snapshot_id=row.id,
        currency=row.currency,
        unit_tokens=row.unit_tokens,
        input_mode=row.input_mode,
        input_price=row.input_price,
        output_price=row.output_price,
        cache_hit_price=row.cache_hit_price,
        cache_miss_price=row.cache_miss_price,
    )


def set_selection(
    session: Session,
    *,
    provider_revision_id: str,
    price_revision_id: str,
    updated_by: str | None = None,
) -> models.ProviderSelection:
    """切换当前指针：要求配置修订与价格修订属于同一 Provider 且模型一致。"""
    revision = session.get(models.ProviderRevision, provider_revision_id)
    price = session.get(models.PriceRevision, price_revision_id)
    if revision is None or price is None:
        raise ValueError("provider_revision or price_revision not found")
    if revision.provider_id != price.provider_id:
        raise ValueError("revision and price belong to different providers")
    if revision.model != price.model:
        raise ValueError("revision model does not match price model")
    pointer = session.get(models.ProviderSelection, SELECTION_ROW_ID)
    if pointer is None:
        pointer = models.ProviderSelection(id=SELECTION_ROW_ID)
        session.add(pointer)
    pointer.provider_id = revision.provider_id
    pointer.provider_revision_id = revision.id
    pointer.price_revision_id = price.id
    pointer.updated_by = updated_by
    session.flush()
    return pointer


def get_current(session: Session) -> CurrentSelection:
    pointer = session.get(models.ProviderSelection, SELECTION_ROW_ID)
    if pointer is None:
        raise ValueError("provider selection pointer missing (run migrations / seed template)")
    provider = session.get(models.Provider, pointer.provider_id)
    revision = session.get(models.ProviderRevision, pointer.provider_revision_id)
    price_revision = session.get(models.PriceRevision, pointer.price_revision_id)
    if provider is None or revision is None or price_revision is None:
        raise ValueError("provider selection pointer is dangling")
    return CurrentSelection(
        provider=provider,
        revision=revision,
        price_revision=price_revision,
        price_snapshot=snapshot_from_row(price_revision),
    )


def resolve_api_key(session: Session, revision: models.ProviderRevision) -> str | None:
    """受控读取：仅供统一模型调用入口（P04-04）与连接测试（P04-03）使用。

    返回明文只存在于调用栈内；不得写入日志、响应、checkpoint 或事件。
    未配置 Key 返回 None（调用方按无凭据失败处理，绝不降级为空 Key 请求）。
    """
    if revision.api_key_ciphertext is None:
        return None
    return keycrypto.decrypt_api_key(revision.api_key_ciphertext)


def revision_public_fields(revision: models.ProviderRevision) -> dict:
    """管理台/用户侧可见字段：绝不包含密文与明文 Key（P04-02 不回传凭据）。"""
    return {
        "revision_id": revision.id,
        "revision_no": revision.revision_no,
        "base_url": revision.base_url,
        "model": revision.model,
        "timeout_ms": revision.timeout_ms,
        "max_retries": revision.max_retries,
        "has_api_key": revision.api_key_ciphertext is not None,
        "key_fingerprint": revision.key_fingerprint,
        "note": revision.note,
        "created_by": revision.created_by,
        "created_at": revision.created_at.isoformat() if revision.created_at else None,
    }
