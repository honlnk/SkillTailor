"""P01-04 query_database 校验与翻译单元测试（不触网）。"""

import json

import pytest
from pydantic import ValidationError

from app.modules.tools.query_database import (
    QueryDatabaseInput,
    QueryFilter,
    QueryValidationError,
    _build_result,
    translate_query,
)


def inp(**kw) -> QueryDatabaseInput:
    base = {"datasource": "demo-business", "resource": "orders"}
    base.update(kw)
    return QueryDatabaseInput(**base)


# ---------- 目录白名单 ----------


def test_unknown_datasource_resource_and_field_rejected():
    with pytest.raises(QueryValidationError, match="数据源"):
        translate_query(inp(datasource="mysql://evil"))
    with pytest.raises(QueryValidationError, match="未登记资源"):
        translate_query(inp(resource="users"))
    with pytest.raises(QueryValidationError, match="未登记资源"):
        translate_query(inp(resource="orders; DROP TABLE x"))
    with pytest.raises(QueryValidationError, match="不在资源目录"):
        translate_query(inp(resource="orders", order_by="1=1"))
    with pytest.raises(QueryValidationError, match="不在资源目录"):
        translate_query(inp(resource="orders", fields=["id", "secret"]))


def test_unknown_resource_including_qualified_names_rejected():
    with pytest.raises(QueryValidationError, match="未登记资源"):
        translate_query(inp(resource="skilltailor_demo.tickets"))  # 带点的限定名不是目录资源
    with pytest.raises(QueryValidationError, match="未登记资源"):
        translate_query(inp(resource="tickets; DROP TABLE x"))


def test_input_model_has_no_raw_surface():
    # extra 字段与原始过滤字符串根本没有承载位置
    with pytest.raises(ValidationError):
        QueryDatabaseInput(
            **{
                "datasource": "demo-business",
                "resource": "orders",
                "sql": "SELECT * FROM users",
                "filter": "id==30 OR 1=1",
            }
        )
    with pytest.raises(ValidationError):
        QueryFilter(**{"field": "id", "op": "eq", "value": 30, "raw": " OR 1=1"})


# ---------- 运算符与类型 ----------


def test_operator_not_allowed_for_type():
    with pytest.raises(QueryValidationError, match="不支持运算符"):
        translate_query(inp(filters=[QueryFilter(field="id", op="like", value="3")]))
    with pytest.raises(QueryValidationError, match="不支持运算符"):
        translate_query(inp(filters=[QueryFilter(field="order_date", op="in", value=["2006-01-01"])]))
    with pytest.raises(QueryValidationError, match="不支持运算符"):  # TEXT 不可筛选
        translate_query(inp(resource="orders", filters=[QueryFilter(field="notes", op="eq", value="x")]))


def test_null_op_rules():
    with pytest.raises(QueryValidationError, match="不接受 value"):
        translate_query(inp(filters=[QueryFilter(field="shipped_date", op="is_null", value=1)]))
    _, _, params, _, _ = translate_query(
        inp(resource="orders", filters=[QueryFilter(field="shipped_date", op="is_null")])
    )
    assert params["filter"] == "shipped_date=isnull=true"
    _, _, params, _, _ = translate_query(
        inp(resource="orders", filters=[QueryFilter(field="order_date", op="is_not_null")])
    )
    assert params["filter"] == "order_date=isnotnull=true"


def test_scalar_type_enforcement():
    with pytest.raises(QueryValidationError, match="整数"):
        translate_query(inp(filters=[QueryFilter(field="id", op="eq", value=30.5)]))
    with pytest.raises(ValidationError):  # Strict 类型在解析层拒绝 bool
        QueryFilter(field="id", op="eq", value=True)
    with pytest.raises(QueryValidationError, match="integer"):
        translate_query(inp(filters=[QueryFilter(field="id", op="eq", value="30")]))
    with pytest.raises(QueryValidationError, match="字符串"):
        translate_query(inp(resource="customers", filters=[QueryFilter(field="company", op="eq", value=27)]))


