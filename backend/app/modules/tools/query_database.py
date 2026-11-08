"""query_database 工具适配器：结构化校验 → DB2Rest 翻译 → 执行（P01-04）。

安全模型：
- 用户输入只能引用资源目录（data_catalog）中登记的名字，目录外名字一律拒绝；
- 输入模型不接受原始过滤字符串、表名、连接串或 SQL 片段——不存在承载它们的字段，
  且 extra="forbid" 使任何多余键在反序列化阶段即失败；
- 值按字段类型校验并归一化，翻译为 RSQL 时统一引号 + 转义（实测：含空格裸值会被网关 400 拒绝）；
- 服务端授权条件 extra_conditions 与用户条件结构性 AND 拼接（P01-05 接入客户 Scope），
  拼接发生在片段列表层，从不做用户文本的字符串拼接。

错误分类（契约：空结果/越权/超限/服务失败严格区分）：
- query_validation_failed 422：目录外名字、类型/格式不符、运算符不允许；
- query_permission_denied 403：授权层拒绝（P01-05）；
- query_gateway_unavailable 503：网关连接失败；
- query_timeout 504：超过资源超时预算；
- query_gateway_error 502：网关返回非预期状态（含应用↔网关鉴权失配）。
空结果不是错误：status="empty"。
"""

from __future__ import annotations

import math
import time
from datetime import datetime
from typing import TYPE_CHECKING, Any, Literal

import httpx
from pydantic import BaseModel, ConfigDict, Field, StrictFloat, StrictInt, StrictStr

from app.infrastructure.config import Settings, get_settings
from app.infrastructure.errors import AppError
from app.infrastructure.limits import load_limits
from app.infrastructure.logging import get_logger
from app.modules.tools.data_catalog import (
    DATETIME_RSQL_FORMAT,
    NULL_OP_RSQL_VALUE,
    DataSourceSpec,
    FieldSpec,
    FieldType,
    FilterOp,
    ResourceSpec,
    get_datasource,
    get_resource,
)

log = get_logger(__name__)

if TYPE_CHECKING:  # 避免与 authorization 循环导入
    from app.modules.tools.authorization import ActorScope

RSQL_OP: dict[FilterOp, str] = {
    FilterOp.EQ: "==",
    FilterOp.NE: "!=",
    FilterOp.GT: "=gt=",
    FilterOp.GTE: "=ge=",
    FilterOp.LT: "=lt=",
    FilterOp.LTE: "=le=",
    FilterOp.IN: "=in=",
    FilterOp.LIKE: "=like=",
    FilterOp.IS_NULL: "=isnull=",
    FilterOp.IS_NOT_NULL: "=isnotnull=",
}

# in 列表长度上限：防止超长请求体拖垮网关
IN_LIST_MAX = 50


class QueryValidationError(AppError):
    status_code = 422
    code = "query_validation_failed"


class QueryPermissionDenied(AppError):
    status_code = 403
    code = "query_permission_denied"


class QueryGatewayUnavailable(AppError):
    status_code = 503
    code = "query_gateway_unavailable"


class QueryTimeoutError(AppError):
    status_code = 504
    code = "query_timeout"


class QueryGatewayError(AppError):
    status_code = 502
    code = "query_gateway_error"


class QueryFilter(BaseModel):
    model_config = ConfigDict(extra="forbid")

    field: str
    op: FilterOp
    # Strict 类型：bool 不会被强转为整数，数字字符串不会被强转成数字
    value: StrictInt | StrictFloat | StrictStr | list[StrictInt] | list[StrictFloat] | list[StrictStr] | None = None


class QueryDatabaseInput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    datasource: str
    resource: str
    fields: list[str] | None = None
    filters: list[QueryFilter] = Field(default_factory=list)
    order_by: str | None = None
    order_dir: Literal["asc", "desc"] | None = None
    limit: int | None = Field(None, ge=1, le=10_000)
    offset: int | None = Field(None, ge=0, le=1_000_000)


class Page(BaseModel):
    limit: int
    offset: int
    truncated: bool
    total_available: int | None = None


