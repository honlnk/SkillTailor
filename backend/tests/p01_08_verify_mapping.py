"""P01-08 在线验收：docs/northwind.md 的 O1001 演示映射可按文档执行且逐项属实。

对照文档《O1001 演示映射与测试身份》逐条验证：
- O1001 是合成编号：把它（任何大小写）当 orders.id 筛选值 → 422 query_validation_failed；
- 文档查询路径可执行：orders(id=30) → customers(id=customer_id) → order_details(order_id=30)
  → products(in 明细 product_id)，预期 Company AA、Beer×100、Dried Plums×30；
- 授权对照：A 可见订单 30 与 57；B 两条路径均空；
- 库存/工单样例：Beer 240、Dried Plums 0（O1001 缺货用例）、偏低 5；
  T-1001（27/30/open）归 A，T-1002（6）归 B，T-1003（1）归 A。
"""

import pathlib
import sys

ROOT = pathlib.Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "backend"))

from fastapi.testclient import TestClient  # noqa: E402

from app.main import create_app  # noqa: E402

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
import atexit  # noqa: E402

from actor_harness import ensure_actor_pair, ensure_admin  # noqa: E402

ADMIN, _cleanup_admin = ensure_admin("p0108adm")
ID_A, ID_B, _cleanup_actors = ensure_actor_pair("p0108v")
atexit.register(_cleanup_admin)
atexit.register(_cleanup_actors)


results: list[tuple[str, bool, str]] = []


def record(name: str, ok: bool, detail: str) -> None:
    results.append((name, ok, detail))


def query(client: TestClient, user: str, resource: str, filters: dict, fields: list[str]):
    resp = client.post(
        "/api/admin/tools/query-database",
        headers=ADMIN,
        json={"datasource": "demo-business", "resource": resource, "actor_user_id": user,
              "filters": [filters], "fields": fields},
    )
    return resp


