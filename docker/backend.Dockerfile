# SkillTailor 后端镜像：API 与 Worker 共用（同一代码，不同启动命令）
FROM python:3.11-slim

ENV PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1

WORKDIR /app/backend

# 先装依赖以利用层缓存
COPY backend/requirements.txt ./requirements.txt
RUN pip install --no-cache-dir -r requirements.txt

# 应用代码、迁移与容器内初始化用的演示脚本
COPY backend/app ./app
COPY backend/migrations ./migrations
COPY backend/alembic.ini ./alembic.ini
COPY scripts/demo /app/scripts/demo

# 运行配置全部来自环境变量（deploy/compose.yaml 注入），不打包任何 .env
EXPOSE 8000

CMD ["python", "app/api_entry.py"]
