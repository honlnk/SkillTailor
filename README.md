# SkillTailor

SkillTailor 是一个 Agent 对话与技能工作流平台。业务人员在同一产品中通过对话完成任务、把处理规则沉淀为可复用技能，并在需要时将技能共享给其他用户安装使用；管理员在独立管理台维护模型配置、用量费用、共享技能版本和用户账号。

平台内置演示业务数据库与只读查询工具，可用于验证真实模型调用、工具执行、流程调度和数据权限链路；真实企业系统的写入与审批对接保留在后续连接器体系中扩展。

## 核心能力

| 能力 | 说明 |
| --- | --- |
| 对话任务执行 | 支持多轮对话、流式回答、参数追问、工具调用、过程展示、任务停止以及刷新后的状态恢复。 |
| 技能制作 | 通过自然语言描述生成技能说明与流程配置，支持校验、试运行、修订保存和版本追溯。 |
| 技能共享 | 用户明确上传技能版本，管理员验证发布；其他用户可搜索、安装、升级并基于副本修改。 |
| 业务数据查询 | 通过结构化只读查询访问演示业务数据，不暴露 SQL，资源和字段范围由服务端约束。 |
| 模型与计费 | 支持配置多个兼容 Provider，保存连接与价格修订，记录 Token 用量并按快照计价。 |
| 管理台 | 提供用户管理、Provider 管理、用量费用、共享技能版本管理和审计记录。 |
| 执行可靠性 | 任务持久化调度，支持检查点恢复、父子任务协同、取消传播和重启后的对账收敛。 |

## 系统架构

```mermaid
flowchart LR
    User["用户端"] --> API["接口服务"]
    Admin["管理台"] --> API

    API --> AppDB[("应用数据库")]
    API --> Queue["持久化任务调度"]
    Queue --> Worker["执行 Worker"]
    Worker --> Agent["对话 Agent"]
    Worker --> Workflow["工作流执行器"]

    Agent --> Model["模型 Provider"]
    Agent --> Gateway["业务数据网关"]
    Workflow --> Gateway
    Gateway --> DemoDB[("演示业务库")]

    Agent --> AppDB
    Workflow --> AppDB
```

接口服务负责身份验证、权限检查、请求处理和事件读取；执行 Worker 负责推进对话任务和工作流运行。对话 Agent 处理模型决策与工具循环，工作流执行器按已保存的技能配置执行固定步骤。应用数据与演示业务数据分离，业务查询经网关以只读账号访问。

## 组件与端口

| 组件 | 默认端口 | 说明 |
| --- | ---: | --- |
| 用户端 | 5173 | 对话、技能制作、我的技能、共享仓库和运行记录 |
| 管理台 | 5174 | Provider、用量费用、共享技能版本、用户与审计管理 |
| API | 8000 | 用户端与管理台统一接口服务 |
| Worker | - | 后台任务执行进程 |
| MySQL | 3306 | 应用数据库与任务调度存储 |
| DB2Rest | 8080 | 演示业务数据只读网关 |

端口和连接参数可通过本地环境配置调整。

## 本地运行

### Docker 一键部署（本地演示）

无需逐进程启动，使用独立部署栈把用户端、管理台、API、Worker、MySQL 与业务数据网关全部容器化：

```bash
cd deploy
./generate-env.sh          # 生成随机秘密（含初始管理员口令，写入 deploy/.env，不回显）
docker compose up -d --build
```

启动完成后：

| 入口 | 地址 |
| --- | --- |
| 用户端 | http://127.0.0.1:8180 |
| 管理台 | http://127.0.0.1:8181 |

管理员账号为 `deploy/.env` 中的 `BOOTSTRAP_ADMIN_USERNAME`（默认 `admin`），初始口令在同一文件的 `BOOTSTRAP_ADMIN_PASSWORD`，建议首次登录后修改。MySQL、业务数据网关与 API 仅在部署网络内部访问，不占用宿主机端口；Northwind 与合成演示数据在首次启动时自动初始化，重复执行不会覆盖既有数据。

