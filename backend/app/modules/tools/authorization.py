"""测试用户客户范围授权（P01-05）。

显式映射：user-a → 客户 {1,3,4,27}（含 Company AA / 订单 30，即 O1001 演示锚点），
user-b → 客户 {6,7,8}，两个集合不相交。范围条件由服务端编译成强制过滤，
经 run_query_database(actor=...) 以 extra_conditions 注入——与用户 filters 结构性 AND，
用户无法通过筛选、字段选取或关联资源（明细按 order_id 白名单、客户按 id 白名单）绕过。

order_details 没有 customer_id 列：其范围条件 = 该 scope 名下订单 id 集合（order_id in 白名单）。
白名单经网关按 scoped orders 查询推导并缓存（northwind 静态只读）；集合规模超过
in 列表上限时 fail-closed（403），绝不静默截断白名单。

P03 身份认证落地后，actor 从会话解析；当前开发环境允许管理端调试头 X-Debug-User
模拟 A/B（仅 APP_ENV=development 且用户已登记时生效，否则无头请求 = 管理台不受限路径）。
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Callable

from app.infrastructure.config import get_settings
from app.modules.tools.data_catalog import ResourceSpec
from app.modules.tools.query_database import (
    IN_LIST_MAX,
    QueryDatabaseInput,
    QueryFilter,
    QueryPermissionDenied,
    FilterOp,
    run_query_database,
)

# 测试用户 → 客户集合（显式授权映射；Northwind 客户 1–8 分布实测于 P01-01/P01-05）
_USER_CUSTOMER_MAP: dict[str, tuple[int, ...]] = {
    "user-a": (1, 3, 4, 27),  # Company A/C/D + Company AA（订单 30、57）
    "user-b": (6, 7, 8),  # Company F/G/H
}

USER_SCOPE_DESCRIPTIONS = {
    "user-a": "测试用户 A：客户 1(Company A)、3(Company C)、4(Company D)、27(Company AA，含 30 号订单)",
    "user-b": "测试用户 B：客户 6(Company F)、7(Company G)、8(Company H)",
}


@dataclass
class ActorScope:
    user: str
    customer_ids: frozenset[int]
    unrestricted: bool = False
    description: str = ""
    registered: bool = False  # 仅 get_actor_scope/unrestricted 工厂产出 True
    # order_id 白名单缓存（None = 尚未推导；推导失败不缓存）
    order_ids: frozenset[int] | None = field(default=None, repr=False)


_UNRESTRICTED = ActorScope(
    user="admin-debug",
    customer_ids=frozenset(),
    unrestricted=True,
    description="管理台/调试不受限路径",
    registered=True,
)


def unrestricted_actor() -> ActorScope:
    return _UNRESTRICTED


def get_actor_scope(user: str) -> ActorScope | None:
    customers = _USER_CUSTOMER_MAP.get(user)
    if customers is None:
        return None
    return ActorScope(
        user=user,
        customer_ids=frozenset(customers),
        description=USER_SCOPE_DESCRIPTIONS[user],
        registered=True,
    )


def resolve_request_actor(request) -> ActorScope:
    """管理端调试入口的身份解析：开发环境 X-Debug-User 模拟 A/B，缺省为不受限管理路径。"""
    user = request.headers.get("X-Debug-User")
    if not user:
        return unrestricted_actor()
    if get_settings().env != "development":
        raise QueryPermissionDenied("调试身份头仅限开发环境", detail="X-Debug-User")
    scope = get_actor_scope(user)
    if scope is None:
        raise QueryPermissionDenied("未知调试身份", detail="X-Debug-User")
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
        if fetch_order_ids is not None:
            ids = actor.order_ids if actor.order_ids is not None else await fetch_order_ids(actor)
        else:
            ids = await ensure_order_ids(actor)
        return [_in_condition("order_id", ids)]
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


# 进程内缓存：northwind 只读静态；重置数据由 P01-09 初始化脚本连同进程一起重启
_ORDER_IDS_CACHE: dict[str, frozenset[int]] = {}


async def ensure_order_ids(actor: ActorScope) -> frozenset[int]:
    cached = _ORDER_IDS_CACHE.get(actor.user)
    if cached is not None:
        actor.order_ids = cached
        return cached
    if actor.order_ids is None:
        actor.order_ids = await _derive_order_ids(actor)
    _ORDER_IDS_CACHE[actor.user] = actor.order_ids
    return actor.order_ids
