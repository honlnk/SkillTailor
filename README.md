# Agent 聊天与技能工作流平台（Work1）

首版开发中。需求见 `docs/PRD.md`，架构见 `docs/architecture.md`，UI 见 `docs/ui-design.md`，
执行计划见 `docs/development-plan.md`，进度见 `docs/development-progress.md`。

## 组件一览

| 组件 | 端口 | 说明 |
| --- | --- | --- |
| user-web | 5173 | 用户端 Vue 3 应用 |
| admin-web | 5174 | 管理台（独立应用，非用户端 /admin 路由） |
| API | 8000 | FastAPI（`/api/user`、`/api/admin`、`/api/health/*`） |
| Worker | - | 独立进程，消费 MySQL 任务表 |
| MySQL | 3306 | 应用库 work1 + 演示库 northwind（容器） |

## 启动

前置：`backend\.venv` 已创建并安装 `backend\requirements.txt`；Node 使用仓库内 `.tools\nodejs`（v22.23.4）。

```powershell
# 1) 数据库（保留现有数据，幂等）
powershell -ExecutionPolicy Bypass -File scripts\Start-Database.ps1

# 2) 迁移（幂等，可重复执行）
cd backend; .venv\Scripts\alembic.exe upgrade head; cd ..

# 3) API（127.0.0.1:8000）
backend\.venv\Scripts\python.exe backend\app\api_entry.py

# 4) Worker（独立进程，Ctrl+C 正常退出）
backend\.venv\Scripts\python.exe backend\app\worker_entry.py

# 5) 前端（新终端；脚本会自动使用 .tools\nodejs）
$env:PATH = "$PWD\.tools\nodejs;$env:PATH"
npm run dev:user    # http://127.0.0.1:5173
npm run dev:admin   # http://127.0.0.1:5174
```

健康检查：`GET /api/health/live`（存活）与 `GET /api/health/ready`（依赖就绪）。

## 统一检查

```powershell
powershell -ExecutionPolicy Bypass -File scripts\Check-All.ps1
```

包含：后端 pytest、Alembic 幂等迁移、前端全 workspace 类型检查、双应用构建。

## 依赖安装（离线/镜像环境）

- Python：`pip install -r backend\requirements.txt --index-url https://mirrors.aliyun.com/pypi/simple/`
- npm：`npm install --registry=https://registry.npmmirror.com`

## 注意

- `.env` 含真实凭据，不提交版本库、不写入文档；密钥永不回显。
- Northwind 演示数据与 `database\northwind\` 上游文件保持原样；补充样例走独立脚本与 schema。
