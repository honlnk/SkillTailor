"""P01-01 在线数据库账号边界复核。

连接参数只来自 ONLINE_* 环境变量：导入本模块不读取项目 .env、不建连接。
只读账号会尝试一条命中空集的 DELETE 来证明无写权限；这属于显式在线验收
允许的破坏性探针，禁止进入默认或快速门禁。
"""

from __future__ import annotations

import os

import pymysql
import pytest

pytestmark = pytest.mark.online

_REQUIRED = ("ONLINE_APP_MYSQL_USER", "ONLINE_APP_MYSQL_PASSWORD",
             "ONLINE_NORTHWIND_USER", "ONLINE_NORTHWIND_PASSWORD")


def _missing() -> list[str]:
    return [name for name in _REQUIRED if not os.getenv(name, "").strip()]


def _connect(user: str, password: str, database: str):
    return pymysql.connect(
        host=os.getenv("ONLINE_MYSQL_HOST", "127.0.0.1"),
        port=int(os.getenv("ONLINE_MYSQL_PORT", "3306")),
        user=user, password=password, database=database, charset="utf8mb4",
    )


def test_app_account_cannot_read_business_database():
    missing = _missing()
    if missing:
        pytest.skip("缺少在线数据库凭据：" + "、".join(missing))
    connection = _connect(os.environ["ONLINE_APP_MYSQL_USER"],
                          os.environ["ONLINE_APP_MYSQL_PASSWORD"], "skilltailor")
    try:
        with connection.cursor() as cursor:
            cursor.execute("SELECT 1")
            with pytest.raises(Exception):
                cursor.execute("SELECT COUNT(*) FROM northwind.orders")
    finally:
        connection.close()


def test_readonly_account_boundary_and_order_anchor():
    missing = _missing()
    if missing:
        pytest.skip("缺少在线数据库凭据：" + "、".join(missing))
    reader = _connect(os.environ["ONLINE_NORTHWIND_USER"],
                      os.environ["ONLINE_NORTHWIND_PASSWORD"], "northwind")
    try:
        with reader.cursor() as cursor:
            cursor.execute("SELECT COUNT(*) FROM orders")
            cursor.fetchone()
            with pytest.raises(Exception):
                cursor.execute("DELETE FROM orders WHERE id = -1")
                reader.commit()
            reader.rollback()
            with pytest.raises(Exception):
                cursor.execute("SELECT COUNT(*) FROM skilltailor.runs")

            cursor.execute(
                "SELECT c.company, p.product_name, od.quantity FROM orders o "
                "JOIN customers c ON c.id = o.customer_id "
                "JOIN order_details od ON od.order_id = o.id "
                "JOIN products p ON p.id = od.product_id "
                "WHERE o.id = 30 ORDER BY od.id"
            )
            rows = cursor.fetchall()
            assert {row[0] for row in rows} == {"Company AA"}
            assert [int(row[2]) for row in rows if row[1].endswith("Beer")] == [100]
            assert [int(row[2]) for row in rows if row[1].endswith("Dried Plums")] == [30]
    finally:
        reader.close()
