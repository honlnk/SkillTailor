"""客户范围授权单元测试（P01-05 建立；P03-04 起范围以身份表为事实源，不触网）。

order_id 白名单经注入的 fetch 推导；用户由 identity 服务创建（真实 MySQL 行）。
"""

from __future__ import annotations

import asyncio
import uuid

import pytest
from sqlalchemy import delete, select

from app.infrastructure.db import get_session_factory
from app.modules.identity import models, service
from app.modules.tools.authorization import (
    ActorScope,
    actor_conditions,
    get_actor_scope,
    invalidate_actor_cache,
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

ACTOR_PW = "authz-pass-123456"


@pytest.fixture()
def actors():
    session = get_session_factory()()
    prefix = f"t-authz-{uuid.uuid4().hex[:8]}"
    a, _ = service.create_user(
        session, actor_role=models.ROLE_ADMIN, username=f"{prefix}-a",
        password=ACTOR_PW, customer_ids=(1, 3, 4, 27),
    )
    b, _ = service.create_user(
        session, actor_role=models.ROLE_ADMIN, username=f"{prefix}-b",
        password=ACTOR_PW, customer_ids=(6, 7, 8),
    )
    yield session, prefix, a.id, b.id
    ids = list(
        session.execute(
            select(models.User.id).where(models.User.username.like(f"{prefix}%"))
        ).scalars()
    )
    if ids:
        session.execute(delete(models.AuthSession).where(models.AuthSession.user_id.in_(ids)))
        session.execute(
            delete(models.UserCustomerScope).where(models.UserCustomerScope.user_id.in_(ids))
        )
        session.execute(delete(models.User).where(models.User.id.in_(ids)))
    session.commit()
    session.close()
    for uid in ids:
        invalidate_actor_cache(uid)


def scope(user_id: str) -> ActorScope:
    s = get_actor_scope(user_id)
    assert s is not None
    return s


def test_scopes_resolve_from_identity_table(actors):
    session, prefix, id_a, id_b = actors
    a, b = scope(id_a), scope(id_b)
    assert a.customer_ids == {1, 3, 4, 27}  # 27 = Company AA（订单 30）
    assert b.customer_ids == {6, 7, 8}
    assert not (a.customer_ids & b.customer_ids)
    assert get_actor_scope(uuid.uuid4().hex) is None  # 未知用户 fail-closed


def test_scope_resolution_rules(actors):
    session, prefix, id_a, id_b = actors
    # 管理员 → 不受限
    admin, _ = service.create_user(
        session, actor_role=models.ROLE_ADMIN, username=f"{prefix}-adm",
        password=ACTOR_PW, role=models.ROLE_ADMIN,
    )
    s = get_actor_scope(admin.id)
    assert s is not None and s.unrestricted
    # 空白名单普通用户 → None（无授权即拒绝）
    empty, _ = service.create_user(
        session, actor_role=models.ROLE_ADMIN, username=f"{prefix}-empty", password=ACTOR_PW,
    )
    assert get_actor_scope(empty.id) is None
    # 停用用户 → None
    session.execute(
        models.User.__table__.update()
        .where(models.User.id == id_a)
        .values(status=models.STATUS_DISABLED)
    )
    session.commit()
    assert get_actor_scope(id_a) is None
    session.execute(
        models.User.__table__.update()
        .where(models.User.id == id_a)
        .values(status=models.STATUS_ACTIVE)
    )
    session.commit()


def test_scope_replace_updates_resolution_and_cache(actors):
    session, prefix, id_a, id_b = actors
    scope(id_a)  # 触发一次解析（缓存顺序无关，替换后必须反映新范围）
    service.replace_customer_scope(session, user_id=id_a, customer_ids=(1, 27))
    session.commit()
    assert get_actor_scope(id_a).customer_ids == {1, 27}


def test_customer_scope_conditions_by_resource(actors):
    session, prefix, id_a, id_b = actors
    a = scope(id_a)
    conds = asyncio.run(actor_conditions(ORDERS, a))
    assert [(c.field, c.op.value, c.value) for c in conds] == [("customer_id", "in", [1, 3, 4, 27])]
    conds = asyncio.run(actor_conditions(CUSTOMERS, a))
    assert conds[0].field == "id" and conds[0].value == [1, 3, 4, 27]
    conds = asyncio.run(actor_conditions(PRODUCTS, a))
    assert conds == []  # 商品为全局目录数据
    conds = asyncio.run(actor_conditions(ORDERS, unrestricted_actor()))
    assert conds == []


def test_tickets_scoped_but_inventory_global(actors):
    session, prefix, id_a, id_b = actors
    tickets = get_resource("demo-business", "tickets")
    inventory = get_resource("demo-business", "inventory_snapshot")
    b = scope(id_b)
    conds = asyncio.run(actor_conditions(tickets, b))
    assert conds[0].field == "customer_id" and conds[0].value == [6, 7, 8]
    conds = asyncio.run(actor_conditions(inventory, b))
    assert conds == []  # 库存快照为全局只读


def test_order_details_whitelist_from_fetch(actors):
    session, prefix, id_a, id_b = actors
    a = scope(id_a)
    fetched: list[frozenset] = []

    async def fake_fetch(actor: ActorScope):
        fetched.append(actor.customer_ids)
        return frozenset({30, 57, 11})

    conds = asyncio.run(actor_conditions(DETAILS, a, fetch_order_ids=fake_fetch))
    assert conds[0].field == "order_id" and conds[0].value == [11, 30, 57]
    # 已缓存后不再触发 fetch
    conds2 = asyncio.run(actor_conditions(DETAILS, scope(id_a), fetch_order_ids=fake_fetch))
    assert conds2[0].value == [11, 30, 57] and len(fetched) == 1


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


def test_user_filter_cannot_override_scope_and_combines(actors):
    session, prefix, id_a, id_b = actors
    a = scope(id_a)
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
