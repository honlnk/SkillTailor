"""P01-06 在线验收：30 号订单完整结果 + 四类异常案例的真实链路判定。

案例定义（与契约错误码一一对应）：
- 正常：A 经 HTTP 查 30 号订单 → 客户 Company AA，明细 Beer×100、Dried Plums×30；
- 不存在订单：200 + status=empty（与失败严格区分）；
- 未授权订单：B 查 30（orders 与 order_details）→ 200 empty（不泄露存在性）；
- 查询超时：受控慢上游（接受连接但 10s 不响应）→ 504 query_timeout；
- 网关不可用：无监听端口 → 503 query_gateway_unavailable。
"""

import asyncio
import pathlib
import socket
import sys
import threading
import time

ROOT = pathlib.Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "backend"))

from fastapi.testclient import TestClient  # noqa: E402

from app.infrastructure.config import Settings  # noqa: E402
from app.main import create_app  # noqa: E402

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
import atexit  # noqa: E402

from actor_harness import ensure_actor_pair, ensure_admin  # noqa: E402

ADMIN, _cleanup_admin = ensure_admin("p0106adm")
ID_A, ID_B, _cleanup_actors = ensure_actor_pair("p0106v")
atexit.register(_cleanup_admin)
atexit.register(_cleanup_actors)

from app.modules.tools.authorization import get_actor_scope, unrestricted_actor  # noqa: E402
from app.modules.tools.query_database import (  # noqa: E402
    QueryDatabaseInput,
    QueryFilter,
    QueryGatewayUnavailable,
    QueryTimeoutError,
    run_query_database,
)

results: list[tuple[str, bool, str]] = []


def record(name: str, ok: bool, detail: str) -> None:
    results.append((name, ok, detail))


def free_port() -> int:
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    port = s.getsockname()[1]
    s.close()
    return port


