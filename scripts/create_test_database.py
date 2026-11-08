"""创建独立测试库与专用测试账号。

管理员连接只认 TEST_DB_ADMIN_* 环境变量，不读取项目 .env；目标库固定为
skilltailor_test、账号固定为 skilltailor_test，只授予该库权限。已有同名
库时必须显式 --recreate，脚本会先删除独立测试库，绝不触碰应用库。

R3.4：pymysql 只对「带非空参数」的语句做 % 格式化——CREATE USER 带口令
参数执行，主机通配符必须写成 %%（服务器端收到 '%'）；其余语句不带参数，
字面量 '%' 原样执行。口令一律走 %s 参数由驱动转义，不进 SQL 模板。
"""

from __future__ import annotations

import argparse
import os
import sys

import pymysql

TEST_DATABASE = "skilltailor_test"
TEST_USER = "skilltailor_test"


def build_statements(*, test_password: str, recreate: bool = False) -> list[tuple[str, tuple | None]]:
    """按执行顺序构造 SQL 语句与参数（(语句, 参数或 None)）。

    带非空参数的语句里的字面量 % 必须写成 %%（pymysql 插值语义）；
    无参数语句不做插值，'%' 原样到达服务器。库/账号是固定常量，
    口令是唯一外部输入且只经参数传递。
    """
    statements: list[tuple[str, tuple | None]] = []
    if recreate:
        statements.append((f"DROP DATABASE IF EXISTS `{TEST_DATABASE}`", None))
    statements.append((
        f"CREATE DATABASE `{TEST_DATABASE}` "
        "CHARACTER SET utf8mb4 COLLATE utf8mb4_unicode_ci", None))
    statements.append((f"DROP USER IF EXISTS '{TEST_USER}'@'%'", None))
    statements.append((
        f"CREATE USER '{TEST_USER}'@'%%' IDENTIFIED BY %s", (test_password,)))
    statements.append((
        f"GRANT ALL PRIVILEGES ON `{TEST_DATABASE}`.* TO '{TEST_USER}'@'%'", None))
    statements.append(("FLUSH PRIVILEGES", None))
    return statements


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--recreate", action="store_true",
                        help="删除并重建独立测试库（仅 skilltailor_test）")
    args = parser.parse_args()
    host = os.getenv("TEST_DB_ADMIN_HOST", "127.0.0.1")
    port = int(os.getenv("TEST_DB_ADMIN_PORT", "3306"))
    user = os.getenv("TEST_DB_ADMIN_USER", "")
    password = os.getenv("TEST_DB_ADMIN_PASSWORD", "")
    test_password = os.getenv("TEST_DB_PASSWORD", "")
    if not user or not password or not test_password:
        print("必须显式提供 TEST_DB_ADMIN_USER / TEST_DB_ADMIN_PASSWORD / TEST_DB_PASSWORD",
              file=sys.stderr)
        return 2
    if TEST_DATABASE in ("skilltailor", "northwind") or TEST_USER in ("skilltailor_app", "root"):
        print("测试库名或账号与应用/演示库冲突", file=sys.stderr)
        return 2

    connection = pymysql.connect(host=host, port=port, user=user,
                                 password=password, charset="utf8mb4",
                                 autocommit=True)
    try:
        with connection.cursor() as cursor:
            for sql, params in build_statements(
                    test_password=test_password, recreate=args.recreate):
                cursor.execute(sql, params)
    finally:
        connection.close()
    print(f"已创建独立测试库 {TEST_DATABASE} 与专用账号 {TEST_USER}（仅该库权限）")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
