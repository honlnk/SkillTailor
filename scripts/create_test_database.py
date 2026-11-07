"""创建独立测试库与专用测试账号。

管理员连接只认 TEST_DB_ADMIN_* 环境变量，不读取项目 .env；目标库固定为
skilltailor_test、账号固定为 skilltailor_test，只授予该库权限。已有同名
库时必须显式 --recreate，脚本会先删除独立测试库，绝不触碰应用库。
"""

from __future__ import annotations

import argparse
import os
import sys

import pymysql

TEST_DATABASE = "skilltailor_test"
TEST_USER = "skilltailor_test"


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
    if TEST_DATABASE in ("work1", "northwind") or TEST_USER in ("work1_app", "root"):
        print("测试库名或账号与应用/演示库冲突", file=sys.stderr)
        return 2

    connection = pymysql.connect(host=host, port=port, user=user,
                                 password=password, charset="utf8mb4",
                                 autocommit=True)
    try:
        with connection.cursor() as cursor:
            if args.recreate:
                cursor.execute(f"DROP DATABASE IF EXISTS `{TEST_DATABASE}`")
            cursor.execute(
                f"CREATE DATABASE `{TEST_DATABASE}` "
                "CHARACTER SET utf8mb4 COLLATE utf8mb4_unicode_ci"
            )
            cursor.execute(f"DROP USER IF EXISTS '{TEST_USER}'@'%'")
            cursor.execute(
                f"CREATE USER '{TEST_USER}'@'%' IDENTIFIED BY %s", (test_password,)
            )
            cursor.execute(f"GRANT ALL PRIVILEGES ON `{TEST_DATABASE}`.* TO '{TEST_USER}'@'%'")
            cursor.execute("FLUSH PRIVILEGES")
    finally:
        connection.close()
    print(f"已创建独立测试库 {TEST_DATABASE} 与专用账号 {TEST_USER}（仅该库权限）")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