def main() -> int:
    app = create_app(process="api")

    with TestClient(app) as client:
        # ---------- O1001 是合成编号：字符串值进入数字主键筛选被类型校验拒绝 ----------
        for spelling in ("O1001", "o1001"):
            resp = query(client, ID_A, "orders",
                         {"field": "id", "op": "eq", "value": spelling}, ["id"])
            body = resp.json()
            record(f"map:{spelling}_as_id_rejected_422",
                   resp.status_code == 422 and body.get("error", {}).get("code") == "query_validation_failed",
                   f"HTTP {resp.status_code} code={body.get('error', {}).get('code')}")

        # ---------- 文档查询路径：orders → customers ----------
        resp = query(client, ID_A, "orders", {"field": "id", "op": "eq", "value": 30},
                     ["id", "customer_id"])
        rows = resp.json().get("data", [])
        ok = resp.status_code == 200 and len(rows) == 1 and rows[0]["customer_id"] == 27
        record("map:orders30_customer_id_27", ok,
               f"HTTP {resp.status_code} customer_id={rows[0]['customer_id'] if ok else '-'}")

        resp = query(client, ID_A, "customers", {"field": "id", "op": "eq", "value": 27},
                     ["id", "company"])
        rows = resp.json().get("data", [])
        record("map:customer27_company_aa",
               resp.status_code == 200 and rows and rows[0]["company"] == "Company AA",
               f"company={rows[0]['company'] if rows else '-'}")

        # ---------- order_details → products：Beer×100 / Dried Plums×30 ----------
        resp = query(client, ID_A, "order_details", {"field": "order_id", "op": "eq", "value": 30},
                     ["product_id", "quantity"])
        pairs = {(r["product_id"], int(r["quantity"])) for r in resp.json().get("data", [])}
        resp = query(client, ID_A, "products",
                     {"field": "id", "op": "in", "value": [pid for pid, _ in pairs]},
                     ["id", "product_name"])
        name_by_id = {r["id"]: r["product_name"] for r in resp.json().get("data", [])}
        got = {name_by_id[pid]: qty for pid, qty in pairs}
        record("map:details_beer100_plums30",
               got.get("Northwind Traders Beer") == 100
               and got.get("Northwind Traders Dried Plums") == 30,
               f"items={{{', '.join(f'{k}x{v}' for k, v in sorted(got.items()))}}}")

        # ---------- 授权对照：A 可见 30 与 57；B 两条路径空 ----------
        resp = query(client, ID_A, "orders", {"field": "id", "op": "eq", "value": 57},
                     ["id", "customer_id"])
        rows = resp.json().get("data", [])
        record("map:a_sees_order57_customer27",
               resp.status_code == 200 and len(rows) == 1 and rows[0]["customer_id"] == 27,
               f"rows={len(rows)} customer_id={rows[0]['customer_id'] if rows else '-'}")

        for resource, f in (("orders", {"field": "id", "op": "eq", "value": 30}),
                            ("order_details", {"field": "order_id", "op": "eq", "value": 30})):
            resp = query(client, ID_B, resource, f, ["id"])
            record(f"map:b_{resource}_30_empty",
                   resp.status_code == 200 and resp.json().get("status") == "empty",
                   f"HTTP {resp.status_code} status={resp.json().get('status')}")

        # ---------- 库存样例：240 / 0（O1001 缺货用例）/ 5 ----------
        resp = query(client, ID_A, "products",
                     {"field": "product_name", "op": "in",
                      "value": ["Northwind Traders Beer", "Northwind Traders Dried Plums"]},
                     ["id", "product_name"])
        ids = {r["product_name"]: r["id"] for r in resp.json().get("data", [])}
        resp = query(client, ID_A, "inventory_snapshot",
                     {"field": "product_id", "op": "in", "value": sorted(ids.values())},
                     ["product_id", "available_quantity", "unit"])
        qty = {r["product_id"]: float(r["available_quantity"]) for r in resp.json().get("data", [])}
        record("map:inventory_beer240_plums0",
               qty.get(ids["Northwind Traders Beer"]) == 240.0
               and qty.get(ids["Northwind Traders Dried Plums"]) == 0.0,
               f"beer={qty.get(ids['Northwind Traders Beer'])} plums={qty.get(ids['Northwind Traders Dried Plums'])}")

        resp = query(client, ID_A, "inventory_snapshot",
                     {"field": "available_quantity", "op": "lte", "value": 10},
                     ["product_id", "available_quantity"])
        rows = resp.json().get("data", [])
        lows = sorted(float(r["available_quantity"]) for r in rows)
        record("map:inventory_shortage0_low5_only",
               resp.status_code == 200 and lows == [0.0, 5.0],
               f"lte10 rows={lows}")

        # ---------- 工单样例归属 ----------
        expect = {
            "T-1001": (ID_A, 27, 30, "open"),
            "T-1003": (ID_A, 1, None, "open"),
            "T-1002": (ID_B, 6, None, "closed"),
        }
        for code, (user, cust, order, status) in expect.items():
            resp = query(client, user, "tickets", {"field": "code", "op": "eq", "value": code},
                         ["customer_id", "order_id", "status"])
            rows = resp.json().get("data", [])
            got_row = rows[0] if rows else {}
            record(f"map:ticket_{code.lower()}_{user}",
                   rows and got_row.get("customer_id") == cust
                   and got_row.get("order_id") == order and got_row.get("status") == status,
                   f"rows={len(rows)} row={got_row or '-'}")

    passed = sum(1 for _, ok, _ in results if ok)
    total = len(results)
    print(f"\nRESULT: {'PASS' if passed == total else 'FAIL'} {passed}/{total}")
    for name, ok, detail in results:
        print(f"  {'PASS' if ok else 'FAIL'}  {name}  [{detail}]")
    return 0 if passed == total else 1


if __name__ == "__main__":
    raise SystemExit(main())
