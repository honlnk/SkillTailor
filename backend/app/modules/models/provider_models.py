"""Provider 数据模型：providers、provider_revisions、price_revisions、provider_selection。

规则（架构文档“模型与费用”）：
- 连接配置和价格分别修订；修订行不可变，只插入新行，任何代码路径不得 UPDATE。
- provider_selection 是单行指针（id 恒为 1，数据库 CHECK 强制），指向具体的
  配置修订与价格修订；“当前选择”由指针决定，不能用“最新一条”隐式决定。
- 新任务固定指针指向的配置修订，价格按每次调用发生时从指针取定并快照落库
  （P04-05 model_calls）；修改价格不改历史。
- api_key_ciphertext 只存密文（P04-02 加密）；key_fingerprint 供管理页显示
  “已配置 Key”而不泄露内容。密文不进入 checkpoint、事件或日志。
"""

from __future__ import annotations

import datetime as dt
from decimal import Decimal

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    JSON,
    Numeric,
    String,
    UniqueConstraint,
    func,
)
from sqlalchemy.orm import Mapped, mapped_column

from app.infrastructure.db import Base

# 注册 created_by/updated_by 外键指向的 users 表（导入即加入同一 Base 元数据）
from app.modules.identity import models as _identity_models  # noqa: E402,F401

# 首版只支持 DeepSeek 及其兼容协议（架构文档“模型调用与费用”）
PROVIDER_KINDS = ("deepseek",)

INPUT_MODE_UNIFORM = "uniform"
INPUT_MODE_CACHE_SPLIT = "cache_split"
INPUT_MODES = (INPUT_MODE_UNIFORM, INPUT_MODE_CACHE_SPLIT)


class Provider(Base):
    __tablename__ = "providers"

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    """显示名，唯一；如 deepseek。"""
    name: Mapped[str] = mapped_column(String(64), nullable=False)
    """协议种类：决定调用适配器与 usage 归一化协议；首版仅 deepseek。"""
    kind: Mapped[str] = mapped_column(String(32), nullable=False)
    created_at: Mapped[dt.datetime] = mapped_column(DateTime, nullable=False, server_default=func.now())
    updated_at: Mapped[dt.datetime] = mapped_column(DateTime, nullable=False, server_default=func.now(), onupdate=func.now())

    __table_args__ = (
        UniqueConstraint("name", name="uq_providers_name"),
        CheckConstraint("kind IN ('deepseek')", name="ck_providers_kind"),
    )


class ProviderRevision(Base):
    """不可变连接配置修订：编辑 Provider 产生新修订，旧修订永久保留。"""

    __tablename__ = "provider_revisions"

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    provider_id: Mapped[str] = mapped_column(String(36), ForeignKey("providers.id"), nullable=False)
    """同一 Provider 内递增的修订号。"""
    revision_no: Mapped[int] = mapped_column(Integer, nullable=False)
    base_url: Mapped[str] = mapped_column(String(255), nullable=False)
    model: Mapped[str] = mapped_column(String(128), nullable=False)
    timeout_ms: Mapped[int] = mapped_column(Integer, nullable=False)
    max_retries: Mapped[int] = mapped_column(Integer, nullable=False)
    """P04-02 起存加密密文（Base64 文本）；模板行与未配置 Key 为 NULL。"""
    api_key_ciphertext: Mapped[str | None] = mapped_column(String(1024), nullable=True)
    """密文摘要指纹（不泄露内容），供管理页显示是否已配置 Key。"""
    key_fingerprint: Mapped[str | None] = mapped_column(String(64), nullable=True)
    note: Mapped[str | None] = mapped_column(String(255), nullable=True)
    created_by: Mapped[str | None] = mapped_column(String(36), ForeignKey("users.id"), nullable=True)
    created_at: Mapped[dt.datetime] = mapped_column(DateTime, nullable=False, server_default=func.now())

    __table_args__ = (
        UniqueConstraint("provider_id", "revision_no", name="uq_provider_revisions_no"),
        CheckConstraint("revision_no >= 1", name="ck_provider_revisions_no"),
        CheckConstraint("timeout_ms > 0", name="ck_provider_revisions_timeout"),
        CheckConstraint("max_retries >= 0", name="ck_provider_revisions_retries"),
        Index("ix_provider_revisions_provider", "provider_id"),
    )


