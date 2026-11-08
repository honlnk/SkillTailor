"""P01-03 资源目录完整性单元测试（不依赖数据库）。"""

from app.modules.tools.data_catalog import (
    DATASOURCES,
    FilterOp,
    FieldType,
    GATEWAY_FETCH_LIMIT,
    get_datasource,
    get_resource,
    iter_enabled_resources,
)


def test_catalog_registers_demo_business():
    ds = get_datasource("demo-business")
    assert ds is not None
    assert ds.engine == "db2rest" and ds.db_id == "db"
    assert [r.name for r in ds.resources] == [
        "orders",
        "order_details",
        "customers",
        "products",
        "inventory_snapshot",
        "tickets",
    ]


def test_enabled_resources_cover_p0107_demo_data():
    enabled = {r.name for _, r in iter_enabled_resources()}
    # P01-07 后 inventory_snapshot/tickets 已从占位翻转为可用
    assert enabled == {
        "orders", "order_details", "customers", "products", "inventory_snapshot", "tickets",
    }
    inv = get_resource("demo-business", "inventory_snapshot")
    tik = get_resource("demo-business", "tickets")
    assert inv.db_schema == "skilltailor_demo" and inv.available
    assert tik.db_schema == "skilltailor_demo" and tik.available
    assert len(inv.fields) == 6 and len(tik.fields) == 8
    # 快照口径字段必须存在且可筛选
    assert {f.name for f in inv.fields} >= {"product_id", "unit", "available_quantity", "snapshot_time"}


def test_unknown_entries_rejected_by_lookup():
    assert get_datasource("mysql://evil") is None
    assert get_resource("demo-business", "users") is None
    assert get_resource("skilltailor", "orders") is None
    assert get_resource("demo-business", "orders; drop") is None


def test_operator_sets_by_type():
    orders = get_resource("demo-business", "orders")
    assert FilterOp.IN in orders.field("id").allowed_ops()
    assert FilterOp.LIKE not in orders.field("id").allowed_ops()
    # 非空主键不提供空值判断
    assert FilterOp.IS_NULL not in orders.field("id").allowed_ops()
    # 可空 datetime 提供空值判断，但无 like/in
    ops = orders.field("order_date").allowed_ops()
    assert FilterOp.IS_NULL in ops and FilterOp.GTE in ops
    assert FilterOp.LIKE not in ops and FilterOp.IN not in ops
    customers = get_resource("demo-business", "customers")
    ops = customers.field("company").allowed_ops()
    assert {FilterOp.EQ, FilterOp.NE, FilterOp.IN, FilterOp.LIKE} <= ops
    assert FilterOp.GT not in ops


def test_text_fields_not_filterable_or_sortable():
    orders = get_resource("demo-business", "orders")
    notes = orders.field("notes")
    assert notes.type is FieldType.TEXT and not notes.filterable and not notes.sortable
    assert notes.allowed_ops() == frozenset()


def test_binary_and_unwanted_columns_not_exposed():
    for name, resource in (
        ("orders", get_resource("demo-business", "orders")),
        ("order_details", get_resource("demo-business", "order_details")),
        ("customers", get_resource("demo-business", "customers")),
        ("products", get_resource("demo-business", "products")),
    ):
        assert resource is not None
        exposed = {f.name for f in resource.fields}
        assert "attachments" not in exposed, f"{name} 暴露了二进制列"
    # 与 information_schema 实测列数一致（排除 attachments）
    assert len(get_resource("demo-business", "orders").fields) == 20
    assert len(get_resource("demo-business", "order_details").fields) == 10
    assert len(get_resource("demo-business", "customers").fields) == 17
    assert len(get_resource("demo-business", "products").fields) == 13


def test_pagination_and_timeout_caps():
    for _, r in iter_enabled_resources():
        assert 0 < r.default_limit <= r.max_limit <= GATEWAY_FETCH_LIMIT
        assert r.max_offset >= 0
        ds = DATASOURCES[r and "demo-business"]
        assert r.timeout_ms <= ds.request_timeout_cap_ms


def test_default_sort_is_sortable_field():
    for _, r in iter_enabled_resources():
        field = r.field(r.default_sort)
        assert field is not None and field.sortable
        assert r.default_sort_dir in ("asc", "desc")


def test_catalog_json_serializable_for_tool_schema():
    for ds in DATASOURCES.values():
        dumped = ds.model_dump(mode="json")
        assert dumped["alias"] == ds.alias
        assert isinstance(dumped["resources"], list)