class QueryDatabaseResult(BaseModel):
    status: Literal["ok", "empty"]
    data: list[dict[str, Any]]
    page: Page


def _rsql_quote(value: str) -> str:
    """RSQL 双引号字面量：反斜杠与双引号转义（实测网关接受该转义形式）。"""
    return '"' + value.replace("\\", "\\\\").replace('"', '\\"') + '"'


def _sql_like_escape(value: str) -> str:
    """LIKE 值先做 SQL 转义（% _ \），再交给 RSQL 引号层（它会再翻倍反斜杠）。"""
    return value.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")


def _format_number(value: int | float) -> str:
    if not math.isfinite(float(value)):
        raise QueryValidationError("数值必须为有限数")
    text = str(value)
    if "e" in text or "E" in text:  # 科学计数法对 RSQL/MySQL 不可靠
        text = f"{value:.6f}"
    return text


def _normalize_datetime(value: str) -> str:
    """接受 YYYY-MM-DD 或 ISO 时间（可带空格分隔），统一输出网关要求的 ISO T 格式。"""
    parsed: datetime
    try:
        if len(value) == 10:
            parsed = datetime.strptime(value, "%Y-%m-%d")
        else:
            parsed = datetime.fromisoformat(value)
    except ValueError as exc:
        raise QueryValidationError(
            "日期时间值格式不正确", detail="需 YYYY-MM-DD 或 ISO 日期时间字符串"
        ) from exc
    if parsed.tzinfo is not None:
        raise QueryValidationError("日期时间值不允许携带时区", detail="请使用无时区的本地时间")
    return parsed.strftime(DATETIME_RSQL_FORMAT)


def _normalize_scalar(field: FieldSpec, value: Any, *, path: str) -> str:
    """单值 → RSQL 字面量；类型严格按目录声明（bool 视为非法整数）。"""
    if field.type in (FieldType.INTEGER, FieldType.NUMBER):
        if isinstance(value, bool) or not isinstance(value, (int, float)):
            raise QueryValidationError(f"{path}: 需要{field.type.value}类型值")
        if field.type is FieldType.INTEGER and isinstance(value, float):
            raise QueryValidationError(f"{path}: 整数字段不接受小数")
        return _format_number(value)
    if field.type is FieldType.DATETIME:
        if not isinstance(value, str):
            raise QueryValidationError(f"{path}: 需要 ISO 日期时间字符串")
        return _rsql_quote(_normalize_datetime(value))
    # string
    if not isinstance(value, str):
        raise QueryValidationError(f"{path}: 需要字符串值")
    return _rsql_quote(value)


def _translate_filter(resource: ResourceSpec, item: QueryFilter, *, index: int, trusted: bool) -> str:
    path = f"filters[{index}]" if not trusted else f"extra[{index}]"
    field = resource.field(item.field)
    if field is None:
        raise QueryValidationError(f"{path}: 字段 {item.field!r} 不在资源目录中", detail=resource.name)
    if item.op not in field.allowed_ops():
        raise QueryValidationError(
            f"{path}: 字段 {item.field} 不支持运算符 {item.op.value}",
            detail=f"类型 {field.type.value}，可空 {field.nullable}",
        )
    if item.op in (FilterOp.IS_NULL, FilterOp.IS_NOT_NULL):
        if item.value is not None:
            raise QueryValidationError(f"{path}: {'is_null' if item.op is FilterOp.IS_NULL else 'is_not_null'} 不接受 value")
        return f"{item.field}{RSQL_OP[item.op]}{NULL_OP_RSQL_VALUE}"
    if item.op is FilterOp.IN:
        if not isinstance(item.value, list) or not item.value or len(item.value) > IN_LIST_MAX:
            raise QueryValidationError(f"{path}: in 需要 1–{IN_LIST_MAX} 个值的列表")
        literals = ",".join(_normalize_scalar(field, v, path=f"{path}[{i}]") for i, v in enumerate(item.value))
        return f"{item.field}{RSQL_OP[item.op]}({literals})"
    if item.op is FilterOp.LIKE:
        if not isinstance(item.value, str) or not item.value:
            raise QueryValidationError(f"{path}: like 需要非空字符串（子串匹配）")
        return f"{item.field}{RSQL_OP[item.op]}{_rsql_quote('%' + _sql_like_escape(item.value) + '%')}"
    if item.value is None:
        raise QueryValidationError(f"{path}: 运算符 {item.op.value} 需要 value")
    return f"{item.field}{RSQL_OP[item.op]}{_normalize_scalar(field, item.value, path=path)}"


