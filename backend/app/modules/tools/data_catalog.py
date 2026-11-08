"""服务端资源目录（P01-03）。

query_database 唯一合法的数据面：数据源别名、资源、字段、运算符、排序、分页与超时上限
都在此声明。目录之外的 datasource/resource/field 一律拒绝（P01-04 校验），
因此条目名称必须是纯小写标识符，字段清单来自 northwind 库 information_schema 实测。

占位资源 inventory_snapshot / tickets 在 P01-07 初始化合成 schema 后置为可用。
"""

from __future__ import annotations

import re
from enum import Enum
from typing import Iterable

from pydantic import BaseModel, ConfigDict

_IDENTIFIER = re.compile(r"^[a-z][a-z0-9_]*$")
# 别名仅用于目录精确查找，不拼接进网关请求，允许连字符
_ALIAS = re.compile(r"^[a-z][a-z0-9-]*$")

# 网关 DEFAULT_FETCH_LIMIT=200，是服务端裁剪之外的最后兜底
GATEWAY_FETCH_LIMIT = 200

# —— 网关实测的取值格式（P01-03 在线验证，P01-04 翻译层按此归一化）——
# datetime 列的 RSQL 值必须是 ISO LocalDateTime：YYYY-MM-DDTHH:MM:SS（仅日期会被网关 400 拒绝）
DATETIME_RSQL_FORMAT = "%Y-%m-%dT%H:%M:%S"
# is_null / is_not_null 翻译成 RSQL 时必须显式携带 true（裸形式 =isnull= 会被网关 400 拒绝）
NULL_OP_RSQL_VALUE = "true"
# like 走 SQL LIKE 语义，通配符 % 由服务端包裹（子串匹配），用户值中的 % 与 _ 需转义


class FieldType(str, Enum):
    INTEGER = "integer"
    NUMBER = "number"
    STRING = "string"
    TEXT = "text"  # 长文本：仅可选取，不可筛选、不可排序
    DATETIME = "datetime"


class FilterOp(str, Enum):
    EQ = "eq"
    NE = "ne"
    GT = "gt"
    GTE = "gte"
    LT = "lt"
    LTE = "lte"
    IN = "in"
    LIKE = "like"  # 子串匹配（含义见 docs/contracts/tools.md §3）
    IS_NULL = "is_null"
    IS_NOT_NULL = "is_not_null"


# 各字段类型默认可用的比较运算（目录层声明，P01-04 负责翻译成 RSQL）
TYPE_OPS: dict[FieldType, frozenset[FilterOp]] = {
    FieldType.INTEGER: frozenset(
        {FilterOp.EQ, FilterOp.NE, FilterOp.GT, FilterOp.GTE, FilterOp.LT, FilterOp.LTE, FilterOp.IN}
    ),
    FieldType.NUMBER: frozenset(
        {FilterOp.EQ, FilterOp.NE, FilterOp.GT, FilterOp.GTE, FilterOp.LT, FilterOp.LTE, FilterOp.IN}
    ),
    FieldType.DATETIME: frozenset(
        {FilterOp.EQ, FilterOp.NE, FilterOp.GT, FilterOp.GTE, FilterOp.LT, FilterOp.LTE}
    ),
    FieldType.STRING: frozenset({FilterOp.EQ, FilterOp.NE, FilterOp.IN, FilterOp.LIKE}),
    FieldType.TEXT: frozenset(),
}

# 可空字段额外允许的空值判断运算
NULL_OPS = frozenset({FilterOp.IS_NULL, FilterOp.IS_NOT_NULL})


class FieldSpec(BaseModel):
    model_config = ConfigDict(frozen=True)

    name: str
    type: FieldType
    title: str
    description: str
    nullable: bool
    filterable: bool
    sortable: bool

    def allowed_ops(self) -> frozenset[FilterOp]:
        if not self.filterable:
            return frozenset()
        ops = set(TYPE_OPS[self.type])
        if self.nullable:
            ops |= NULL_OPS
        return frozenset(ops)


class ResourceSpec(BaseModel):
    model_config = ConfigDict(frozen=True)

    name: str
    table: str
    title: str
    description: str
    db_schema: str
    primary_key: str
    fields: tuple[FieldSpec, ...]
    default_sort: str
    default_sort_dir: str = "asc"
    default_limit: int = 20
    max_limit: int = 200
    max_offset: int = 10_000
    timeout_ms: int = 5_000
    available: bool = True
    unavailable_reason: str | None = None

    def field(self, name: str) -> FieldSpec | None:
        for f in self.fields:
            if f.name == name:
                return f
        return None

    def sortable_fields(self) -> list[str]:
        return [f.name for f in self.fields if f.sortable]


