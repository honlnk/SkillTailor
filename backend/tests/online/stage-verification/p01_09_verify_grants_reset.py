"""P01-09 在线验收：补充 schema 受限读权限核验 + 幂等初始化/仅自建样例重置。

验证内容：
- 授权面：northwind_reader 恰好持有 USAGE + northwind.* SELECT + skilltailor_demo.* SELECT，
  无任何写权限（实测 INSERT 被拒）；skilltailor_demo 授权独立可回收（REVOKE 后失去、GRANT 后恢复）；
- 重置面：污染 skilltailor_demo（改值+加行）→ `init_skilltailor_demo.py --reset` → 恢复固定种子 3+3；
  连续两次 --reset 结果一致；northwind 与应用库 skilltailor 的表行数在重置前后不变。

凭据从根目录 .env 读取；不回显任何密钥。
"""

import pathlib
import subprocess
import sys

import pymysql

ROOT = pathlib.Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / "backend"))

env = {}
for line in (ROOT / ".env").read_text(encoding="utf-8").splitlines():
    line = line.strip()
    if line and not line.startswith("#") and "=" in line:
        k, v = line.split("=", 1)
        env[k.strip()] = v.strip()

results: list[tuple[str, bool, str]] = []


def record(name: str, ok: bool, detail: str) -> None:
    results.append((name, ok, detail))


def root_conn() -> pymysql.connections.Connection:
    return pymysql.connect(host="127.0.0.1", port=int(env.get("MYSQL_PORT", "3306")),
                           user="root", password=env["MYSQL_ROOT_PASSWORD"],
                           charset="utf8mb4", autocommit=True)


def reader_conn() -> pymysql.connections.Connection:
    return pymysql.connect(host="127.0.0.1", port=int(env.get("MYSQL_PORT", "3306")),
                           user=env["MYSQL_NORTHWIND_USER"], password=env["MYSQL_NORTHWIND_PASSWORD"],
                           charset="utf8mb4", autocommit=True)


def table_fingerprint(conn, schema: str, tables: list[str]) -> dict[str, tuple[int, int]]:
    out = {}
    with conn.cursor() as cur:
        for t in tables:
            cur.execute(f"SELECT COUNT(*), COALESCE(SUM(id), 0) FROM {schema}.{t}")
            out[t] = tuple(int(v) for v in cur.fetchone())
    return out


NORTHWIND_TABLES = ["orders", "order_details", "customers", "products",
                    "inventory_transactions", "suppliers", "invoices"]
SKILLTAILOR_TABLES = ["jobs", "runs", "run_steps", "run_events", "task_notifications", "user_questions"]


def demo_state(conn) -> tuple[dict[int, tuple], dict[int, tuple]]:
    with conn.cursor() as cur:
        cur.execute("SELECT id, product_id, unit, available_quantity, snapshot_time "
                    "FROM skilltailor_demo.inventory_snapshot ORDER BY id")
        inv = {r[0]: (r[1], r[2], float(r[3]), str(r[4])) for r in cur.fetchall()}
        cur.execute("SELECT id, code, customer_id, order_id, status FROM skilltailor_demo.tickets ORDER BY id")
        tik = {r[0]: (r[1], r[2], r[3], r[4]) for r in cur.fetchall()}
    return inv, tik


def run_init(*args: str) -> int:
    proc = subprocess.run([sys.executable, str(ROOT / "scripts" / "demo" / "init_skilltailor_demo.py"), *args],
                          capture_output=True, text=True)
    if proc.returncode != 0:
        print(proc.stdout, proc.stderr)
    return proc.returncode