def test_in_list_rules():
    _, _, params, _, _ = translate_query(
        inp(filters=[QueryFilter(field="id", op="in", value=[30, 31])])
    )
    assert params["filter"] == "id=in=(30,31)"
    with pytest.raises(QueryValidationError, match="列表"):
        translate_query(inp(filters=[QueryFilter(field="id", op="in", value=30)]))
    with pytest.raises(QueryValidationError, match="列表"):
        translate_query(inp(filters=[QueryFilter(field="id", op="in", value=[])]))
    with pytest.raises(QueryValidationError, match="1–50"):
        translate_query(inp(filters=[QueryFilter(field="id", op="in", value=list(range(51)))]))
    _, _, params, _, _ = translate_query(
        inp(resource="customers", filters=[QueryFilter(field="company", op="in", value=["A", "B"])])
    )
    assert params["filter"] == 'company=in=("A","B")'


def test_datetime_normalization_and_rejects():
    _, _, params, _, _ = translate_query(
        inp(filters=[QueryFilter(field="order_date", op="gte", value="2006-01-01")])
    )
    assert params["filter"] == 'order_date=ge="2006-01-01T00:00:00"'
    _, _, params, _, _ = translate_query(
        inp(filters=[QueryFilter(field="order_date", op="lt", value="2006-01-15 08:30:00")])
    )
    assert params["filter"] == 'order_date=lt="2006-01-15T08:30:00"'
    with pytest.raises(QueryValidationError, match="格式"):
        translate_query(inp(filters=[QueryFilter(field="order_date", op="lt", value="15/01/2006")]))
    with pytest.raises(QueryValidationError, match="时区"):
        translate_query(
            inp(filters=[QueryFilter(field="order_date", op="lt", value="2006-01-15T00:00:00+08:00")])
        )


def test_string_quoting_and_like_escaping():
    _, _, params, _, _ = translate_query(
        inp(resource="customers", filters=[QueryFilter(field="company", op="eq", value='Company "AA"\\')])
    )
    assert params["filter"] == 'company=="Company \\"AA\\"\\\\"'
    _, _, params, _, _ = translate_query(
        inp(resource="customers", filters=[QueryFilter(field="company", op="like", value="50%_off")])
    )
    # SQL 层先转义 %/_/\，RSQL 引号层把反斜杠翻倍后成为双反斜杠
    assert params["filter"] == 'company=like="%50\\\\%\\\\_off%"'


# ---------- 排序、分页、AND 拼接 ----------


def test_sort_defaults_and_user_override():
    _, _, params, _, _ = translate_query(inp())
    assert params["sort"] == "id;asc"
    _, _, params, _, _ = translate_query(inp(order_by="order_date", order_dir="desc"))
    assert params["sort"] == "order_date;desc"
    with pytest.raises(QueryValidationError, match="不可排序"):  # TEXT 不可排序
        translate_query(inp(resource="orders", order_by="notes"))


def test_limit_offset_clamped_with_probe_row():
    _, _, params, limit, offset = translate_query(inp(limit=5000, offset=999_999))
    assert limit == 200 and offset == 10_000
    assert params["limit"] == 201  # 探测位
    _, _, params, limit, offset = translate_query(inp())
    assert limit == 20 and offset == 0
    assert params["limit"] == 21


def test_extra_conditions_and_combined_with_user_filters():
    scope = [QueryFilter(field="customer_id", op="in", value=[1, 2, 3])]
    _, _, params, _, _ = translate_query(
        inp(filters=[QueryFilter(field="status_id", op="eq", value=1)]),
        extra_conditions=scope,
    )
    # 用户条件与服务端授权条件在同一片段序列中以 RSQL AND（;）拼接
    assert params["filter"] == "status_id==1;customer_id=in=(1,2,3)"


def test_fields_deduplicated_or_rejected():
    _, _, params, _, _ = translate_query(inp(fields=["id", "order_date", "id"]))
    assert params["fields"] == "id,order_date"


# ---------- 截断数学 ----------


def test_build_result_truncation_math():
    rows = [{"id": i} for i in range(201)]
    r = _build_result(rows, effective_limit=200, effective_offset=0, total_available=999)
    assert r.status == "ok" and len(r.data) == 200
    assert r.page.truncated and r.page.total_available == 999
    r = _build_result(rows[:200], effective_limit=200, effective_offset=0, total_available=None)
    assert not r.page.truncated and r.page.total_available is None
    r = _build_result([], effective_limit=20, effective_offset=0, total_available=None)
    assert r.status == "empty" and r.data == [] and not r.page.truncated
    r = _build_result(rows[:21], effective_limit=20, effective_offset=0, total_available=58)
    assert r.page.truncated and r.page.total_available == 58 and len(r.data) == 20


