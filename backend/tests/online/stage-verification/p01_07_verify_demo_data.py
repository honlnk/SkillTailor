"""P01-07 在线验收：合成库存快照与只读工单经真实链路可查、可复现、范围受控。

覆盖：快照口径（单位/可用量/快照时间）与缺货用例、product 关联一致、工单只读
（网关写 401）、A/B 工单范围隔离、重初始化幂等（结果回到同一状态）。
不输出密钥；失败退出码 1。
"""

import asyncio
import pathlib
import subprocess
import sys

ROOT = pathlib.Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / "backend"))

import httpx  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

from app.main import create_app  # noqa: E402

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
import atexit  # noqa: E402

from actor_harness import ensure_actor_pair, ensure_admin  # noqa: E402

ADMIN, _cleanup_admin = ensure_admin("p0107adm")
ID_A, ID_B, _cleanup_actors = ensure_actor_pair("p0107v")
atexit.register(_cleanup_admin)
atexit.register(_cleanup_actors)

from app.modules.tools.authorization import get_actor_scope, unrestricted_actor  # noqa: E402
from app.modules.tools.query_database import QueryDatabaseInput, QueryFilter, run_query_database  # noqa: E402

results: list[tuple[str, bool, str]] = []


def record(name: str, ok: bool, detail: str) -> None:
    results.append((name, ok, detail))


def q(actor, **kw):
    base = {"datasource": "demo-business"}
    base.update(kw)
    return asyncio.run(run_query_database(QueryDatabaseInput(**base), actor=actor))


def main() -> int:
    A = get_actor_scope(ID_A)
    B = get_actor_scope(ID_B)
    admin = unrestricted_actor()

    # ---------- 库存快照：口径与用例 ----------
    r = q(admin, resource="inventory_snapshot", limit=10,
          fields=["id", "product_id", "unit", "available_quantity", "snapshot_time", "note"])
    rows = r.data
    ok = r.status == "ok" and len(rows) == 3
    by_note = {row["note"]: row for row in rows}
    ok = ok and {n[:4] for n in by_note} == {"充足用例", "缺货用例", "偏低用例"}
    qty = {n: float(v["available_quantity"]) for n, v in by_note.items()}
    ok = ok and qty.get("充足用例：30 号订单商品", -1) == 240.0 and qty.get("缺货用例：30 号订单商品", -1) == 0.0
    record("inventory:three_cases_reproducible", ok,
           f"rows={len(rows)} qty={{{', '.join(f'{k[:2]}={v:g}' for k, v in qty.items())}}}" if ok else f"raw={qty}")

    # 快照的 product_id 确实对应订单 30 的两件商品（Beer / Dried Plums）
    product_ids = {row["product_id"] for row in rows if "30 号订单商品" in (row["note"] or "")}
    r2 = q(admin, resource="products", filters=[QueryFilter(field="id", op="in", value=sorted(product_ids))],
           fields=["id", "product_name"])
    names = {row["product_name"] for row in r2.data}
    record("inventory:linked_to_order30_products",
           r2.status == "ok" and names == {"Northwind Traders Beer", "Northwind Traders Dried Plums"},
           f"names={sorted(names)}")

    # 快照时间口径统一（同一批次），单位非空
    times = {row["snapshot_time"] for row in rows}
    units = all(row["unit"] for row in rows)
    record("inventory:snapshot_time_and_units_explicit",
           len(times) == 1 and units, f"snapshot_times={sorted(times)} units_ok={units}")

    # 缺货筛选：available_quantity==0 恰好一行
    r3 = q(admin, resource="inventory_snapshot",
           filters=[QueryFilter(field="available_quantity", op="eq", value=0)])
    record("inventory:out_of_stock_filterable", r3.status == "ok" and len(r3.data) == 1, f"rows={len(r3.data)}")

    # ---------- 工单：只读 + A/B 范围 ----------
    r = q(admin, resource="tickets", limit=10, fields=["id", "code", "customer_id", "status"])
    codes = {row["code"]: row for row in r.data}
    ok = r.status == "ok" and len(codes) == 3 and codes["T-1001"]["status"] == "open" \
        and codes["T-1002"]["status"] == "closed"
    record("tickets:seed_rows_and_statuses", ok, f"rows={len(codes)}")

    r = q(A, resource="tickets", limit=10, fields=["code"])
    visible = {row["code"] for row in r.data}
    record("tickets:A_scope_sees_own_only", visible == {"T-1001", "T-1003"}, f"codes={sorted(visible)}")

    r = q(B, resource="tickets", limit=10, fields=["code"])
    visible = {row["code"] for row in r.data}
    record("tickets:B_scope_sees_own_only", visible == {"T-1002"}, f"codes={sorted(visible)}")

    r = q(A, resource="tickets", filters=[QueryFilter(field="code", op="eq", value="T-1002")])
    record("tickets:A_cross_code_denied", r.status == "empty", f"status={r.status}")

    r = q(A, resource="inventory_snapshot", limit=10)
    record("inventory:global_for_scoped_user", r.status == "ok" and len(r.data) == 3, f"rows={len(r.data)}")

    # 工单写路径在网关层被拒（工具面本身无写能力，此处证明即便直达网关也无法创建）
    env = {}
    for line in (ROOT / ".env").read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if line and not line.startswith("#") and "=" in line:
            k, v = line.split("=", 1)
            env[k.strip()] = v.strip()
    resp = httpx.post(
        "http://127.0.0.1:8080/v1/rdbms/db/tickets",
        headers={"X-API-KEY": env["DB2REST_API_KEY"]},
        json={"id": 99, "code": "T-HACK", "customer_id": 1, "subject": "x",
              "status": "open", "created_at": "2026-11-01 00:00:00"},
        timeout=8.0,
    )
    record("tickets:create_denied_at_gateway", resp.status_code in (401, 403), f"HTTP {resp.status_code}")

    # ---------- HTTP 层 ----------
    app = create_app(process="api")
    with TestClient(app) as client:
        resp = client.post("/api/admin/tools/query-database",
                           headers=ADMIN,
                           json={"actor_user_id": ID_B, "datasource": "demo-business", "resource": "tickets",
                                 "fields": ["code"]})
        visible = {row["code"] for row in resp.json().get("data", [])}
        record("http:B_tickets_scoped", resp.status_code == 200 and visible == {"T-1002"},
               f"codes={sorted(visible)}")

    # ---------- 重初始化幂等：结果回到同一状态 ----------
    before = q(admin, resource="inventory_snapshot", limit=10)
    proc = subprocess.run(
        [str(ROOT / "backend/.venv/Scripts/python.exe"), str(ROOT / "scripts/demo/init_work1_demo.py")],
        capture_output=True, text=True,
    )
    after = q(admin, resource="inventory_snapshot", limit=10)
    same = (proc.returncode == 0 and before.data == after.data)
    record("reinit:idempotent_same_state", same, f"rc={proc.returncode}")

    passed = sum(1 for _, ok, _ in results if ok)
    total = len(results)
    print(f"\nRESULT: {'PASS' if passed == total else 'FAIL'} {passed}/{total}")
    for name, ok, detail in results:
        print(f"  {'PASS' if ok else 'FAIL'}  {name}  [{detail}]")
    return 0 if passed == total else 1


if __name__ == "__main__":
    raise SystemExit(main())