def main() -> int:
    # ---------- 授权面：SHOW GRANTS 恰三条且无写权限 ----------
    conn = root_conn()
    try:
        with conn.cursor() as cur:
            cur.execute(f"SHOW GRANTS FOR %s@'%%'", (env["MYSQL_NORTHWIND_USER"],))
            grants = sorted(r[0] for r in cur.fetchall())
        expected = sorted([
            f"GRANT USAGE ON *.* TO `{env['MYSQL_NORTHWIND_USER']}`@`%`",
            f"GRANT SELECT ON `northwind`.* TO `{env['MYSQL_NORTHWIND_USER']}`@`%`",
            f"GRANT SELECT ON `skilltailor_demo`.* TO `{env['MYSQL_NORTHWIND_USER']}`@`%`",
        ])
        record("grants:exact_three_select_only", grants == expected,
               f"{len(grants)} grants, all_match={grants == expected}")

        # ---------- 授权独立可回收：REVOKE skilltailor_demo → 失去；GRANT → 恢复 ----------
        try:
            with conn.cursor() as cur:
                cur.execute(f"REVOKE SELECT ON skilltailor_demo.* FROM %s@'%%'",
                            (env["MYSQL_NORTHWIND_USER"],))
            try:
                rc = reader_conn()
                try:
                    with rc.cursor() as cur:
                        cur.execute("SELECT COUNT(*) FROM skilltailor_demo.tickets")
                    revoked = False  # 仍可读 = 回收未生效
                except pymysql.err.OperationalError:
                    revoked = True
                rc.close()
            except pymysql.err.OperationalError:
                revoked = True  # 连接/访问被拒同样证明回收生效
            # northwind 授权不受影响
            rc = reader_conn()
            try:
                with rc.cursor() as cur:
                    cur.execute("SELECT COUNT(*) FROM northwind.orders")
                    nw_ok = True
            except pymysql.err.OperationalError:
                nw_ok = False
            rc.close()
            record("grants:skilltailor_demo_revocable_independently", revoked and nw_ok,
                   f"skilltailor_demo_denied_after_revoke={revoked}, northwind_still_readable={nw_ok}")
        finally:
            with conn.cursor() as cur:
                cur.execute(f"GRANT SELECT ON skilltailor_demo.* TO %s@'%%'",
                            (env["MYSQL_NORTHWIND_USER"],))
        rc = reader_conn()
        try:
            with rc.cursor() as cur:
                cur.execute("SELECT COUNT(*) FROM skilltailor_demo.tickets")
                restored = True
        except pymysql.err.OperationalError:
            restored = False
        rc.close()
        record("grants:restored_after_regrant", restored, f"skilltailor_demo_readable={restored}")

        # ---------- 只读账号写拒绝（northwind 与 skilltailor_demo 均拒） ----------
        rc = reader_conn()
        write_denied = []
        with rc.cursor() as cur:
            for sql in ("INSERT INTO skilltailor_demo.tickets (id, code, customer_id, subject, status, created_at) "
                        "VALUES (999, 'T-X', 1, 'x', 'open', NOW())",
                        "INSERT INTO northwind.orders (customer_id, order_date) VALUES (1, NOW())",
                        "UPDATE skilltailor_demo.inventory_snapshot SET available_quantity = 1 WHERE id = 1",
                        "DELETE FROM skilltailor_demo.tickets WHERE id = 1"):
                try:
                    cur.execute(sql)
                    write_denied.append(False)
                except pymysql.err.OperationalError:
                    write_denied.append(True)
        rc.close()
        record("grants:reader_all_writes_denied", all(write_denied),
               f"denied={write_denied.count(True)}/4")

        # ---------- 重置面：污染 → --reset → 固定种子恢复 ----------
        nw_before = table_fingerprint(conn, "northwind", NORTHWIND_TABLES)
        w1_before = table_fingerprint(conn, "skilltailor", SKILLTAILOR_TABLES)

        with conn.cursor() as cur:
            cur.execute("UPDATE skilltailor_demo.inventory_snapshot SET available_quantity=999, note='污染' WHERE id=2")
            cur.execute("UPDATE skilltailor_demo.tickets SET status='corrupted' WHERE id=1")
            cur.execute("INSERT INTO skilltailor_demo.inventory_snapshot (id, product_id, unit, available_quantity, snapshot_time) "
                        "VALUES (99, 99, '污染单位', 1.0, '2026-11-01 00:00:00')")
            cur.execute("INSERT INTO skilltailor_demo.tickets (id, code, customer_id, subject, status, created_at) "
                        "VALUES (99, 'T-9999', 1, '污染行', 'open', '2026-11-01 00:00:00')")

        rc = run_init("--reset")
        inv, tik = demo_state(conn)
        ok = (rc == 0 and set(inv) == {1, 2, 3} and set(tik) == {1, 2, 3}
              and inv[1][1] == "箱（24 瓶）" and inv[1][2] == 240.0
              and inv[2][1] == "袋（500g）" and inv[2][2] == 0.0
              and inv[3][1] == "盒" and inv[3][2] == 5.0
              and all(v[3] == "2026-11-01 00:00:00" for v in inv.values())
              and tik[1] == ("T-1001", 27, 30, "open")
              and tik[2] == ("T-1002", 6, None, "closed")
              and tik[3] == ("T-1003", 1, None, "open"))
        record("reset:polluted_state_restored_to_seeds", ok,
               f"inv={{{', '.join(f'{k}:{v[2]}' for k, v in sorted(inv.items()))}}} "
               f"tickets={{{', '.join(f'{k}:{v[3]}' for k, v in sorted(tik.items()))}}}")

        # ---------- northwind 与应用库未受影响 ----------
        nw_after = table_fingerprint(conn, "northwind", NORTHWIND_TABLES)
        w1_after = table_fingerprint(conn, "skilltailor", SKILLTAILOR_TABLES)
        record("reset:northwind_untouched", nw_before == nw_after, f"changed={nw_before != nw_after}")
        record("reset:app_db_untouched", w1_before == w1_after, f"changed={w1_before != w1_after}")

        # ---------- 连续两次 --reset 结果一致（幂等） ----------
        run_init("--reset")
        run_init("--reset")
        inv2, tik2 = demo_state(conn)
        record("reset:double_reset_stable", inv2 == inv and tik2 == tik,
               f"same_state={inv2 == inv and tik2 == tik}")

        # ---------- 无参数模式仍可用（幂等 upsert） ----------
        rc = run_init()
        inv3, tik3 = demo_state(conn)
        record("reset:plain_init_still_works", rc == 0 and inv3 == inv and tik3 == tik,
               f"rc={rc} same_state={inv3 == inv and tik3 == tik}")
    finally:
        conn.close()

    passed = sum(1 for _, ok, _ in results if ok)
    total = len(results)
    print(f"\nRESULT: {'PASS' if passed == total else 'FAIL'} {passed}/{total}")
    for name, ok, detail in results:
        print(f"  {'PASS' if ok else 'FAIL'}  {name}  [{detail}]")
    return 0 if passed == total else 1


if __name__ == "__main__":
    raise SystemExit(main())