def _resolve(inp: QueryDatabaseInput) -> tuple[DataSourceSpec, ResourceSpec]:
    datasource = get_datasource(inp.datasource)
    if datasource is None:
        raise QueryValidationError(f"未知数据源别名 {inp.datasource!r}", detail="datasource")
    resource = get_resource(inp.datasource, inp.resource)
    if resource is None:
        raise QueryValidationError(f"数据源 {inp.datasource} 下未登记资源 {inp.resource!r}", detail="resource")
    if not resource.available:
        raise QueryValidationError(
            f"资源 {inp.resource} 当前不可用", detail=resource.unavailable_reason or "unavailable"
        )
    return datasource, resource


def translate_query(
    inp: QueryDatabaseInput,
    *,
    extra_conditions: list[QueryFilter] | None = None,
) -> tuple[DataSourceSpec, ResourceSpec, dict[str, Any], int, int]:
    """校验并翻译为网关请求参数；返回 (数据源, 资源, 查询参数, 生效 limit, 生效 offset)。

    limit 采用「生效值 + 1」探测位判定 truncated；服务端条件与用户条件在片段层 AND 拼接。
    """
    datasource, resource = _resolve(inp)

    fragments: list[str] = []
    for i, item in enumerate(inp.filters):
        fragments.append(_translate_filter(resource, item, index=i, trusted=False))
    for i, item in enumerate(extra_conditions or []):
        fragments.append(_translate_filter(resource, item, index=i, trusted=True))

    params: dict[str, Any] = {}
    if fragments:
        params["filter"] = ";".join(fragments)

    if inp.fields is not None:
        seen: list[str] = []
        for name in inp.fields:
            if resource.field(name) is None:
                raise QueryValidationError(f"字段 {name!r} 不在资源目录中", detail=f"fields[{len(seen)}]")
            if name not in seen:
                seen.append(name)
        params["fields"] = ",".join(seen)

    sort_col = inp.order_by or resource.default_sort
    sort_field = resource.field(sort_col)
    if sort_field is None:
        raise QueryValidationError(f"排序字段 {sort_col!r} 不在资源目录中", detail="order_by")
    if not sort_field.sortable:
        raise QueryValidationError(f"字段 {sort_col} 不可排序", detail="order_by")
    sort_dir = inp.order_dir or (resource.default_sort_dir if not inp.order_by else "asc")
    params["sort"] = f"{sort_col};{sort_dir}"

    # P10-08：资源目录的 max_limit 是首选值，全局 QUERY_MAX_LIMIT 是更外层闸门
    # ——任一更严者生效，避免新增资源误把它自己的上限设成远超全局口径。
    global_max_limit = load_limits()[0].query.max_limit
    effective_limit = min(inp.limit or resource.default_limit,
                          resource.max_limit, global_max_limit)
    effective_offset = min(inp.offset or 0, resource.max_offset)
    params["limit"] = effective_limit + 1  # 探测位：多取一行用于精确判定 truncated
    params["offset"] = effective_offset
    return datasource, resource, params, effective_limit, effective_offset


def _build_result(
    rows: list[dict[str, Any]], *, effective_limit: int, effective_offset: int, total_available: int | None
) -> QueryDatabaseResult:
    truncated = len(rows) > effective_limit
    data = rows[:effective_limit]
    return QueryDatabaseResult(
        status="ok" if data else "empty",
        data=data,
        page=Page(
            limit=effective_limit,
            offset=effective_offset,
            truncated=truncated,
            total_available=total_available if truncated else None,
        ),
    )


