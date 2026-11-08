"""P01-04 在线验收：query_database 经 FastAPI 适配层 → DB2Rest → MySQL 真实链路。

用 TestClient 驱动完整 ASGI 应用（POST /api/admin/tools/query-database），
适配器内部对网关发起真实 HTTP；MySQL 数据不经任何模拟。
不输出密钥与业务查询值；失败退出码 1。
"""

import asyncio
import pathlib
import sys

ROOT = pathlib.Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / "backend"))

from fastapi.testclient import TestClient  # noqa: E402

from app.main import create_app  # noqa: E402

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
import atexit  # noqa: E402

from actor_harness import ensure_actor_pair, ensure_admin  # noqa: E402

ADMIN, _cleanup_admin = ensure_admin("p0104adm")
ID_A, ID_B, _cleanup_actors = ensure_actor_pair("p0104v")
atexit.register(_cleanup_admin)
atexit.register(_cleanup_actors)

from app.modules.tools.authorization import unrestricted_actor  # noqa: E402
from app.modules.tools.query_database import (  # noqa: E402
    QueryDatabaseInput,
    QueryFilter,
    run_query_database,
)

results: list[tuple[str, bool, str]] = []


def record(name: str, ok: bool, detail: str) -> None:
    results.append((name, ok, detail))


def service(**kw) -> object:
    base = {"datasource": "demo-business", "resource": "orders"}
    base.update(kw)
    return asyncio.run(
        run_query_database(QueryDatabaseInput(**base), actor=unrestricted_actor())
    )


def main() -> int:
    # ---------- 服务层直连（同一函数被 HTTP 端点与 P05 Agent 调用） ----------
    r = service(filters=[QueryFilter(field="id", op="eq", value=30)], fields=["id", "customer_id"])
    ok = r.status == "ok" and len(r.data) == 1 and r.data[0].get("customer_id") == 27
    ok = ok and set(r.data[0].keys()) == {"id", "customer_id"}  # fields 生效
    record("svc:order30_fields_subset", ok, f"status={r.status} rows={len(r.data)}")

    r = service(filters=[QueryFilter(field="id", op="eq", value=-1)])
    record("svc:empty_is_not_failure", r.status == "empty" and r.data == [] and not r.page.truncated,
           f"status={r.status} rows={len(r.data)}")

    r = service(
        resource="customers",
        filters=[QueryFilter(field="company", op="like", value="Company AA")],
        fields=["id", "company"],
    )
    record("svc:like_quoted_space_value",
           r.status == "ok" and any(row.get("company") == "Company AA" for row in r.data),
           f"rows={len(r.data)}")

    r = service(filters=[QueryFilter(field="id", op="in", value=[30, 31])], fields=["id"])
    record("svc:in_two_ids", r.status == "ok" and len(r.data) == 2, f"rows={len(r.data)}")

    r = service(order_by="id", order_dir="desc", limit=5, fields=["id"])
    ids = [row["id"] for row in r.data]
    record("svc:sort_desc_real_order", ids == sorted(ids, reverse=True), f"ids={ids}")

    r = service(filters=[QueryFilter(field="order_date", op="gte", value="2006-01-01")], limit=3)
    record("svc:datetime_dateonly_normalized", r.status == "ok" and len(r.data) == 3, f"status={r.status}")

    r = service(limit=5000, fields=["id"])
    record("svc:limit_clamped_to_max",
           r.page.limit == 200 and not r.page.truncated and r.page.total_available is None,
           f"limit={r.page.limit} truncated={r.page.truncated}")

    r = service(resource="order_details", limit=10, fields=["id", "order_id"])
    record("svc:truncated_with_total",
           r.page.truncated and r.page.total_available == 58 and len(r.data) == 10,
           f"truncated={r.page.truncated} total={r.page.total_available}")

    r = service(filters=[QueryFilter(field="shipped_date", op="is_null")], limit=3, fields=["id"])
    record("svc:is_null_end_to_end", r.status in ("ok", "empty") and len(r.data) <= 3, f"status={r.status}")

    # ---------- FastAPI 真实 ASGI 栈 ----------
    app = create_app(process="api")
    with TestClient(app) as client:
        resp = client.post(
            "/api/admin/tools/query-database", headers=ADMIN,
            json={"datasource": "demo-business", "resource": "orders",
                  "filters": [{"field": "id", "op": "eq", "value": 30}],
                  "fields": ["id", "customer_id"]},
        )
        body = resp.json()
        record("http:200_envelope",
               resp.status_code == 200 and body.get("status") == "ok"
               and len(body.get("data", [])) == 1 and body["data"][0].get("customer_id") == 27
               and body.get("page", {}).get("limit") == 20,
               f"HTTP {resp.status_code}")

        resp = client.post(
            "/api/admin/tools/query-database", headers=ADMIN,
            json={"datasource": "demo-business", "resource": "orders",
                  "filters": [{"field": "id", "op": "eq", "value": -1}]},
        )
        body = resp.json()
        record("http:empty_200",
               resp.status_code == 200 and body.get("status") == "empty" and body["data"] == [],
               f"HTTP {resp.status_code}")

        resp = client.post(
            "/api/admin/tools/query-database", headers=ADMIN,
            json={"datasource": "demo-business", "resource": "users"},  # 应用库表名
        )
        body = resp.json()
        record("http:unknown_table_422_envelope",
               resp.status_code == 422 and body.get("error", {}).get("code") == "query_validation_failed",
               f"HTTP {resp.status_code} code={body.get('error', {}).get('code')}")

        resp = client.post(
            "/api/admin/tools/query-database", headers=ADMIN,
            json={"datasource": "demo-business", "resource": "orders",
                  "filters": [{"field": "id", "op": "eq", "value": "30 OR 1=1"}],  # 类型不符+注入串
                  },
        )
        body = resp.json()
        record("http:injection_rejected_422",
               resp.status_code == 422 and body.get("error", {}).get("code") == "query_validation_failed",
               f"HTTP {resp.status_code}")

        resp = client.post(
            "/api/admin/tools/query-database", headers=ADMIN,
            json={"datasource": "demo-business", "resource": "orders",
                  "sql": "SELECT * FROM skilltailor.users"},  # 原始 SQL 无承载位置
        )
        body = resp.json()
        record("http:raw_sql_key_forbidden",
               resp.status_code == 422 and body.get("error", {}).get("code") == "validation_failed",
               f"HTTP {resp.status_code} code={body.get('error', {}).get('code')}")

    passed = sum(1 for _, ok, _ in results if ok)
    total = len(results)
    print(f"\nRESULT: {'PASS' if passed == total else 'FAIL'} {passed}/{total}")
    for name, ok, detail in results:
        print(f"  {'PASS' if ok else 'FAIL'}  {name}  [{detail}]")
    return 0 if passed == total else 1


if __name__ == "__main__":
    raise SystemExit(main())
