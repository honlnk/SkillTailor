#!/bin/sh
# Northwind 演示库导入（一次性服务 db-init 内运行；幂等：已存在即跳过）。
# 逻辑与 scripts/Import-Northwind.ps1 对齐：只在新库时导入，绝不变更既有数据。
set -eu

export MYSQL_PWD="$MYSQL_ROOT_PASSWORD"
MYSQL_CMD="mysql --protocol=TCP --host=mysql --port=3306 --user=root --default-character-set=utf8mb4"

exists=$($MYSQL_CMD --batch --skip-column-names \
  -e "SELECT COUNT(*) FROM information_schema.SCHEMATA WHERE SCHEMA_NAME='northwind';")
if [ "$exists" != "0" ]; then
  echo "[northwind-init] northwind 已存在，跳过导入（不修改既有数据）"
else
  echo "[northwind-init] 导入 schema 与数据"
  $MYSQL_CMD < /sql/schema.mysql8.sql
  $MYSQL_CMD < /sql/northwind-data.sql
  echo "[northwind-init] 创建只读账号（仅 northwind SELECT；skilltailor_demo 授权由演示初始化脚本追加）"
  $MYSQL_CMD -e "CREATE USER '${MYSQL_NORTHWIND_USER}'@'%' IDENTIFIED BY '${MYSQL_NORTHWIND_PASSWORD}';
GRANT SELECT ON northwind.* TO '${MYSQL_NORTHWIND_USER}'@'%';"
fi

echo "[northwind-init] 校验"
$MYSQL_CMD --batch < /sql/verify.sql
echo "[northwind-init] 完成"