class DataSourceSpec(BaseModel):
    model_config = ConfigDict(frozen=True)

    alias: str
    engine: str
    db_id: str
    title: str
    description: str
    # 适配层单次请求超时硬上限（资源 timeout_ms 不得超过它）
    request_timeout_cap_ms: int = 8_000
    resources: tuple[ResourceSpec, ...]

    def resource(self, name: str) -> ResourceSpec | None:
        for r in self.resources:
            if r.name == name:
                return r
        return None


def _f(
    name: str,
    type_: FieldType,
    title: str,
    description: str,
    *,
    nullable: bool = True,
    filterable: bool | None = None,
    sortable: bool | None = None,
) -> FieldSpec:
    """字段构造：TEXT 默认不可筛选不可排序，其余默认开放。"""
    return FieldSpec(
        name=name,
        type=type_,
        title=title,
        description=description,
        nullable=nullable,
        filterable=filterable if filterable is not None else type_ is not FieldType.TEXT,
        sortable=sortable if sortable is not None else type_ is not FieldType.TEXT,
    )


_ORDERS = ResourceSpec(
    name="orders",
    table="orders",
    title="销售订单",
    description="Northwind 销售订单表头；明细见 order_details（order_details.order_id = orders.id）。",
    db_schema="northwind",
    primary_key="id",
    fields=(
        _f("id", FieldType.INTEGER, "订单号", "数字主键，即演示中的 30 号订单等。", nullable=False),
        _f("employee_id", FieldType.INTEGER, "员工ID", "经手员工，关联 employees（未开放）。"),
        _f("customer_id", FieldType.INTEGER, "客户ID", "下单客户，关联 customers.id；测试用户 A/B 的授权范围基于此列。"),
        _f("order_date", FieldType.DATETIME, "下单日期", "订单创建时间。"),
        _f("shipped_date", FieldType.DATETIME, "发货日期", "未发货时为空。"),
        _f("shipper_id", FieldType.INTEGER, "承运商ID", "关联 shippers（未开放）。"),
        _f("ship_name", FieldType.STRING, "收货名称", "收件方名称。"),
        _f("ship_address", FieldType.TEXT, "收货地址", "收件街道地址。"),
        _f("ship_city", FieldType.STRING, "收货城市", "收件城市。"),
        _f("ship_state_province", FieldType.STRING, "收货州/省", "收件州或省。"),
        _f("ship_zip_postal_code", FieldType.STRING, "收货邮编", "收件邮政编码。"),
        _f("ship_country_region", FieldType.STRING, "收货国家/地区", "收件国家或地区。"),
        _f("shipping_fee", FieldType.NUMBER, "运费", "订单运费金额。"),
        _f("taxes", FieldType.NUMBER, "税额", "订单税额。"),
        _f("payment_type", FieldType.STRING, "付款方式", "如支票、信用卡等。"),
        _f("paid_date", FieldType.DATETIME, "支付日期", "未支付时为空。"),
        _f("notes", FieldType.TEXT, "备注", "订单备注长文本。"),
        _f("tax_rate", FieldType.NUMBER, "税率", "适用税率。"),
        _f("tax_status_id", FieldType.INTEGER, "税状态ID", "税务状态代码。"),
        _f("status_id", FieldType.INTEGER, "订单状态ID", "订单状态代码。"),
    ),
    default_sort="id",
)

_ORDER_DETAILS = ResourceSpec(
    name="order_details",
    table="order_details",
    title="订单明细",
    description="订单行项目；order_id 关联 orders.id，product_id 关联 products.id。",
    db_schema="northwind",
    primary_key="id",
    fields=(
        _f("id", FieldType.INTEGER, "明细ID", "行项目数字主键。", nullable=False),
        _f("order_id", FieldType.INTEGER, "订单号", "所属订单，等于 orders.id。", nullable=False),
        _f("product_id", FieldType.INTEGER, "商品ID", "关联 products.id。"),
        _f("quantity", FieldType.NUMBER, "数量", "本行订购数量（30 号订单含数量 100 与 30 的行）。", nullable=False),
        _f("unit_price", FieldType.NUMBER, "单价", "成交单价。"),
        _f("discount", FieldType.NUMBER, "折扣", "行折扣率。", nullable=False),
        _f("status_id", FieldType.INTEGER, "状态ID", "行状态代码。"),
        _f("date_allocated", FieldType.DATETIME, "分配日期", "库存分配时间，可为空。"),
        _f("purchase_order_id", FieldType.INTEGER, "采购单ID", "关联采购单，可为空。"),
        _f("inventory_id", FieldType.INTEGER, "库存ID", "关联库存记录，可为空。"),
    ),
    default_sort="id",
)

