"""P01-05 在线验收：测试用户 A/B 客户范围授权在真实链路（服务层 + FastAPI HTTP）下不可绕过。

不输出密钥与业务查询值；失败退出码 1。
"""

import asyncio
import pathlib
import sys

ROOT = pathlib.Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "backend"))

from fastapi.testclient import TestClient  # noqa: E402

from app.main import create_app  # noqa: E402

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
import atexit  # noqa: E402

from actor_harness import ensure_actor_pair, ensure_admin  # noqa: E402

ADMIN, _cleanup_admin = ensure_admin("p0105adm")
ID_A, ID_B, _cleanup_actors = ensure_actor_pair("p0105v")
atexit.register(_cleanup_admin)
atexit.register(_cleanup_actors)

from app.modules.tools.authorization import ActorScope, get_actor_scope  # noqa: E402
from app.modules.tools.query_database import (  # noqa: E402
    QueryDatabaseInput,
    QueryPermissionDenied,
    QueryFilter,
    run_query_database,
)

A = get_actor_scope(ID_A)
B = get_actor_scope(ID_B)
assert A is not None and B is not None

results: list[tuple[str, bool, str]] = []


def record(name: str, ok: bool, detail: str) -> None:
    results.append((name, ok, detail))


def q(actor: ActorScope, **kw):
    base = {"datasource": "demo-business", "resource": "orders"}
    base.update(kw)
    return asyncio.run(run_query_database(QueryDatabaseInput(**base), actor=actor))


def main() -> int:
    # ---------- 服务层：范围收敛 ----------
    r = q(A, limit=200, fields=["id", "customer_id"])
    cids = {row["customer_id"] for row in r.data}
    record("A:orders_within_scope",
           r.status == "ok" and cids <= {1, 3, 4, 27} and any(row["id"] == 30 for row in r.data),
           f"rows={len(r.data)} customers={sorted(cids)}")

    r = q(B, limit=200, fields=["id", "customer_id"])
    cids = {row["customer_id"] for row in r.data}
    record("B:orders_within_scope",
           r.status == "ok" and cids <= {6, 7, 8} and all(row["id"] != 30 for row in r.data),
           f"rows={len(r.data)} customers={sorted(cids)}")

    # ---------- 服务层：越权筛选被 AND 交集压空 ----------
    r = q(A, filters=[QueryFilter(field="customer_id", op="eq", value=6)])
    record("A:cross_filter_b_customer_empty", r.status == "empty", f"status={r.status}")

    r = q(B, filters=[QueryFilter(field="id", op="eq", value=30)])
    record("B:order30_denied", r.status == "empty", f"status={r.status}")

    # ---------- 关联资源防绕过 ----------
    r = q(A, resource="order_details", filters=[QueryFilter(field="order_id", op="eq", value=30)],
          fields=["id", "order_id", "quantity"])
    record("A:details_of_order30_ok", r.status == "ok" and len(r.data) == 2, f"rows={len(r.data)}")

    r = q(B, resource="order_details", filters=[QueryFilter(field="order_id", op="eq", value=30)])
    record("B:details_of_order30_empty", r.status == "empty", f"status={r.status}")

    b_order = q(B, limit=1, fields=["id"]).data[0]["id"]  # B 名下某订单
    r = q(A, resource="order_details", filters=[QueryFilter(field="order_id", op="eq", value=b_order)])
    record("A:details_of_b_order_empty", r.status == "empty", f"order={b_order}")

    r = q(A, resource="customers", limit=200, fields=["id"])
    visible = {row["id"] for row in r.data}
    record("A:customers_within_scope", visible == {1, 3, 4, 27}, f"visible={sorted(visible)}")

    r = q(A, resource="customers",
          filters=[QueryFilter(field="id", op="in", value=[6, 27])], fields=["id"])
    record("A:customers_cross_in_returns_only_own",
           r.status == "ok" and {row["id"] for row in r.data} == {27}, f"rows={len(r.data)}")

    r = q(A, resource="products", limit=5, fields=["id"])
    record("A:products_global_readable", r.status == "ok" and len(r.data) == 5, f"rows={len(r.data)}")

    # ---------- 未知身份 fail-closed ----------
    try:
        q(ActorScope(user="mallory", customer_ids=frozenset({1})))
        record("unknown_actor:denied", False, "未拒绝")
    except QueryPermissionDenied:
        record("unknown_actor:denied", True, "403 query_permission_denied")

    # ---------- HTTP 层：管理员会话 + actor_user_id 正式上下文（P03-04） ----------
    app = create_app(process="api")
    url = "/api/admin/tools/query-database"
    with TestClient(app) as client:
        resp = client.post(url, headers=ADMIN,
                           json={"actor_user_id": ID_A, "datasource": "demo-business", "resource": "orders",
                                 "limit": 200, "fields": ["id", "customer_id"]})
        body = resp.json()
        ids = {row["customer_id"] for row in body.get("data", [])}
        record("http:A_actor_scoped",
               resp.status_code == 200 and ids <= {1, 3, 4, 27} and any(row["id"] == 30 for row in body["data"]),
               f"HTTP {resp.status_code} rows={len(body.get('data', []))}")

        resp = client.post(url, headers=ADMIN,
                           json={"actor_user_id": ID_B, "datasource": "demo-business", "resource": "orders",
                                 "filters": [{"field": "id", "op": "eq", "value": 30}]})
        record("http:B_actor_order30_empty",
               resp.status_code == 200 and resp.json().get("status") == "empty",
               f"HTTP {resp.status_code}")

        resp = client.post(url, headers=ADMIN,
                           json={"datasource": "demo-business", "resource": "orders", "limit": 1})
        record("http:admin_unrestricted",
               resp.status_code == 200 and resp.json().get("page", {}).get("limit") == 1,
               f"HTTP {resp.status_code}")

        resp = client.post(url, headers=ADMIN,
                           json={"datasource": "demo-business", "resource": "orders", "actor_user_id": "no-such-user"})
        code = resp.json().get("error", {}).get("code")
        record("http:unknown_actor_403",
               resp.status_code == 403 and code == "permission_denied",
               f"HTTP {resp.status_code} code={code}")

    passed = sum(1 for _, ok, _ in results if ok)
    total = len(results)
    print(f"\nRESULT: {'PASS' if passed == total else 'FAIL'} {passed}/{total}")
    for name, ok, detail in results:
        print(f"  {'PASS' if ok else 'FAIL'}  {name}  [{detail}]")
    return 0 if passed == total else 1


if __name__ == "__main__":
    raise SystemExit(main())