class PriceRevision(Base):
    """不可变价格修订：价格按调用发生时选定，快照进 model_calls，不改历史。"""

    __tablename__ = "price_revisions"

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    provider_id: Mapped[str] = mapped_column(String(36), ForeignKey("providers.id"), nullable=False)
    revision_no: Mapped[int] = mapped_column(Integer, nullable=False)
    """价格适用的模型名；与配置修订的 model 对应。"""
    model: Mapped[str] = mapped_column(String(128), nullable=False)
    currency: Mapped[str] = mapped_column(String(3), nullable=False)
    """计价单位 token 数，如 1000000（每百万 token 价格）。"""
    unit_tokens: Mapped[int] = mapped_column(Integer, nullable=False)
    """uniform=统一输入价；cache_split=缓存命中/未命中分项。"""
    input_mode: Mapped[str] = mapped_column(String(16), nullable=False)
    input_price: Mapped[Decimal | None] = mapped_column(Numeric(24, 12), nullable=True)
    output_price: Mapped[Decimal | None] = mapped_column(Numeric(24, 12), nullable=True)
    cache_hit_price: Mapped[Decimal | None] = mapped_column(Numeric(24, 12), nullable=True)
    cache_miss_price: Mapped[Decimal | None] = mapped_column(Numeric(24, 12), nullable=True)
    note: Mapped[str | None] = mapped_column(String(255), nullable=True)
    created_by: Mapped[str | None] = mapped_column(String(36), ForeignKey("users.id"), nullable=True)
    created_at: Mapped[dt.datetime] = mapped_column(DateTime, nullable=False, server_default=func.now())

    __table_args__ = (
        UniqueConstraint("provider_id", "revision_no", name="uq_price_revisions_no"),
        CheckConstraint("revision_no >= 1", name="ck_price_revisions_no"),
        CheckConstraint("unit_tokens > 0", name="ck_price_revisions_unit"),
        CheckConstraint("input_mode IN ('uniform', 'cache_split')", name="ck_price_revisions_mode"),
        Index("ix_price_revisions_provider", "provider_id"),
    )


class ProviderSelection(Base):
    """单行当前选中指针：恒定 id=1，指向具体的配置修订与价格修订。"""

    __tablename__ = "provider_selection"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=False)
    provider_id: Mapped[str] = mapped_column(String(36), ForeignKey("providers.id"), nullable=False)
    provider_revision_id: Mapped[str] = mapped_column(String(36), ForeignKey("provider_revisions.id"), nullable=False)
    price_revision_id: Mapped[str] = mapped_column(String(36), ForeignKey("price_revisions.id"), nullable=False)
    updated_by: Mapped[str | None] = mapped_column(String(36), ForeignKey("users.id"), nullable=True)
    updated_at: Mapped[dt.datetime] = mapped_column(DateTime, nullable=False, server_default=func.now(), onupdate=func.now())

    __table_args__ = (
        CheckConstraint("id = 1", name="ck_provider_selection_single_row"),
    )


