"""P01-07/P01-09 初始化合成演示 schema skilltailor_demo（独立于 northwind，可重复执行=回到固定种子）。

- inventory_snapshot：库存快照（product_id 关联 northwind.products；单位、可用量、快照时间
  显式存储，不从 inventory_transactions 推断；含充足/偏低/缺货用例）。
- tickets：只读工单样例（关联客户/订单，开放与已关闭各例；工具面仅查询，写入被网关拒绝）。
- 种子使用固定主键与固定时间戳，重复执行以 ON DUPLICATE KEY UPDATE 收敛到同一状态。
- `--reset`：先清空 skilltailor_demo 两表演示行再重建固定种子（仅自建样例，不触碰 northwind 与应用库）。
- 只新增授权：northwind_reader 增加 skilltailor_demo 的 SELECT（可独立回收）；不改 northwind。

凭据优先取进程环境变量，其次根目录 .env（容器内初始化用服务名地址与显式
环境，不依赖也不挂载任何本地 .env）；root 仅用于建库建表；不回显任何密钥。
"""

import os
import pathlib
import sys

import pymysql

ROOT = pathlib.Path(__file__).resolve().parents[2]

env = {}
env_file = ROOT / ".env"
if env_file.exists():
    for line in env_file.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if line and not line.startswith("#") and "=" in line:
            k, v = line.split("=", 1)
            env[k.strip()] = v.strip()
# 进程环境覆盖 .env：容器化初始化（deploy/app-init）通过 APP_MYSQL_HOST 指向服务名
env.update(os.environ)

SNAPSHOT_TIME = "2026-11-01 00:00:00"

DDL = [
    "CREATE DATABASE IF NOT EXISTS skilltailor_demo CHARACTER SET utf8mb4 COLLATE utf8mb4_unicode_ci",
    """
    CREATE TABLE IF NOT EXISTS skilltailor_demo.inventory_snapshot (
      id INT NOT NULL PRIMARY KEY,
      product_id INT NOT NULL,
      unit VARCHAR(32) NOT NULL,
      available_quantity DECIMAL(12,3) NOT NULL,
      snapshot_time DATETIME NOT NULL,
      note VARCHAR(255) NULL,
      UNIQUE KEY uq_product_snapshot (product_id, snapshot_time)
    ) ENGINE=InnoDB
    """,
    """
    CREATE TABLE IF NOT EXISTS skilltailor_demo.tickets (
      id INT NOT NULL PRIMARY KEY,
      code VARCHAR(32) NOT NULL UNIQUE,
      customer_id INT NOT NULL,
      order_id INT NULL,
      subject VARCHAR(255) NOT NULL,
      status VARCHAR(16) NOT NULL,
      created_at DATETIME NOT NULL,
      resolved_at DATETIME NULL
    ) ENGINE=InnoDB
    """,
]


def product_id(conn: pymysql.connections.Connection, name: str) -> int:
    with conn.cursor() as cur:
        cur.execute("SELECT id FROM northwind.products WHERE product_name = %s", (name,))
        row = cur.fetchone()
        if not row:
            raise SystemExit(f"northwind 缺少商品 {name!r}，中止初始化")
        return int(row[0])


def main() -> int:
    args = sys.argv[1:]
    if args not in ([], ["--reset"]):
        raise SystemExit(f"未知参数 {args}：仅支持可选的 --reset")
    reset = "--reset" in args

    conn = pymysql.connect(
        host=env.get("APP_MYSQL_HOST", "127.0.0.1"),
        port=int(env.get("MYSQL_PORT", "3306")),
        user="root",
        password=env["MYSQL_ROOT_PASSWORD"],
        charset="utf8mb4",
        autocommit=True,
    )
    try:
        beer = product_id(conn, "Northwind Traders Beer")
        plums = product_id(conn, "Northwind Traders Dried Plums")
        with conn.cursor() as cur:
            for stmt in DDL:
                cur.execute(stmt)
            # 网关只读账号的独立受限读授权（可单独 REVOKE，不影响 northwind 授权）
            cur.execute(
                f"GRANT SELECT ON skilltailor_demo.* TO %s@'%%'",
                (env["MYSQL_NORTHWIND_USER"],),
            )
            if reset:
                # 仅清空自建演示表（固定种子会立即重建）；northwind 与应用库不在语句范围内
                cur.execute("DELETE FROM skilltailor_demo.inventory_snapshot")
                removed_inv = cur.rowcount
                cur.execute("DELETE FROM skilltailor_demo.tickets")
                removed_tik = cur.rowcount
                print(f"RESET removed inventory_snapshot={removed_inv}, tickets={removed_tik}")
            # 固定种子：充足 / 缺货 / 偏低 三种库存用例（快照口径，非流水推断）
            cur.execute(
                """
                INSERT INTO skilltailor_demo.inventory_snapshot
                  (id, product_id, unit, available_quantity, snapshot_time, note)
                VALUES
                  (1, %s, '箱（24 瓶）', 240.000, %s, '充足用例：30 号订单商品'),
                  (2, %s, '袋（500g）',   0.000, %s, '缺货用例：30 号订单商品'),
                  (3, 1,        '盒',           5.000, %s, '偏低用例')
                ON DUPLICATE KEY UPDATE
                  product_id = VALUES(product_id), unit = VALUES(unit),
                  available_quantity = VALUES(available_quantity),
                  snapshot_time = VALUES(snapshot_time), note = VALUES(note)
                """,
                (beer, SNAPSHOT_TIME, plums, SNAPSHOT_TIME, SNAPSHOT_TIME),
            )
            # 工单：A 范围两条（开放/含订单关联），B 范围一条（已关闭）
            cur.execute(
                """
                INSERT INTO skilltailor_demo.tickets
                  (id, code, customer_id, order_id, subject, status, created_at, resolved_at)
                VALUES
                  (1, 'T-1001', 27, 30, '30 号订单 Dried Plums 缺货咨询', 'open',   '2026-11-01 08:00:00', NULL),
                  (2, 'T-1002',  6, NULL, '运费对账疑问',                   'closed', '2026-10-28 09:30:00', '2026-10-29 16:00:00'),
                  (3, 'T-1003',  1, NULL, '收货地址变更',                   'open',   '2026-10-30 11:00:00', NULL)
                ON DUPLICATE KEY UPDATE
                  code = VALUES(code), customer_id = VALUES(customer_id),
                  order_id = VALUES(order_id), subject = VALUES(subject),
                  status = VALUES(status), created_at = VALUES(created_at),
                  resolved_at = VALUES(resolved_at)
                """
            )
            cur.execute("SELECT COUNT(*) FROM skilltailor_demo.inventory_snapshot")
            inv = cur.fetchone()[0]
            cur.execute("SELECT COUNT(*) FROM skilltailor_demo.tickets")
            tik = cur.fetchone()[0]
        mode = "reset" if reset else "idempotent"
        print(f"OK ({mode}) inventory_snapshot={inv} rows, tickets={tik} rows")
        return 0
    finally:
        conn.close()


if __name__ == "__main__":
    sys.exit(main())
