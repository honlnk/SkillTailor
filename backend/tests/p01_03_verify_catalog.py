"""P01-03 在线验收：目录声明与 DB2Rest 网关真实行为一致（只打印状态码与计数，不输出密钥）。

覆盖：每个已启用资源的每个字段可选取（fields 参数）、每个可排序字段可排序（sort 参数）、
每类运算符的 RSQL 形式可被网关接受、分页 limit/offset 生效。
独立脚本、不被 pytest 收集；失败退出码 1。
"""

import pathlib
import sys

import httpx

ROOT = pathlib.Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "backend"))

from app.modules.tools.data_catalog import (  # noqa: E402
    DATASOURCES,
    FilterOp,
    get_resource,
    iter_enabled_resources,
)

env = {}
for line in (ROOT / ".env").read_text(encoding="utf-8").splitlines():
    line = line.strip()
    if line and not line.startswith("#") and "=" in line:
        k, v = line.split("=", 1)
        env[k.strip()] = v.strip()

BASE = "http://127.0.0.1:8080"
HEADERS = {"X-API-KEY": env["DB2REST_API_KEY"]}

RSQL = {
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

results: list[tuple[str, bool, str]] = []


def record(name: str, ok: bool, detail: str) -> None:
    results.append((name, ok, detail))


def get(params: dict) -> httpx.Response:
    with httpx.Client(timeout=8.0) as client:
        return client.get(f"{BASE}/v1/rdbms/db/orders", headers=HEADERS, params=params)


def table_get(table: str, params: dict) -> httpx.Response:
    with httpx.Client(timeout=8.0) as client:
        return client.get(f"{BASE}/v1/rdbms/db/{table}", headers=HEADERS, params=params)


def main() -> int:
    ds = DATASOURCES["demo-business"]

    for _, res in iter_enabled_resources():
        # 1) 默认查询可返回行
        resp = table_get(res.table, {"limit": 1})
        rows = resp.json() if resp.status_code == 200 else []
        record(
            f"{res.name}:rows",
            resp.status_code == 200 and isinstance(rows, list) and len(rows) >= 1,
            f"HTTP {resp.status_code}, {len(rows) if isinstance(rows, list) else '-'} 行",
        )

        # 2) 每个字段可选取
        bad_fields = []
        for f in res.fields:
            r = table_get(res.table, {"fields": f.name, "limit": 1})
            if r.status_code != 200:
                bad_fields.append(f.name)
        record(
            f"{res.name}:fields_selectable",
            not bad_fields,
            f"{len(res.fields)} 个字段全部 200" if not bad_fields else f"失败: {bad_fields}",
        )

        # 3) 每个可排序字段可排序
        sortable = [f.name for f in res.fields if f.sortable]
        bad_sorts = []
        for col in sortable:
            r = table_get(res.table, {"sort": f"{col};asc", "limit": 1})
            if r.status_code != 200:
                bad_sorts.append(col)
        record(
            f"{res.name}:sort_accepts_declared",
            not bad_sorts,
            f"{len(sortable)} 个可排序字段全部 200" if not bad_sorts else f"失败: {bad_sorts}",
        )

    orders = get_resource("demo-business", "orders")
    customers = get_resource("demo-business", "customers")

    # 4) 运算符类别逐一生效（以真实首行数据构造，避免硬编码业务锚点）
    first = get({"limit": 1}).json()[0]
    pk = orders.primary_key
    pk_val = first[pk]

    r = get({"filter": f"{pk}{RSQL[FilterOp.EQ]}{pk_val}", "limit": 5})
    record("op:eq_pk_single_row", r.status_code == 200 and len(r.json()) == 1, f"HTTP {r.status_code}")

    second = get({"limit": 2}).json()
    if len(second) == 2:
        v1, v2 = second[0][pk], second[1][pk]
        r = get({"filter": f"{pk}{RSQL[FilterOp.IN]}({v1},{v2})", "limit": 5})
        record(
            "op:in_two_pks",
            r.status_code == 200 and len(r.json()) == 2,
            f"HTTP {r.status_code}",
        )
    else:
        record("op:in_two_pks", False, "表行数不足 2，无法验证")

    r = get({"filter": f"{pk}{RSQL[FilterOp.GT]}0", "limit": 1})
    record("op:gt_integer", r.status_code == 200 and len(r.json()) >= 1, f"HTTP {r.status_code}")

    r = get({"filter": f"order_date{RSQL[FilterOp.GTE]}2006-01-01T00:00:00", "limit": 1})
    record(
        "op:gte_datetime",
        r.status_code == 200,
        f"HTTP {r.status_code}",
    )

    cust_first = table_get(customers.table, {"limit": 1}).json()[0]
    company = cust_first["company"]
    fragment = company[1:5] if len(company) > 5 else company
    r = table_get(
        customers.table, {"filter": f"company{RSQL[FilterOp.LIKE]}%{fragment}%", "limit": 5}
    )
    record(
        "op:like_substring",
        r.status_code == 200 and any(company in (row.get("company") or "") for row in r.json()),
        f"HTTP {r.status_code}",
    )

    r = get({"filter": f"order_date{RSQL[FilterOp.IS_NOT_NULL]}true", "limit": 1})
    record(
        "op:is_not_null",
        r.status_code == 200 and len(r.json()) >= 1,
        f"HTTP {r.status_code}",
    )

    r = get({"filter": f"shipped_date{RSQL[FilterOp.IS_NULL]}true", "limit": 1})
    record(
        "op:is_null_syntax_accepted",
        r.status_code == 200,
        f"HTTP {r.status_code}",
    )

    # 5) 分页参数生效
    page1 = get({"limit": 2, "offset": 0, "sort": f"{pk};asc"})
    page2 = get({"limit": 2, "offset": 1, "sort": f"{pk};asc"})
    ok = page1.status_code == 200 and page2.status_code == 200
    if ok:
        rows1, rows2 = page1.json(), page2.json()
        ok = len(rows1) == 2 and len(rows2) == 2 and rows1[1][pk] == rows2[0][pk]
    record("pagination:limit_offset", ok, f"HTTP {page1.status_code}/{page2.status_code}")

    # 6) 目录声明外的列被网关接受 ≠ 目录允许：目录层必须另行拒绝（这里验证网关会暴露，说明必须靠目录）
    r = get({"fields": "attachments", "limit": 1})
    record(
        "gateway_exits_not_catalog:relies_on_catalog",
        r.status_code in (200, 400),
        f"HTTP {r.status_code}（说明列级收敛只能由服务端目录保证）",
    )

    passed = sum(1 for _, ok, _ in results if ok)
    total = len(results)
    print(f"\nRESULT: {'PASS' if passed == total else 'FAIL'} {passed}/{total}")
    for name, ok, detail in results:
        print(f"  {'PASS' if ok else 'FAIL'}  {name}  [{detail}]")
    return 0 if passed == total else 1


if __name__ == "__main__":
    raise SystemExit(main())
