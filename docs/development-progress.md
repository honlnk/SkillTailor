# 开发进度记录

> 依据 `docs/development-plan.md` 第 7.2 节模板维护。只记录实测通过的内容；检查失败保留具体错误与修复入口。
> 本文件不包含任何密钥、真实凭据或用户业务查询内容。

## 当前阶段和任务

P01 演示数据与 DB2Rest 查询 —— P00 已全部通过并记录如下；即将开始 P01-01（验证 MySQL、Northwind 与只读账号）。

## 已通过阶段

- [x] P00 工程初始化与接口契约（2026-11-01 通过，全部 7 项任务 + 验收清单）

## 本次完成内容

- P00-01 环境核查：Docker 29.9.2（via `docker compose`）、MySQL 8.4.13、Python 3.11.9、本地 Node v22.23.4（`.tools\nodejs`，系统 PATH 无全局 Node）。原有 `.env`、数据库与 Northwind 文件全部保留。
- P00-02/03 后端骨架：FastAPI 应用工厂（`backend/app/main.py`）、API 与 Worker 独立入口（`api_entry.py` / `worker_entry.py`）、配置加载（`infrastructure/config.py`，读取根目录 `.env`）、结构化日志与脱敏（`infrastructure/logging.py`）、统一错误信封（`infrastructure/errors.py`）、存活/就绪健康检查（`api/meta.py`）。前端双应用骨架：`apps/user-web`(5173)、`apps/admin-web`(5174) + 共享包 `packages/api-client`（契约类型与端点封装）、`packages/ui`（基础组件）。依赖锁定：`backend/requirements.txt`（pip，阿里云镜像）与 npm workspaces（npmmirror）。
- P00-04 Alembic 迁移：迁移机制 `backend/migrations/`，首版迁移 `89fbcc2b9866` 在真实应用库 work1 创建 jobs、task_notifications、runs、run_steps、run_events、user_questions 六表；重复执行 `upgrade head` 为幂等空操作。Northwind 库未做任何修改。LangGraph checkpoint 四表由 `saver.setup()` 自建自管，已在 env.py 显式排除，避免迁移误删。
- P00-05 契约草案：`docs/contracts/tools.md`（8 工具输入输出）、`docs/contracts/runtime.md`（六状态机、事件信封、问题响应、幂等键、错误信封）、`docs/contracts/workflow.md`（workflow.json v1.0 草案）。TypeScript 侧对应 `packages/api-client/src/contracts.ts`，前后端共用同一套字段定义。
- P00-06 统一检查入口 `scripts/Check-All.ps1`：后端 pytest、alembic 幂等、前端 typecheck、前端 build 四项。根 README 启动说明。
- P00-07 文档修正：`docs/architecture.md` 需求依据由 "PRD v0.6" 改为 "PRD 1.0"；`docs/northwind.md` 增加"与 PRD 演示场景的差距及 P01 处理方式"表（O1001 映射、库存快照、只读工单、缺货用例四项差距 → 对应 P01-07/08/09 处理）。
- P00 验收实测（2026-11-01）：
  - API 启动 `backend\app\api_entry.py` → `/api/health/live` 200 `{"status":"ok","process":"api"}`；`/api/health/ready` 200，mysql ready=true，db2rest ready=false（P01 前预期）。
  - Worker 启动并优雅退出：`CTRL_BREAK_EVENT`（Windows 停止事件）后 exit_code=0，日志含 `worker_exited_cleanly`（脚本 `.tmp\worker_graceful_check.py`，RESULT: PASS）。
  - user-web 5173 / admin-web 5174：Vite 显式绑定 `127.0.0.1`（原 localhost 仅绑 IPv6 ::1，已修），`curl http://127.0.0.1:5173(5174)/` 均 200；经 Vite 代理访问 `/api/health/live` 200。
- 技术预验证（P00 提前，为 P02 铺路）：MySQL checkpoint 适配器 `langgraph-checkpoint-mysql==3.0.0` 在 MySQL 8.4 下触发排序规则冲突（1267，json_table 产出的 `utf8mb4_0900_ai_ci` 与库默认 `utf8mb4_unicode_ci` 混用），已在 `backend/app/infrastructure/checkpointer.py` 以 `_select_sql` 覆写修复；interrupt/resume 往返测试 `backend/tests/test_checkpointer_roundtrip.py` 在真实 MySQL 通过。测试探测行已清理（thread_id 前缀 `tech-probe%` / `p00-verify%` 计数为 0）。

## 关键文件

- 后端骨架：`backend/app/main.py`、`backend/app/api_entry.py`、`backend/app/worker_entry.py`、`backend/app/infrastructure/{config,logging,db,errors,checkpointer}.py`
- 数据模型与迁移：`backend/app/modules/{jobs_models,runtime_models}.py`、`backend/migrations/versions/89fbcc2b9866_*.py`
- 前端：`apps/user-web/`、`apps/admin-web/`、`packages/api-client/src/{contracts,client,endpoints}.ts`、`packages/ui/src/`
- 契约：`docs/contracts/{tools,runtime,workflow}.md`
- 检查：`scripts/Check-All.ps1`