def main() -> int:
    app = create_app(process="api")
    url = "/api/admin/tools/query-database"

    with TestClient(app) as client:
        # ---------- 正常：30 号订单完整结果（以 A 身份走真实 HTTP 栈） ----------
        resp = client.post(url, headers=ADMIN,
                           json={"actor_user_id": ID_A, "datasource": "demo-business", "resource": "orders",
                                 "filters": [{"field": "id", "op": "eq", "value": 30}],
                                 "fields": ["id", "customer_id", "order_date"]})
        order = resp.json()
        ok = resp.status_code == 200 and order["status"] == "ok" and len(order["data"]) == 1 \
            and order["data"][0]["customer_id"] == 27
        record("case:normal_order30_header", ok, f"HTTP {resp.status_code} customer_id={order['data'][0]['customer_id'] if ok else '-'}")

        resp = client.post(url, headers=ADMIN,
                           json={"actor_user_id": ID_A, "datasource": "demo-business", "resource": "customers",
                                 "filters": [{"field": "id", "op": "eq", "value": 27}],
                                 "fields": ["id", "company"]})
        cust = resp.json()
        ok = resp.status_code == 200 and cust["status"] == "ok" and cust["data"][0]["company"] == "Company AA"
        record("case:order30_customer_is_company_aa", ok, f"company={cust['data'][0]['company'] if ok else '-'}")

        resp = client.post(url, headers=ADMIN,
                           json={"actor_user_id": ID_A, "datasource": "demo-business", "resource": "order_details",
                                 "filters": [{"field": "order_id", "op": "eq", "value": 30}],
                                 "fields": ["product_id", "quantity"]})
        details = resp.json()
        rows = {(row["product_id"], int(row["quantity"])) for row in details.get("data", [])}
        product_ids = [pid for pid, _ in rows]

        resp = client.post(url, headers=ADMIN,
                           json={"actor_user_id": ID_A, "datasource": "demo-business", "resource": "products",
                                 "filters": [{"field": "id", "op": "in", "value": product_ids}],
                                 "fields": ["id", "product_name"]})
        name_by_id = {row["id"]: row["product_name"] for row in resp.json().get("data", [])}
        got = {name_by_id[pid]: qty for pid, qty in rows}
        ok = (resp.status_code == 200 and len(rows) == 2
              and got.get("Northwind Traders Beer") == 100
              and got.get("Northwind Traders Dried Plums") == 30)
        record("case:order30_items_beer100_plums30", ok,
               f"items={{{', '.join(f'{k}x{v}' for k, v in sorted(got.items()))}}}" if ok else f"raw={got}")

        # ---------- 不存在订单：空结果与失败严格区分 ----------
        resp = client.post(url, headers=ADMIN,
                           json={"datasource": "demo-business", "resource": "orders",
                                 "filters": [{"field": "id", "op": "eq", "value": 99999}]})
        body = resp.json()
        record("case:not_found_order_empty_200",
               resp.status_code == 200 and body.get("status") == "empty" and body.get("data") == [],
               f"HTTP {resp.status_code} status={body.get('status')}")

        # ---------- 未授权订单：B 两路径都拿到空（不泄露存在性） ----------
        resp = client.post(url, headers=ADMIN,
                           json={"actor_user_id": ID_B, "datasource": "demo-business", "resource": "orders",
                                 "filters": [{"field": "id", "op": "eq", "value": 30}]})
        record("case:unauth_order_b_orders_empty",
               resp.status_code == 200 and resp.json().get("status") == "empty",
               f"HTTP {resp.status_code} status={resp.json().get('status')}")
        resp = client.post(url, headers=ADMIN,
                           json={"actor_user_id": ID_B, "datasource": "demo-business", "resource": "order_details",
                                 "filters": [{"field": "order_id", "op": "eq", "value": 30}]})
        record("case:unauth_order_b_details_empty",
               resp.status_code == 200 and resp.json().get("status") == "empty",
               f"HTTP {resp.status_code} status={resp.json().get('status')}")

    # ---------- 查询超时：受控慢上游（真实 socket，接受连接后挂起） ----------
    slow_port = free_port()

    def slow_peer() -> None:
        srv = socket.socket()
        srv.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        srv.bind(("127.0.0.1", slow_port))
        srv.listen(1)
        conn, _ = srv.accept()
        time.sleep(10)  # 超过 5s 超时预算后才关闭
        conn.close()
        srv.close()

    threading.Thread(target=slow_peer, daemon=True).start()
    time.sleep(0.2)

    slow_settings = Settings()
    slow_settings.db2rest_url = f"http://127.0.0.1:{slow_port}"
    started = time.monotonic()
    try:
        asyncio.run(run_query_database(
            QueryDatabaseInput(datasource="demo-business", resource="orders", limit=1),
            actor=unrestricted_actor(), settings=slow_settings))
        record("case:timeout_504", False, "未触发超时")
    except QueryTimeoutError as exc:
        elapsed = time.monotonic() - started
        record("case:timeout_504", exc.code == "query_timeout" and 4 <= elapsed < 9,
               f"{exc.code} at {elapsed:.1f}s")

    # ---------- 网关不可用：无监听端口 ----------
    dead_port = free_port()
    dead_settings = Settings()
    dead_settings.db2rest_url = f"http://127.0.0.1:{dead_port}"
    try:
        asyncio.run(run_query_database(
            QueryDatabaseInput(datasource="demo-business", resource="orders", limit=1),
            actor=unrestricted_actor(), settings=dead_settings))
        record("case:gateway_unavailable_503", False, "未触发不可用")
    except QueryGatewayUnavailable as exc:
        record("case:gateway_unavailable_503", exc.code == "query_gateway_unavailable", f"{exc.code}")

    # 对照：真实网关正常时延量级
    r = asyncio.run(run_query_database(
        QueryDatabaseInput(datasource="demo-business", resource="orders", limit=1),
        actor=get_actor_scope(ID_A)))
    record("case:real_gateway_contrast_ok", r.status == "ok", f"rows={len(r.data)}")

    passed = sum(1 for _, ok, _ in results if ok)
    total = len(results)
    print(f"\nRESULT: {'PASS' if passed == total else 'FAIL'} {passed}/{total}")
    for name, ok, detail in results:
        print(f"  {'PASS' if ok else 'FAIL'}  {name}  [{detail}]")
    return 0 if passed == total else 1


if __name__ == "__main__":
    raise SystemExit(main())
