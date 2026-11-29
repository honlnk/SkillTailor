#!/usr/bin/env bash
# 生成 deploy/.env：随机秘密只写入文件，不回显到终端或日志。
set -euo pipefail
cd "$(dirname "$0")"

if [ -f .env ]; then
  read -r -p "deploy/.env 已存在。覆盖会生成全新秘密（既有数据卷不变，但旧口令配置将备份）；继续? [y/N] " ans
  case "$ans" in
    y|Y) cp .env ".env.bak.$(date +%Y%m%d%H%M%S)" ;;
    *) echo "已取消，保留现有 .env"; exit 0 ;;
  esac
fi

umask 177
{
  echo "# 由 generate-env.sh 生成于 $(date +%Y-%m-%dT%H:%M:%S)；请勿提交或回显"
  echo "USER_WEB_PORT=8180"
  echo "ADMIN_WEB_PORT=8181"
  echo "MYSQL_PASSWORD=$(openssl rand -hex 24)"
  echo "MYSQL_ROOT_PASSWORD=$(openssl rand -hex 24)"
  echo "MYSQL_NORTHWIND_PASSWORD=$(openssl rand -hex 24)"
  echo "DB2REST_API_KEY=$(openssl rand -hex 24)"
  echo "SESSION_SECRET=$(openssl rand -hex 32)"
  # 32 字节主密钥，urlsafe base64 去填充（应用侧按可省略填充解析）
  echo "MASTER_KEY=$(openssl rand -base64 32 | tr -d '\n' | tr '+/' '-_' | tr -d '=')"
  echo "BOOTSTRAP_ADMIN_USERNAME=admin"
  echo "BOOTSTRAP_ADMIN_PASSWORD=$(openssl rand -base64 18 | tr -d '\n' | tr '+/' '-_' | tr -d '=')"
} > .env

echo "已生成 deploy/.env（随机秘密不回显）。入口：用户端 127.0.0.1:8180，管理台 127.0.0.1:8181。"
