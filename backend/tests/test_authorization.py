"""P01-05 客户范围授权单元测试（不触网；order_id 白名单经注入的 fetch 推导）。"""

import asyncio

import pytest

from app.modules.tools.authorization import (
    ActorScope,
    actor_conditions,
    get_actor_scope,
    resolve_request_actor,
    unrestricted_actor,
)
from app.modules.tools.data_catalog import get_resource
from app.modules.tools.query_database import (
    QueryDatabaseInput,
    QueryPermissionDenied,
    QueryFilter,
    translate_query,
)

ORDERS = get_resource("demo-business", "orders")
DETAILS = get_resource("demo-business", "order_details")
CUSTOMERS = get_resource("demo-business", "customers")
PRODUCTS = get_resource("demo-business", "products")


def scope(user: str) -> ActorScope:
    s = get_actor_scope(user)
    assert s is not None
    return s


def test_scopes_are_disjoint_and_anchored():
    a, b = scope("user-a"), scope("user-b")
    assert a.customer_ids == {1, 3, 4, 27}  # 27 = Company AA（订单 30）
    assert b.customer_ids == {6, 7, 8}
    assert not (a.customer_ids & b.customer_ids)
    assert get_actor_scope("user-c") is None


def test_customer_scope_conditions_by_resource():
    a = scope("user-a")
    conds = asyncio.run(actor_conditions(ORDERS, a))
    assert [(c.field, c.op.value, c.value) for c in conds] == [("customer_id", "in", [1, 3, 4, 27])]
    conds = asyncio.run(actor_conditions(CUSTOMERS, a))
    assert conds[0].field == "id" and conds[0].value == [1, 3, 4, 27]
    conds = asyncio.run(actor_conditions(PRODUCTS, a))
    assert conds == []  # 商品为全局目录数据
    conds = asyncio.run(actor_conditions(ORDERS, unrestricted_actor()))
    assert conds == []


def test_tickets_scoped_but_inventory_global():
    from app.modules.tools.data_catalog import get_resource

    tickets = get_resource("demo-business", "tickets")
    inventory = get_resource("demo-business", "inventory_snapshot")
    b = scope("user-b")
    conds = asyncio.run(actor_conditions(tickets, b))
    assert conds[0].field == "customer_id" and conds[0].value == [6, 7, 8]
    conds = asyncio.run(actor_conditions(inventory, b))
    assert conds == []  # 库存快照为全局只读


def test_order_details_whitelist_from_fetch():
    a = scope("user-a")

    async def fake_fetch(actor: ActorScope):
        assert actor is a
        return frozenset({30, 57, 11})

    conds = asyncio.run(actor_conditions(DETAILS, a, fetch_order_ids=fake_fetch))
    assert conds[0].field == "order_id" and conds[0].value == [11, 30, 57]
    # 已缓存后不再触发 fetch
    conds2 = asyncio.run(actor_conditions(DETAILS, a, fetch_order_ids=fake_fetch))
    assert conds2[0].value == [11, 30, 57]


def test_scope_fail_closed_on_oversize_or_empty():
    big = ActorScope(user="x", customer_ids=frozenset(range(1, 52)))
    with pytest.raises(QueryPermissionDenied, match="fail-closed"):
        asyncio.run(actor_conditions(ORDERS, big))
    empty = ActorScope(user="x", customer_ids=frozenset())
    with pytest.raises(QueryPermissionDenied, match="为空"):
        asyncio.run(actor_conditions(ORDERS, empty))
    oversize_orders = ActorScope(user="x", customer_ids={1}, order_ids=frozenset(range(1, 52)))
    with pytest.raises(QueryPermissionDenied, match="fail-closed"):
        asyncio.run(actor_conditions(DETAILS, oversize_orders))


def test_user_filter_cannot_override_scope_and_combines():
    a = scope("user-a")
    conds = asyncio.run(actor_conditions(ORDERS, a))
    inp = QueryDatabaseInput(
        datasource="demo-business",
        resource="orders",
        filters=[QueryFilter(field="customer_id", op="eq", value=6)],  # 越权指向 B 的客户
    )
    _, _, params, _, _ = translate_query(inp, extra_conditions=conds)
    # 授权条件与用户条件 AND 拼接：交集语义，不会互相覆盖
    assert params["filter"] == "customer_id==6;customer_id=in=(1,3,4,27)"


def test_missing_actor_rejected():
    from app.modules.tools.query_database import run_query_database

    inp = QueryDatabaseInput(datasource="demo-business", resource="orders")
    with pytest.raises(QueryPermissionDenied, match="缺少调用者"):
        asyncio.run(run_query_database(inp))


class _FakeRequest:
    def __init__(self, headers: dict[str, str]):
        self.headers = headers


def test_debug_header_resolution():
    # 测试环境 APP_ENV 缺省为 development，调试头可用（键用标准大小写，与 Starlette Headers 一致）
    req = _FakeRequest({"X-Debug-User": "user-a"})
    actor = resolve_request_actor(req)
    assert actor.customer_ids == {1, 3, 4, 27}
    req_none = _FakeRequest({})
    assert resolve_request_actor(req_none).unrestricted
    req_unknown = _FakeRequest({"X-Debug-User": "mallory"})
    with pytest.raises(QueryPermissionDenied):
        resolve_request_actor(req_unknown)