## 实际执行的检查命令与结果

- `powershell -ExecutionPolicy Bypass -File scripts\Check-All.ps1` → 全部通过：
  - backend pytest：1 passed（checkpoint interrupt/resume 往返，真实 MySQL）
  - backend alembic upgrade head：幂等空操作（INFO 无变更）
  - frontend typecheck：4 个 workspace 全部 0 错误
  - frontend build：user-web 与 admin-web 均产出 dist
- 迁移验证：`SHOW TABLES` 确认 work1 库存在 alembic_version + 6 张应用表 + 4 张 checkpoint 表（InnoDB）；`SELECT version_num FROM alembic_version` = `89fbcc2b9866`。

## 真实模型测试结果

未执行（按计划在 P04 进行；Key 从 zcode Provider 配置读取，不写入任何源码或文档）。

## 故障或恢复验证结果

- MySQL checkpoint 排序规则冲突（1267）：定位为 SELECT_SQL 中 `json_table` channel 列的隐式排序规则与服务端默认不一致；修复为投影显式 `convert(channel using utf8mb4) collate utf8mb4_unicode_ci`。已用"重启后新连接恢复"场景（重新 compile 同一图 + `Command(resume=...)`）验证通过。
- Alembic autogenerate 两次失败及修复：`ModuleNotFoundError: app`（env.py 显式插入 backend 目录到 sys.path）；`Access denied ... using password: NO`（config.py 根目录计算错误 parents[2]→parents[3]）；`versions/` 目录缺失（创建）；`now()` 缺省不被 MySQL 8 接受（改 `CURRENT_TIMESTAMP`）。
- API 首次启动失败两处及修复：入口文件缺 sys.path 引导（补 BACKEND_DIR 插入）；structlog 25.5.0 的 configure 参数名为 `cache_logger_on_first_use`（原文误写 `cache_log_on_first_use`）。
- Worker 首次停止验证未走信号处理器（PowerShell Stop-Process 不产生 Python 信号）：为 worker_entry 增加 Windows SIGBREAK 处理，并以 CREATE_NEW_PROCESS_GROUP + CTRL_BREAK_EVENT 实测优雅退出（exit 0 + 清理日志）。
- Vite 7 默认仅绑定 IPv6 ::1：双域名方案（P11）主机名将解析到 127.0.0.1，两个应用 vite.config 显式 `host: '127.0.0.1'`。

## 尚未通过或被阻塞的验收项

无（P00 全部通过）。db2rest 就绪检查为 false 属预期，P01-02 接入后翻转。

## 下一项任务与执行入口

P01 演示数据与 DB2Rest 查询，按序执行：
1. P01-01 验证 MySQL/Northwind/只读账号（复用 `scripts\Start-Database.ps1`、`Import-Northwind.ps1` 的幂等检查）。
2. P01-02 DB2Rest 加入开发 compose（固定镜像、启用认证、仅内网、SELECT 账号、禁访应用库）。
3. P01-03~06 资源目录、query_database 适配层、A/B 用户授权、订单 30 用例。
4. P01-07~09 合成库存/工单 schema 与 O1001 映射、数据说明。

## 新增或修改的技术决策及原因

- Node 采用本地 `.tools\nodejs`（v22.23.4）而非系统安装：系统 PATH 无 Node，离线环境从 npmmirror 引导，避免污染系统环境；所有脚本优先使用该目录。
- pip 使用阿里云镜像、npm 使用 npmmirror：pypi.org 与 registry.npmjs.org 在当前网络不可达（TLS 拦截）。依赖版本全部锁定到 `backend/requirements.txt`。
- `pytest` 锁定 8.4.1（9.x 与 pytest-asyncio 1.2.0 冲突）；`structlog` 25.5.0（镜像最新）；`langchain` 采用 1.4.7（镜像可用版本）。
- LangGraph checkpoint 表不由 Alembic 管理：适配器 `setup()` 自建且随版本演进，迁移层显式排除（EXCLUDED_TABLES），避免双向管理冲突。
- MySQL checkpoint 排序规则修复放在应用层子类（`FixedCollationPyMySQLSaver`）而不是改数据库排序规则：后者需重建库并违反"保留现有数据"约束。
- API 路由前缀：用户端 `/api/user`，管理台 `/api/admin`，健康检查 `/api/health/*`，OpenAPI `/api/docs`。
- 前端 dev server 显式绑定 `127.0.0.1`：Vite 7 默认 localhost 仅绑 IPv6 回环，双域名模板（P11）主机名解析到 IPv4。