class ModelCall(Base):
    """单次实际模型请求的计量记录（P04-05）。

    一次逻辑调用可能含多次重试，每次实际请求一行（id=唯一调用 ID，主键即
    唯一约束——重复保存同一次请求由数据库去重，不用纯函数重复计算代替幂等）。
    usage 经内核归一化后逐列快照；价格按调用发生时快照逐列保存；金额存内核
    Amount 的分子/分母整数字符串（精确有理数，展示层再取小数）。不完整调用
    （中断/取消/usage 缺失/价格缺失）final_amount 为 NULL，绝不落确定的零。
    """

    __tablename__ = "model_calls"

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    """尝试序号：1 起，重试递增（重试是真实新请求，分别计量）。"""
    attempt_no: Mapped[int] = mapped_column(Integer, nullable=False)
    """用途：chat / workflow / auxiliary / connection_test 等。"""
    purpose: Mapped[str] = mapped_column(String(32), nullable=False)
    """普通用户（归属账目）；系统调用（连接测试）为 NULL。"""
    user_id: Mapped[str | None] = mapped_column(String(36), ForeignKey("users.id"), nullable=True)
    """系统管理归属（连接测试），不混入普通用户账目。"""
    is_system: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    """逻辑任务/运行标识。"""
    task_ref: Mapped[str | None] = mapped_column(String(128), nullable=True)
    """逻辑步骤标识（追踪用；多次实际请求不共用计量键）。"""
    step_ref: Mapped[str | None] = mapped_column(String(128), nullable=True)
    provider_id: Mapped[str] = mapped_column(String(36), ForeignKey("providers.id"), nullable=False)
    provider_revision_id: Mapped[str] = mapped_column(String(36), ForeignKey("provider_revisions.id"), nullable=False)
    provider_revision_no: Mapped[int] = mapped_column(Integer, nullable=False)
    """价格快照来源的价格修订；价格未知（待确定金额）为 NULL。"""
    price_revision_id: Mapped[str | None] = mapped_column(String(36), nullable=True)
    """实际请求的模型名（任务固定修订上的 model）。"""
    model: Mapped[str] = mapped_column(String(128), nullable=False)
    """供应商响应的模型名（审计用）。"""
    responded_model: Mapped[str | None] = mapped_column(String(128), nullable=True)
    """succeeded / failed / cancelled / timeout。"""
    status: Mapped[str] = mapped_column(String(16), nullable=False)
    error_code: Mapped[str | None] = mapped_column(String(32), nullable=True)
    started_at: Mapped[dt.datetime] = mapped_column(DateTime, nullable=False)
    finished_at: Mapped[dt.datetime | None] = mapped_column(DateTime, nullable=True)
    first_chunk_latency_ms: Mapped[int | None] = mapped_column(Integer, nullable=True)
    # ---- usage 归一化快照（内核 Usage）----
    input_tokens: Mapped[int | None] = mapped_column(Integer, nullable=True)
    output_tokens: Mapped[int | None] = mapped_column(Integer, nullable=True)
    total_tokens: Mapped[int | None] = mapped_column(Integer, nullable=True)
    cache_hit_tokens: Mapped[int | None] = mapped_column(Integer, nullable=True)
    cache_miss_tokens: Mapped[int | None] = mapped_column(Integer, nullable=True)
    usage_complete: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    """归一化问题清单（逗号连接），如 usage_missing,usage_not_final。"""
    usage_issues: Mapped[str | None] = mapped_column(String(255), nullable=True)
    usage_raw: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    # ---- 价格快照（内核 PriceSnapshot 逐列）----
    price_currency: Mapped[str | None] = mapped_column(String(3), nullable=True)
    price_unit_tokens: Mapped[int | None] = mapped_column(Integer, nullable=True)
    price_input_mode: Mapped[str | None] = mapped_column(String(16), nullable=True)
    price_input_price: Mapped[Decimal | None] = mapped_column(Numeric(24, 12), nullable=True)
    price_output_price: Mapped[Decimal | None] = mapped_column(Numeric(24, 12), nullable=True)
    price_cache_hit_price: Mapped[Decimal | None] = mapped_column(Numeric(24, 12), nullable=True)
    price_cache_miss_price: Mapped[Decimal | None] = mapped_column(Numeric(24, 12), nullable=True)
    # ---- 金额（内核 Amount：Fraction 分子/分母整数字符串）----
    """确定金额：仅当用量与价格完整可计（无 issues）时非 NULL。"""
    final_amount_numerator: Mapped[str | None] = mapped_column(String(64), nullable=True)
    final_amount_denominator: Mapped[str | None] = mapped_column(String(64), nullable=True)
    """已知部分金额：可计组件的精确合计（待确定时仍可见已知部分）。"""
    known_amount_numerator: Mapped[str | None] = mapped_column(String(64), nullable=True)
    known_amount_denominator: Mapped[str | None] = mapped_column(String(64), nullable=True)
    """计费问题清单（待确定金额的原因），如 price_snapshot_missing。"""
    amount_issues: Mapped[str | None] = mapped_column(String(255), nullable=True)
    """供应商请求/块 ID（追踪用）。"""
    request_id: Mapped[str | None] = mapped_column(String(128), nullable=True)
    created_at: Mapped[dt.datetime] = mapped_column(DateTime, nullable=False, server_default=func.now())

    __table_args__ = (
        CheckConstraint("attempt_no >= 1", name="ck_model_calls_attempt"),
        CheckConstraint("status IN ('succeeded', 'failed', 'cancelled', 'timeout')", name="ck_model_calls_status"),
        CheckConstraint(
            "(is_system = 1 AND user_id IS NULL) OR (is_system = 0 AND user_id IS NOT NULL)",
            name="ck_model_calls_attribution",
        ),
        Index("ix_model_calls_user_created", "user_id", "created_at"),
        Index("ix_model_calls_provider_revision", "provider_revision_id"),
        Index("ix_model_calls_task", "task_ref"),
    )