_CUSTOMERS = ResourceSpec(
    name="customers",
    table="customers",
    title="客户",
    description="Northwind 客户主数据；id 为订单 customer_id 的关联键，company 为公司名（演示客户 Company AA 等）。",
    db_schema="northwind",
    primary_key="id",
    fields=(
        _f("id", FieldType.INTEGER, "客户ID", "数字主键。", nullable=False),
        _f("company", FieldType.STRING, "公司名", "客户公司名称。"),
        _f("last_name", FieldType.STRING, "姓", "联系人姓氏。"),
        _f("first_name", FieldType.STRING, "名", "联系人名字。"),
        _f("email_address", FieldType.STRING, "邮箱", "联系邮箱。"),
        _f("job_title", FieldType.STRING, "职务", "联系人职务。"),
        _f("business_phone", FieldType.STRING, "办公电话", "办公电话号码。"),
        _f("home_phone", FieldType.STRING, "住宅电话", "住宅电话号码。"),
        _f("mobile_phone", FieldType.STRING, "手机", "移动电话号码。"),
        _f("fax_number", FieldType.STRING, "传真", "传真号码。"),
        _f("address", FieldType.TEXT, "地址", "客户街道地址。"),
        _f("city", FieldType.STRING, "城市", "所在城市。"),
        _f("state_province", FieldType.STRING, "州/省", "所在州或省。"),
        _f("zip_postal_code", FieldType.STRING, "邮编", "邮政编码。"),
        _f("country_region", FieldType.STRING, "国家/地区", "所在国家或地区。"),
        _f("web_page", FieldType.TEXT, "网页", "公司网址。"),
        _f("notes", FieldType.TEXT, "备注", "客户备注长文本。"),
    ),
    default_sort="id",
)

# attachments 为 longblob 二进制列，products.supplier_ids 为长文本 CSV：均不进入可查询面
_PRODUCTS = ResourceSpec(
    name="products",
    table="products",
    title="商品",
    description="Northwind 商品主数据；id 为 order_details.product_id 的关联键。",
    db_schema="northwind",
    primary_key="id",
    fields=(
        _f("id", FieldType.INTEGER, "商品ID", "数字主键。", nullable=False),
        _f("product_code", FieldType.STRING, "商品编码", "商品 SKU 编码。"),
        _f("product_name", FieldType.STRING, "商品名", "商品名称，如 Northwind Traders Beer。"),
        _f("description", FieldType.TEXT, "描述", "商品描述长文本。"),
        _f("standard_cost", FieldType.NUMBER, "标准成本", "标准成本。"),
        _f("list_price", FieldType.NUMBER, "标价", "目录售价。", nullable=False),
        _f("reorder_level", FieldType.INTEGER, "再订货点", "库存低于该值提示补货。"),
        _f("target_level", FieldType.INTEGER, "目标库存", "目标库存量。"),
        _f("quantity_per_unit", FieldType.STRING, "单位规格", "如“每箱 24 瓶”。"),
        _f("discontinued", FieldType.INTEGER, "是否停产", "0=在售，1=停产。", nullable=False),
        _f("minimum_reorder_quantity", FieldType.INTEGER, "最小补货量", "建议最小补货数量。"),
        _f("category", FieldType.STRING, "分类", "商品分类名称。"),
        _f("supplier_ids", FieldType.TEXT, "供应商ID列表", "逗号分隔的供应商 ID（仅可选取）。"),
    ),
    default_sort="id",
)

# P01-07 起可用：合成演示 schema skilltailor_demo（scripts/demo/init_skilltailor_demo.py 幂等初始化）
_INVENTORY_SNAPSHOT = ResourceSpec(
    name="inventory_snapshot",
    table="inventory_snapshot",
    title="库存快照",
    description="合成库存快照（skilltailor_demo schema）：单位、可用量与快照时间显式存储，"
    "不从 inventory_transactions 流水推断现存量；product_id 关联 products.id。",
    db_schema="skilltailor_demo",
    primary_key="id",
    fields=(
        _f("id", FieldType.INTEGER, "快照ID", "数字主键。", nullable=False),
        _f("product_id", FieldType.INTEGER, "商品ID", "关联 products.id。", nullable=False),
        _f("unit", FieldType.STRING, "单位", "可用量的计量单位（如 箱（24 瓶）、袋（500g））。", nullable=False),
        _f("available_quantity", FieldType.NUMBER, "可用量", "快照时点的可用量口径；0 表示缺货。", nullable=False),
        _f("snapshot_time", FieldType.DATETIME, "快照时间", "快照生成时间，同值代表同一批次快照。", nullable=False),
        _f("note", FieldType.STRING, "说明", "用例说明（充足/缺货/偏低）。"),
    ),
    default_sort="id",
)

