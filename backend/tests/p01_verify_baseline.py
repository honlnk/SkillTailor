"""P01-01 复核：MySQL/Northwind/只读账号幂等验证（不写入任何数据）。"""

import os
import sys

import pymysql
from dotenv import load_dotenv

from pathlib import Path

load_dotenv(Path(__file__).resolve().parents[2] / ".env")

failures: list[str] = []


def check(name: str, ok: bool, detail: str = "") -> None:
    print(f"{'PASS' if ok else 'FAIL'} {name}" + (f" ({detail})" if detail else ""))
    if not ok:
        failures.append(name)


# 1) 应用账号对 northwind 无权限、对 work1 有权限
app = pymysql.connect(
    host="127.0.0.1", port=int(os.getenv("MYSQL_PORT", "3306")),
    user=os.getenv("MYSQL_USER"), password=os.getenv("MYSQL_PASSWORD"), database="work1",
)
cur = app.cursor()
cur.execute("SELECT 1")
check("work1_app connects to work1", True)
try:
    cur.execute("SELECT COUNT(*) FROM northwind.orders")
    check("work1_app CANNOT read northwind", False, "unexpectedly allowed")
except Exception:
    check("work1_app CANNOT read northwind", True)
app.close()

# 2) 只读账号可读 northwind、不可写、不可访 work1
reader = pymysql.connect(
    host="127.0.0.1", port=int(os.getenv("MYSQL_PORT", "3306")),
    user=os.getenv("MYSQL_NORTHWIND_USER"), password=os.getenv("MYSQL_NORTHWIND_PASSWORD"),
    database="northwind",
)
rc = reader.cursor()
rc.execute("SELECT COUNT(*) FROM orders")
check("northwind_reader reads orders", True, f"count={rc.fetchone()[0]}")
try:
    rc.execute("DELETE FROM orders WHERE id = -1")
    reader.commit()
    check("northwind_reader cannot write", False, "delete succeeded")
except Exception:
    check("northwind_reader cannot write", True)
reader.rollback()
try:
    rc.execute("SELECT COUNT(*) FROM work1.runs")
    check("northwind_reader cannot read work1", False, "unexpectedly allowed")
except Exception:
    check("northwind_reader cannot read work1", True)
reader.close()

# 3) 订单 30 验收口径
reader2 = pymysql.connect(
    host="127.0.0.1", port=int(os.getenv("MYSQL_PORT", "3306")),
    user=os.getenv("MYSQL_NORTHWIND_USER"), password=os.getenv("MYSQL_NORTHWIND_PASSWORD"),
    database="northwind",
)
rc2 = reader2.cursor()
rc2.execute(
    "SELECT c.company, p.product_name, od.quantity FROM orders o "
    "JOIN customers c ON c.id = o.customer_id "
    "JOIN order_details od ON od.order_id = o.id "
    "JOIN products p ON p.id = od.product_id WHERE o.id = 30 ORDER BY od.id"
)
rows = rc2.fetchall()
companies = {r[0] for r in rows}
beers = [r for r in rows if r[1].endswith("Beer")]
plums = [r for r in rows if r[1].endswith("Dried Plums")]
check("order 30 customer is Company AA", companies == {"Company AA"}, str(companies))
check(
    "order 30 has Beer x100",
    len(beers) == 1 and int(beers[0][2]) == 100,
    str([(r[1], str(r[2])) for r in beers]),
)
check(
    "order 30 has Dried Plums x30",
    len(plums) == 1 and int(plums[0][2]) == 30,
    str([(r[1], str(r[2])) for r in plums]),
)
reader2.close()

# 4) 客户与订单规模（用户 A/B 授权映射需要）
reader3 = pymysql.connect(
    host="127.0.0.1", port=int(os.getenv("MYSQL_PORT", "3306")),
    user=os.getenv("MYSQL_NORTHWIND_USER"), password=os.getenv("MYSQL_NORTHWIND_PASSWORD"),
    database="northwind",
)
rc3 = reader3.cursor()
rc3.execute("SELECT id, company FROM customers ORDER BY id LIMIT 8")
for cid, company in rc3.fetchall():
    rc3.execute("SELECT COUNT(*) FROM orders WHERE customer_id = %s", (cid,))
    print(f"  customer {cid}: {company} orders={rc3.fetchone()[0]}")
reader3.close()

print("RESULT:", "PASS" if not failures else f"FAIL {failures}")
sys.exit(0 if not failures else 1)