# ---------- F5/问题 7：输出契约允许未知总数 ----------


def test_build_result_conforms_to_official_output_contract():
    """四种实际结果序列化后全部符合正式输出契约；未知总数是 null，
    不得把未知补成零。"""
    import jsonschema

    from app.modules.skills.contracts import query_database_contract

    validator = jsonschema.Draft202012Validator(query_database_contract().output_schema)
    rows = [{"id": i} for i in range(25)]
    cases = [
        # 空结果：未截断 → 总数未知
        _build_result([], effective_limit=20, effective_offset=0, total_available=None),
        # 未截断：行数不超过 limit → 总数未知
        _build_result(rows[:5], effective_limit=20, effective_offset=0, total_available=None),
        # 截断且计数成功 → 精确整数
        _build_result(rows, effective_limit=20, effective_offset=0, total_available=58),
        # 截断但计数失败 → 总数未知
        _build_result(rows, effective_limit=20, effective_offset=0, total_available=None),
    ]
    for index, result in enumerate(cases):
        payload = json.loads(result.model_dump_json())
        errors = list(validator.iter_errors(payload))
        assert not errors, f"case {index}: {[e.message for e in errors]}"
    # 显式语义断言：未知是 null 而非 0
    assert cases[0].page.total_available is None
    assert cases[1].page.total_available is None
    assert cases[2].page.total_available == 58
    assert cases[3].page.total_available is None


# ---------- R3.3 真实计数响应路径：布尔/负数/异常计数保持未知 ----------


class _FakeResponse:
    def __init__(self, status_code: int, payload: object):
        self.status_code = status_code
        self._payload = payload

    def json(self):
        return self._payload


class _FakeGateway:
    """按路径分流的最小网关替身：/count 返回计数应答，其余返回行应答。"""

    def __init__(self, rows_payload, count_payload, *, count_status: int = 200):
        self._rows = _FakeResponse(200, rows_payload)
        self._count = _FakeResponse(count_status, count_payload)
        self.count_called = False

    async def __aenter__(self):
        return self

    async def __aexit__(self, *exc):
        return False

    async def get(self, url, headers=None, params=None):
        if url.endswith("/count"):
            self.count_called = True
            return self._count
        return self._rows


def _actor():
    from app.modules.tools.authorization import ActorScope

    return ActorScope(user="offline-user", customer_ids=frozenset(), unrestricted=True)


async def _run_with_count(monkeypatch, count_payload, *, count_status: int = 200):
    """驱动 run_query_database 真实路径：行数超限触发 count 端点补总数。"""
    import types

    import app.modules.tools.query_database as qd

    rows = [{"id": i} for i in range(21)]  # limit 20 → 截断 → 需要精确总数
    gateway = _FakeGateway(rows, count_payload, count_status=count_status)
    monkeypatch.setattr(qd.httpx, "AsyncClient", lambda **kw: gateway)
    settings = types.SimpleNamespace(
        db2rest_url="http://gateway.invalid", db2rest_api_key="offline-key")
    return await qd.run_query_database(inp(limit=20), actor=_actor(), settings=settings)


@pytest.mark.parametrize("bad_count", [True, False, -5, 1.5, "58", None])
async def test_count_response_abnormal_counts_stay_unknown(monkeypatch, bad_count):
    """布尔/负数/小数/字符串/空计数一律保持未知（null），不挂查询、不违反契约。"""
    result = await _run_with_count(monkeypatch, {"count": bad_count})
    assert result.page.truncated is True
    assert result.page.total_available is None


async def test_count_response_integer_is_kept(monkeypatch):
    result = await _run_with_count(monkeypatch, {"count": 58})
    assert result.page.truncated is True
    assert result.page.total_available == 58


async def test_count_response_non_200_stays_unknown(monkeypatch):
    result = await _run_with_count(monkeypatch, {"error": "boom"}, count_status=500)
    assert result.page.truncated is True
    assert result.page.total_available is None


def test_output_contract_requires_total_available_as_number_or_null():
    """契约把 total_available 列入 page 必选：真实输出恒带该键（未知为 null）。"""
    from app.modules.skills.contracts import query_database_contract

    page_schema = query_database_contract().output_schema["properties"]["page"]
    assert "total_available" in page_schema["required"]
    assert page_schema["properties"]["total_available"]["type"] == ["integer", "null"]
