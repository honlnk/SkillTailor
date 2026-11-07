"""客户范围授权（P01-05 建立，P03-04 起以身份表为唯一事实源）。

ActorScope 由 `user_customer_scopes`（管理员经用户维护 API/服务层写入）解析：
普通用户 → 客户白名单；管理员 → 不受限（管理台路径）；用户不存在或停用 →
None（调用方 fail-closed 拒绝）。范围条件由服务端编译成强制过滤，经
run_query_database(actor=...) 以 extra_conditions 注入——与用户 filters 结构性 AND，
用户无法通过筛选、字段选取或关联资源（明细按 order_id 白名单、客户按 id 白名单）绕过。

order_details 没有 customer_id 列：其范围条件 = 该 scope 名下订单 id 集合（order_id in 白名单）。
白名单经网关按 scoped orders 查询推导并缓存；集合规模超过 in 列表上限时
fail-closed（403），绝不静默截断白名单。客户范围被替换后须调 invalidate_actor_cache。
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Callable

from sqlalchemy import select

from app.infrastructure.db import session_scope
from app.infrastructure.errors import PermissionDeniedError
from app.modules.tools.data_catalog import ResourceSpec
from app.modules.tools.query_database import (
    IN_LIST_MAX,
    QueryDatabaseInput,
    QueryFilter,
    QueryPermissionDenied,
    FilterOp,
    run_query_database,
)


@dataclass
class ActorScope:
    user: str  # 用户 id（users.id）
    customer_ids: frozenset[int]
    unrestricted: bool = False
    description: str = ""
    registered: bool = False  # 仅 get_actor_scope/unrestricted 工厂产出 True
    # 授权版本（users.authorization_version）：客户范围/状态变化即递增；
    # 执行上下文与订单白名单缓存都按它隔离（P21/F1）
    authorization_version: int = 1
    # order_id 白名单缓存（None = 尚未推导；推导失败不缓存）
    order_ids: frozenset[int] | None = field(default=None, repr=False)


_UNRESTRICTED = ActorScope(
    user="admin-console",
    customer_ids=frozenset(),
    unrestricted=True,
    description="管理台不受限路径",
    registered=True,
)


def unrestricted_actor() -> ActorScope:
    return _UNRESTRICTED


def get_actor_scope(user_id: str) -> ActorScope | None:
    """按用户 id 从身份表解析正式授权范围（P03-04：替代 P01/P02 静态测试映射）。

    - 用户不存在或非 active → None（fail-closed）；
    - 管理员角色 → 不受限；
    - 普通用户 → user_customer_scopes 白名单；空白名单同样返回 None（无授权即拒绝）。
    """
    from app.modules.identity import models as identity

    with session_scope() as db:
        row = db.execute(
            select(identity.User.username, identity.User.role,
                   identity.User.status, identity.User.authorization_version)
            .where(identity.User.id == user_id)
        ).first()
        if row is None or row.status != identity.STATUS_ACTIVE:
            return None
        if row.role == identity.ROLE_ADMIN:
            return ActorScope(
                user=user_id,
                customer_ids=frozenset(),
                unrestricted=True,
                description=f"管理员 {row.username}",
                registered=True,
                authorization_version=row.authorization_version,
            )
        customers = frozenset(
            db.execute(
                select(identity.UserCustomerScope.customer_id)
                .where(identity.UserCustomerScope.user_id == user_id)
            ).scalars()
        )
        if not customers:
            return None
        return ActorScope(
            user=user_id,
            customer_ids=customers,
            description=f"{row.username}: {len(customers)} 个授权客户",
            registered=True,
            authorization_version=row.authorization_version,
        )


def require_actor_scope(user_id: str) -> ActorScope:
    """解析执行上下文，不可解析（不存在/停用/无授权范围）即 403 fail-closed。

    P03-05 起新请求入口与各复查点共用：用户不存在、账号停用或客户范围为空
    都拿不到执行上下文——授权的失效延迟最长为一次请求。
    """
    scope = get_actor_scope(user_id)
    if scope is None:
        raise PermissionDeniedError(
            "用户不存在、已停用或无授权范围", detail="actor_unresolvable"
        )
    return scope


def _in_condition(column: str, ids: frozenset[int]) -> QueryFilter:
    ordered = sorted(ids)
    if not ordered:
        raise QueryPermissionDenied("授权范围为空，拒绝查询")
    if len(ordered) > IN_LIST_MAX:
        raise QueryPermissionDenied(
            "授权范围超出 in 列表上限，拒绝查询（fail-closed）", detail=f"{column}: {len(ordered)}"
        )
    return QueryFilter(field=column, op=FilterOp.IN, value=ordered)


def customer_scope_conditions(resource: ResourceSpec, actor: ActorScope) -> list[QueryFilter]:
    """按客户维度限定的资源；商品与库存快照为全局只读目录数据。"""
    if actor.unrestricted:
        return []
    if resource.name == "orders":
        return [_in_condition("customer_id", actor.customer_ids)]
    if resource.name in ("customers", "tickets"):
        return [_in_condition("id" if resource.name == "customers" else "customer_id", actor.customer_ids)]
    return []  # products / inventory_snapshot 等非客户维度资源


async def actor_conditions(
    resource: ResourceSpec,
    actor: ActorScope,
    *,
    fetch_order_ids: Callable[[ActorScope], "object"] | None = None,
) -> list[QueryFilter]:
    """编译 actor 在指定资源上的强制过滤条件（由 query_database 入口调用；fetch_order_ids 仅供测试注入）。"""
    if actor.unrestricted:
        return []
    if resource.name == "order_details":
        if actor.order_ids is None:
            cached = _ORDER_IDS_CACHE.get(_order_cache_key(actor))
            if cached is not None:
                actor.order_ids = cached
            elif fetch_order_ids is not None:
                ids = await fetch_order_ids(actor)
                actor.order_ids = ids
                _store_order_ids(actor, ids)
            else:
                await ensure_order_ids(actor)
        return [_in_condition("order_id", actor.order_ids)]
    return customer_scope_conditions(resource, actor)


async def _derive_order_ids(actor: ActorScope) -> frozenset[int]:
    """经网关推导 scope 名下全部订单 id。适配器入口会为 orders 自动编译客户范围条件。"""
    result = await run_query_database(
        QueryDatabaseInput(
            datasource="demo-business",
            resource="orders",
            fields=["id"],
            limit=200,  # 当前数据全集 48 单；超限即 fail-closed
        ),
        actor=actor,
    )
    if result.page.truncated:
        raise QueryPermissionDenied("授权订单集合过大，拒绝查询（fail-closed）", detail="orders>200")
    return frozenset(int(row["id"]) for row in result.data)


# 进程内缓存：键 =（用户, 授权版本, 当前客户范围），值 = 推导出的订单白名单。
# 不能仅按用户标识命中——改权只清当前进程，独立 Worker 会沿用旧范围（P21）。
# 版本随身份表同事务递增：任何进程改权后重新解析即拿到新键、重新推导；
# 同一用户仅保留最新版本的缓存项，字典不随历史版本增长。
# 本进程失效调用（invalidate_actor_cache）只是内存优化，不承担跨进程正确性。
_ORDER_IDS_CACHE: dict[tuple[str, int, frozenset[int]], frozenset[int]] = {}


def _order_cache_key(actor: ActorScope) -> tuple[str, int, frozenset[int]]:
    return (actor.user, actor.authorization_version, actor.customer_ids)


def _store_order_ids(actor: ActorScope, ids: frozenset[int]) -> None:
    key = _order_cache_key(actor)
    for stale in [k for k in _ORDER_IDS_CACHE
                  if k[0] == actor.user and k != key]:
        _ORDER_IDS_CACHE.pop(stale, None)
    _ORDER_IDS_CACHE[key] = ids


async def ensure_order_ids(actor: ActorScope) -> frozenset[int]:
    cached = _ORDER_IDS_CACHE.get(_order_cache_key(actor))
    if cached is not None:
        actor.order_ids = cached
        return cached
    if actor.order_ids is None:
        actor.order_ids = await _derive_order_ids(actor)
    _store_order_ids(actor, actor.order_ids)
    return actor.order_ids


def invalidate_actor_cache(user_id: str) -> None:
    """客户范围替换/账号状态变化后清除该用户本进程的订单白名单缓存。"""
    for key in [k for k in _ORDER_IDS_CACHE if k[0] == user_id]:
        _ORDER_IDS_CACHE.pop(key, None)