普通用户由管理员在管理台「用户管理」创建，创建后需为该用户设置授权范围（可访问的客户编号，演示数据为客户 1–29；演示订单 O1001 对应客户 27）。未设置授权范围的用户在前台发起对话会被服务端拒绝，这是数据权限边界的预期行为，不是故障。

停止与清理：`docker compose down` 保留数据卷；`docker compose down -v` 仅删除本部署栈的数据卷，不影响开发环境数据。

### 环境要求

- Python 3.11 或更高版本
- Node.js 22 或更高版本
- Docker 与 Docker Compose
- MySQL 8.4、DB2Rest 和演示数据由 Compose 配置描述

### 初始化

1. 复制 `.env.example` 为 `.env`，按注释生成应用密码、根密码、会话密钥和模型密钥加密密钥。
2. 启动数据库与业务数据网关：

   ```bash
   docker compose up -d
   ```

3. 安装后端与前端依赖：

   ```bash
   python -m venv backend/.venv
   backend/.venv/bin/pip install -r backend/requirements.txt
   npm install
   ```

4. 执行数据库迁移：

   ```bash
   cd backend
   .venv/bin/alembic upgrade head
   cd ..
   ```

5. 首次导入 Northwind 演示数据与合成演示库时，按 [Northwind 测试数据](./docs/northwind.md) 和 [本地 MySQL 开发环境](./docs/mysql.md) 操作。

### 启动服务

API、Worker 和两个前端分别使用独立进程启动：

```bash
# API，默认 http://127.0.0.1:8000
backend/.venv/bin/python backend/app/api_entry.py

# Worker
backend/.venv/bin/python backend/app/worker_entry.py

# 用户端，默认 http://127.0.0.1:5173
npm run dev:user

# 管理台，默认 http://127.0.0.1:5174
npm run dev:admin
```

健康检查入口为 `GET /api/health/live` 与 `GET /api/health/ready`；前者确认进程存活，后者确认数据库与业务数据网关可用。

### 构建与检查

```bash
# 前端类型检查与生产构建
npm run typecheck
npm run build

# 快速门禁：离线后端测试、前端类型检查与构建
backend/.venv/bin/python scripts/ci.py --quick

# 默认门禁：独立测试库迁移、后端全量测试、前端检查与应用库不变性校验
backend/.venv/bin/python scripts/ci.py
```

默认门禁需要显式配置独立测试库连接，不会把测试写入应用数据库。Windows 环境亦可使用 `scripts/Start-Database.ps1` 与 `scripts/Check-All.ps1`。

## 安全与数据边界

- 真实凭据只保存在本地 `.env` 或服务端加密存储中，不进入版本库、文档、日志或聊天内容。
- 用户端与管理台使用独立会话，接口按用途和角色校验身份。
- 演示业务数据仅开放结构化只读查询，模型和客户端不能提交任意 SQL。
- 技能包只包含受限文本文件，不执行包内代码，不提供任意文件或 Shell 访问。
- 安装共享技能不会扩大用户原有的数据权限；执行与恢复时重新检查账号状态和授权。

## 文档索引

| 文档 | 内容 |
| --- | --- |
| [产品需求](./docs/PRD.md) | 产品定位、用户角色、功能范围与验收基线 |
| [架构设计](./docs/architecture.md) | 组件划分、执行链路、数据模型与技术决策 |
| [界面设计](./docs/ui-design.md) | 用户端与管理台信息结构与界面规范 |
| [工具契约](./docs/contracts/tools.md) | Agent 工具接口与调用约束 |
| [运行契约](./docs/contracts/runtime.md) | 任务、事件、恢复与上限规则 |
| [流程契约](./docs/contracts/workflow.md) | 技能包结构与流程协议 |
| [计费契约](./docs/contracts/usage-billing.md) | Provider、用量归一化与费用计算 |
| [MySQL 环境](./docs/mysql.md) | 数据库启动、连接、账号与数据卷说明 |
| [Northwind 数据](./docs/northwind.md) | 演示业务数据、查询案例与授权边界 |
| [开发计划](./docs/development-plan.md) | 阶段划分、任务口径与验收安排 |
| [开发进度](./docs/development-progress.md) | 阶段完成情况、实测记录与技术决策 |
| [验收报告](./docs/acceptance-report.md) | 首版验收矩阵与证据索引 |