async def run_query_database(
    inp: QueryDatabaseInput,
    *,
    actor: "ActorScope | None" = None,
    extra_conditions: list[QueryFilter] | None = None,
    settings: Settings | None = None,
) -> QueryDatabaseResult:
    """执行 query_database：真实 HTTP 到 DB2Rest，MySQL 数据原样返回。

    actor 必传（fail-closed），且范围编译收敛在此唯一入口：登记身份的强制条件在
    翻译前由 actor_conditions 编译并与用户 filters AND 合并；调用方无法绕过或遗漏。
    """
    if actor is None:
        raise QueryPermissionDenied("缺少调用者身份", detail="actor")
    if not actor.unrestricted and not actor.registered:
        raise QueryPermissionDenied("未登记的调用者身份", detail="fail-closed")
    settings = settings or get_settings()
    if not settings.db2rest_api_key:
        raise QueryGatewayError("DB2Rest 网关凭据未配置", detail="DB2REST_API_KEY")

    if actor.unrestricted:
        conditions = list(extra_conditions or [])
    else:
        from app.modules.tools.authorization import actor_conditions

        conditions = [
            *await actor_conditions(_resolve(inp)[1], actor),
            *(extra_conditions or []),
        ]

    datasource, resource, params, eff_limit, eff_offset = translate_query(
        inp, extra_conditions=conditions or None
    )
    base = f"{settings.db2rest_url.rstrip('/')}/v1/rdbms/{datasource.db_id}/{resource.table}"
    headers = {"X-API-KEY": settings.db2rest_api_key}
    # P10-08：QUERY_TIMEOUT_SECONDS 是全局超时上限，资源自身预算更小时取资源值。
    budget_ms = min(resource.timeout_ms, datasource.request_timeout_cap_ms,
                    int(load_limits()[0].query.timeout_seconds * 1000))
    timeout = httpx.Timeout(budget_ms / 1000)

    start = time.monotonic()
    try:
        async with httpx.AsyncClient(timeout=timeout) as client:
            resp = await client.get(base, headers=headers, params=params)
            if resp.status_code != 200:
                raise _gateway_status_error(resp)
            rows = resp.json()
            if not isinstance(rows, list):
                raise QueryGatewayError("网关返回了非列表数据", detail=str(type(rows))[:40])

            total_available: int | None = None
            if len(rows) > eff_limit:  # 截断时用 count 端点补精确总数
                count_resp = await client.get(
                    f"{base}/count", headers=headers,
                    params={"filter": params["filter"]} if "filter" in params else None,
                )
                count = count_resp.json().get("count") if count_resp.status_code == 200 else None
                # R3.3：客户端未知总数是数字或空值——布尔是 int 子类、负数与
                # 非整数都违反契约（minimum 0），一律保持未知（null），不把
                # 异常计数当真、也不让整条查询失败。
                if type(count) is int and count >= 0:
                    total_available = count
    except httpx.TimeoutException as exc:
        raise QueryTimeoutError("查询超时", detail=f"{resource.name} 预算 {budget_ms}ms") from exc
    except httpx.TransportError as exc:
        raise QueryGatewayUnavailable("查询网关不可用", detail=type(exc).__name__) from exc
    except QueryGatewayError:
        raise
    except AppError:
        raise
    except Exception as exc:  # noqa: BLE001
        raise QueryGatewayError("查询网关响应异常", detail=type(exc).__name__) from exc

    result = _build_result(
        rows, effective_limit=eff_limit, effective_offset=eff_offset, total_available=total_available
    )
    # 日志只记录形状，不记录过滤值（不含业务查询内容与密钥）
    log.info(
        "query_database_executed",
        resource=resource.name,
        rows=len(result.data),
        status=result.status,
        truncated=result.page.truncated,
        duration_ms=round((time.monotonic() - start) * 1000),
    )
    return result


def _gateway_status_error(resp: httpx.Response) -> AppError:
    """网关非 200：应用↔网关间的鉴权失配或翻译缺陷，不把网关响应体透传给调用方。"""
    if resp.status_code in (401, 403):
        return QueryGatewayError("网关拒绝了服务端凭据", detail=f"HTTP {resp.status_code}")
    return QueryGatewayError("网关返回非预期状态", detail=f"HTTP {resp.status_code}")