_TICKETS = ResourceSpec(
    name="tickets",
    table="tickets",
    title="工单",
    description="只读工单演示数据（skilltailor_demo schema）：customer_id 关联 customers.id，"
    "order_id 可关联 orders.id；工具面仅支持查询，创建/修改被网关写拒绝（401）。",
    db_schema="skilltailor_demo",
    primary_key="id",
    fields=(
        _f("id", FieldType.INTEGER, "工单ID", "数字主键。", nullable=False),
        _f("code", FieldType.STRING, "工单号", "业务工单编号（T-1001 等）。", nullable=False),
        _f("customer_id", FieldType.INTEGER, "客户ID", "关联 customers.id；测试用户范围授权基于此列。", nullable=False),
        _f("order_id", FieldType.INTEGER, "订单号", "关联 orders.id，可为空。"),
        _f("subject", FieldType.STRING, "主题", "工单主题。", nullable=False),
        _f("status", FieldType.STRING, "状态", "open=开放，closed=已关闭。", nullable=False),
        _f("created_at", FieldType.DATETIME, "创建时间", "工单创建时间。", nullable=False),
        _f("resolved_at", FieldType.DATETIME, "解决时间", "未解决为空。"),
    ),
    default_sort="id",
)

DEMO_BUSINESS = DataSourceSpec(
    alias="demo-business",
    engine="db2rest",
    db_id="db",
    title="演示业务库",
    description="经 DB2Rest 网关只读访问的 Northwind 演示数据（订单、明细、客户、商品），"
    "以及合成演示 schema skilltailor_demo 的库存快照与只读工单。",
    resources=(
        _ORDERS,
        _ORDER_DETAILS,
        _CUSTOMERS,
        _PRODUCTS,
        _INVENTORY_SNAPSHOT,
        _TICKETS,
    ),
)

DATASOURCES: dict[str, DataSourceSpec] = {DEMO_BUSINESS.alias: DEMO_BUSINESS}


def get_datasource(alias: str) -> DataSourceSpec | None:
    return DATASOURCES.get(alias)


def get_resource(alias: str, resource: str) -> ResourceSpec | None:
    ds = DATASOURCES.get(alias)
    return ds.resource(resource) if ds else None


def iter_enabled_resources() -> Iterable[tuple[DataSourceSpec, ResourceSpec]]:
    for ds in DATASOURCES.values():
        for r in ds.resources:
            if r.available:
                yield ds, r


def _validate_catalog() -> None:
    for ds in DATASOURCES.values():
        assert _ALIAS.match(ds.alias), f"非法数据源别名 {ds.alias!r}"
        seen: set[str] = set()
        for r in ds.resources:
            assert _IDENTIFIER.match(r.name) and _IDENTIFIER.match(r.table), f"非法资源名 {r.name!r}"
            assert r.name not in seen, f"资源重复 {ds.alias}.{r.name}"
            seen.add(r.name)
            assert 0 < r.default_limit <= r.max_limit <= GATEWAY_FETCH_LIMIT
            assert r.timeout_ms <= ds.request_timeout_cap_ms
            if not r.available:
                assert r.unavailable_reason
                continue
            field_names: set[str] = set()
            pk_seen = False
            for f in r.fields:
                assert _IDENTIFIER.match(f.name), f"非法字段名 {r.name}.{f.name!r}"
                assert f.name not in field_names, f"字段重复 {r.name}.{f.name}"
                field_names.add(f.name)
                pk_seen = pk_seen or f.name == r.primary_key
                if f.type is FieldType.TEXT:
                    assert not f.filterable and not f.sortable, f"TEXT 字段不可筛选/排序 {r.name}.{f.name}"
                else:
                    assert TYPE_OPS[f.type], f"类型 {f.type} 未定义运算符集"
            assert pk_seen, f"{r.name} 缺少主键字段 {r.primary_key}"
            assert r.field(r.default_sort) is not None and r.field(r.default_sort).sortable


_validate_catalog()
