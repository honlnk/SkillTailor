# 开发进度记录

> 依据 `docs/development-plan.md` 第 7.2 节模板维护。只记录实测通过的内容；检查失败保留具体错误与修复入口。
> 本文件不包含任何密钥、真实凭据或用户业务查询内容。

## 当前阶段和任务

P01 演示数据与 DB2Rest 查询 —— 已全部通过（2026-11-01）。下一阶段 P02 Worker 与中断恢复技术验证未开始。

## 已通过阶段

- [x] P00 工程初始化与接口契约（2026-11-01 通过，全部 7 项任务 + 验收清单）
- [x] P01 演示数据与 DB2Rest 查询（2026-11-01 通过，P01-01 ~ P01-09 全部任务 + 阶段验收）

## 本次完成内容

### P01 阶段验收（2026-11-01 通过）

- 一次性复跑全部在线验收与单元测试，结果：p01_verify_baseline PASS、p01_02_verify_gateway PASS、p01_03_verify_catalog PASS（27/27）、p01_04_verify_query_tool PASS（14/14）、p01_05_verify_scopes PASS（15/15）、p01_06_verify_cases PASS（9/9）、p01_07_verify_demo_data PASS（12/12）、p01_08_verify_mapping PASS（13/13）、p01_09_verify_grants_reset PASS（9/9）、后端 pytest 32 passed。
- 阶段验收条款逐条对应（均为真实 HTTP 经 FastAPI 适配层 → DB2Rest → MySQL）：
  - 正常：30 号订单链路客户 Company AA、Beer×100、Dried Plums×30（p01_06/p01_08）。
  - 空结果与失败可区分：不存在订单 → 200 `status=empty`（p01_06）；查询超时 → 504 `query_timeout`（真实 socket 慢上游 5.2s 触发）；网关不可用 → 503 `query_gateway_unavailable`（无监听端口；另有 docker stop 演练）。
  - 越权：A/B 互不可见受限客户数据（p01_05 15 项 A/B 对照）；未登记身份 403 fail-closed；order_details 经 order_id 白名单同受范围约束。
  - 超限：limit 超上限裁剪 + limit+1 探测行精确 `truncated=true` 并经 /count 补 `total_available=58`（p01_04）。
  - 库存有货/缺货可复现：Beer 240 箱 / Dried Plums 0 袋 / 偏低 5 盒，固定种子 + 幂等初始化 + `--reset` 可恢复（p01_07/p01_09/p01_08）。
  - 只读工单可查询不可创建：tickets 资源三条样例可按范围查询；直达网关 POST 401（写方法绑定无人持有角色）+ 只读账号 4/4 写语句被拒（p01_07/p01_09）。
- 数据写入仅由开发部署初始化完成（`scripts/demo/init_work1_demo.py`），用户业务工具保持只读；O1001 映射见 `docs/northwind.md`。

### P01-09（2026-11-01 通过）

- 受限读权限正式核验（`backend/tests/p01_09_verify_grants_reset.py` RESULT: PASS 9/9）：
  - `SHOW GRANTS FOR northwind_reader` 恰好三条：USAGE on *.* + SELECT on northwind.* + SELECT on work1_demo.*，无任何写权限；实测 INSERT/UPDATE/DELETE 对 work1_demo 与 northwind 四条语句全部被拒（4/4 denied）。
  - 独立可回收实测：REVOKE work1_demo SELECT → 只读账号即失去 work1_demo 访问而 northwind 读取不受影响；GRANT 恢复后可读（初始化脚本的 GRANT 语句即恢复入口）。
- 重置方式落地：`scripts/demo/init_work1_demo.py` 新增 `--reset`（仅 `DELETE FROM work1_demo.inventory_snapshot/tickets` 两语句后立即重建固定种子；northwind 与应用库不在语句范围）。
  - 污染→重置实测：改值（available_quantity=999、status=corrupted）+ 加行（id=99 两行）后执行 `--reset` → 精确恢复 3+3 固定种子（240/0/5、T-1001 open/T-1002 closed/T-1003 open、快照时间统一）；连续两次 `--reset` 状态一致；无参数幂等模式不受影响。
  - 隔离实测：重置前后 northwind 7 表与 work1 应用库 6 表的 (COUNT, SUM(id)) 指纹完全不变。
- 回归：P01-07 在线验收 12/12 仍 PASS；后端全套 pytest 32 passed。

### P01-08（2026-11-01 通过）

- `docs/northwind.md` 新增《O1001 演示映射与测试身份（P01-08）》章节：
  - O1001 = 合成订单业务编号，固定映射到数字订单 `orders.id=30`；查询路径写明为 `query_database` 依次查 orders（id eq 30）→ customers（id eq customer_id）→ order_details（order_id eq 30）→ products（id in 明细 product_id），v1 无跨表 join、不暴露 SQL，编号→订单换算由服务端/Agent 完成。
  - 预期结果：客户 Company AA（customers.id=27）；明细恰两行 Northwind Traders Beer×100、Northwind Traders Dried Plums×30。
  - 与数字订单 30 的区别：30 是真实主键可直接筛选；O1001 仅是展示编号，数据层无 O 前缀列，把它当作 orders.id 筛选值会被类型校验拒绝（422 query_validation_failed，任何大小写写法）。
  - 授权对照：订单 30 属客户 27 归测试用户 A（订单 30、57 均可见）；B 两条路径均空。含测试身份对照表（A：客户 1/3/4/27，工单 T-1001/T-1003；B：客户 6/7/8，工单 T-1002）与库存演示交叉引用（Beer 240 箱、Dried Plums 0 袋即 O1001 缺货用例、偏低 5 盒，快照 2026-11-01T00:00:00）。
  - 同步修正「连接」表权限行：northwind_reader = northwind.* 与 work1_demo.* 的 SELECT，无任何写权限（与实测 SHOW GRANTS 一致）。
- 在线验收 `backend/tests/p01_08_verify_mapping.py` RESULT: PASS（13/13，TestClient 走真实 HTTP → 网关 → MySQL）：O1001/o1001 两种写法作 orders.id 值均 422 query_validation_failed；文档查询路径逐步可执行（orders30→customer_id 27→Company AA→明细恰 Beer×100/Plums×30）；A 可见订单 57（customer_id=27）；B 查 30 在 orders/order_details 均空；库存 Beer 240/Plums 0；available_quantity≤10 集合恰为 {0,5}（缺货+偏低两用例）；工单 T-1001（27/30/open）与 T-1003（1/open）归 A、T-1002（6/closed）归 B。

### P01-07（2026-11-01 通过）

- 独立演示 schema `work1_demo`（不触碰 northwind 与应用库）：初始化脚本 `scripts/demo/init_work1_demo.py`（root 仅建库建表；固定主键/固定时间戳种子；重复执行 ON DUPLICATE KEY UPDATE 收敛到同一状态，实测两连跑 3+3 行不变）。
  - `inventory_snapshot`（6 字段）：product_id 关联 products、unit（箱/袋/盒）、available_quantity（可用量口径，快照时点值，不从 inventory_transactions 推断）、snapshot_time、note。种子三例：Beer 充足 240、Dried Plums 缺货 0（30 号订单商品）、偏低 5；快照时间统一 2026-11-01T00:00:00。
  - `tickets`（8 字段）：code/customer_id/order_id/subject/status/created_at/resolved_at。种子：T-1001（客户 27/订单 30，open）、T-1002（客户 6，closed）、T-1003（客户 1，open）。
  - 授权新增仅一条：`GRANT SELECT ON work1_demo.* TO northwind_reader`（独立可回收，不动 northwind 授权）。
- compose：`INCLUDED_SCHEMAS=northwind,work1_demo`（db2rest 重建后 healthy）；实测跨 schema 未限定表名解析正常（两表名在 northwind 不存在，无歧义），`work1_demo.tickets` 限定名 400（不是目录资源）。
- 资源目录翻转：inventory_snapshot/tickets 占位 → 可用（字段、运算符、默认排序齐全）；授权层 tickets 按 `customer_id in 范围` 限定（与 orders/customers 同规则），inventory_snapshot 全局只读（非客户维度）。
- 在线验收 `backend/tests/p01_07_verify_demo_data.py` RESULT: PASS（12/12）：三库存用例数值可复现（240/0/5）；快照 product_id 经 products 关联恰为 Beer/Dried Plums；快照时间同批、单位非空；缺货筛选 available_quantity==0 恰一行；工单 3 行状态正确；A 见 T-1001/1003、B 见 T-1002、A 越权查 T-1002 空；scoped 用户查库存全局可见；直达网关 POST tickets 401（只读）；HTTP 层 B 工单范围正确；重初始化后结果与初始化前一致。
- 回归：P01-03 目录验收 27/27（新增两表 14 字段全部可选取/可排序）、P01-05 授权验收 15/15、pytest 32 passed。

### P01-06（2026-11-01 通过）

- 在线验收 `backend/tests/p01_06_verify_cases.py` RESULT: PASS（9/9）：
  - 30 号订单完整链路（A 身份经 HTTP 端点）：orders id=30 → customer_id=27；customers id=27 → Company AA；order_details order_id=30 + products in 关联 → 恰两行 `Northwind Traders Beer×100`、`Northwind Traders Dried Plums×30`（quantity 为 DECIMAL，断言 int 归一）。
  - 四类异常案例全部可区分：不存在订单（id=99999 → 200 empty，与失败严格区分）；未授权订单（B 经 orders 与 order_details 两路径查 30 均 200 empty，不泄露存在性）；查询超时（受控慢上游：真实 socket 接受连接后挂起 10s，5.2s 触发 504 query_timeout）；网关不可用（无监听端口 → 503 query_gateway_unavailable）；对照真实网关正常返回。
  - 超时/不可用案例的服务端判定均在 `run_query_database` 出口统一分类（QueryTimeoutError/QueryGatewayUnavailable → 错误信封码），案例即契约错误码的可执行定义。

### P01-05（2026-11-01 通过）

- 显式授权映射 `backend/app/modules/tools/authorization.py`：user-a → 客户 {1,3,4,27}（Company A/C/D + Company AA，含订单 30、57，即 O1001 锚点），user-b → 客户 {6,7,8}（Company F/G/H），集合互不相交（客户 1–8 订单分布实测：2/0/3/5/0/6/2/6 单，27 号客户 2 单）。
- 范围编译收敛在 query_database 唯一入口（`run_query_database`）：登记身份的条件在翻译前由 `actor_conditions` 编译并与用户 filters AND 合并——orders 按 `customer_id in 范围`；order_details 无客户列，按经 scoped orders 推导的 `order_id in 白名单`（进程内缓存，northwind 静态）；customers 按 `id in 范围`；products 为全局只读目录数据。actor 必传且必须登记（registered 标志），范围超 in 上限/为空一律 403 fail-closed，绝不静截断白名单。
- 管理端调试入口支持开发环境 `X-Debug-User` 模拟 A/B（仅 APP_ENV=development 且用户已登记；缺省无头=管理台不受限路径；P03 换会话身份）。
- 单元测试 `backend/tests/test_authorization.py` 7 passed（映射不相交/按资源条件/白名单注入推导/fail-closed/用户筛选与授权 AND/缺 actor 拒绝/调试头解析）。
- 在线验收 `backend/tests/p01_05_verify_scopes.py` RESULT: PASS（15/15，服务层+HTTP 层）：A 12 单全在范围且含 30、B 14 单不含 30；A 筛 B 客户→空、B 查 30→空；A 查 30 明细 2 行、B 同查→空、A 查 B 订单(33)明细→空；A 客户可见集恰为 {1,3,4,27}、跨范围 in(6,27) 仅返回 27；products 全局可读；未登记身份 403；HTTP 层 X-Debug-User user-a 12 行受范围约束、user-b 查 30 空、未知头 403 信封。
- 回归：P01-04 在线验收 14/14 仍 PASS；后端全套 pytest 31 passed。

### P01-04（2026-11-01 通过）

- query_database 适配器 `backend/app/modules/tools/query_database.py`：
  - 结构化输入模型（datasource/resource/filters{field,op,value}/fields/order_by/order_dir/limit/offset，extra=forbid）——不存在承载原始 SQL、原始过滤串、表名或地址的字段；多余键在反序列化即 422。
  - 校验全部对资源目录：目录外名字、运算符不允许（按类型+可空性）、TEXT 字段筛选/排序、in 列表 1–50、Strict 类型（bool/数字串不强转）、datetime 归一化（仅日期补 T00:00:00、拒绝时区）。
  - 翻译：值统一 RSQL 引号+转义（实测含空格裸值被网关 400，引号形式全 200；like 先 SQL 转义 %/_/\ 再 RSQL 层翻倍）；null 算子显式 `=isnull=true`；服务端授权条件 extra_conditions 与用户 filters 在片段层 AND（`;`）拼接，不做用户文本拼接。
  - 分页：limit 裁剪到目录上限（探测行=生效 limit+1 精确判定 truncated；截断时经网关 `/count` 端点补 total_available，实测 count 支持 filter）；offset 裁剪到 10000。
  - 错误分类（统一信封）：query_validation_failed 422 / query_permission_denied 403（P01-05 用）/ query_gateway_unavailable 503 / query_timeout 504 / query_gateway_error 502；网关响应体不透传；日志只记资源名与行数等形状，不含过滤值与密钥。
  - Settings 对齐：`db2rest_api_key` 读 `DB2REST_API_KEY`（DB2REST_TOKEN 旧名兼容）。
- 调试/验收入口 `backend/app/api/admin/tools.py`：`POST /api/admin/tools/query-database`，与 P05 Agent 工具同一服务层（P03 起挂管理台鉴权）。
- 单元测试 `backend/tests/test_query_database.py` 14 passed（校验/翻译/注入面/截断数学，不触网）；后端全套 pytest 24 passed。
- 在线验收 `backend/tests/p01_04_verify_query_tool.py` RESULT: PASS（14/14，TestClient 驱动完整 FastAPI 应用 → 适配器 → 真实 HTTP → 网关 → MySQL）：订单 30 单行+fields 生效、空结果 200 empty、like 含空格公司名、in 双值、sort desc 真实降序、date-only datetime 归一化、limit 5000→200、order_details limit 10 → truncated=true+total_available=58、is_null 端到端、HTTP 层 422 信封（未知表 query_validation_failed、注入串 422、原始 SQL 键 validation_failed）。
- 负向演练（.tmp\p0104_down_drill.py，RESULT: PASS）：`docker compose stop db2rest` → 端点返回 503 query_gateway_unavailable；`start` 后自动恢复 200。

### P01-03（2026-11-01 通过）

- 服务端资源目录 `backend/app/modules/tools/data_catalog.py`：数据源别名 `demo-business`（engine=db2rest，db_id=db），资源 orders（20 字段）/order_details（10）/customers（17）/products（13），字段清单取自 information_schema 实测列结构（名称、类型、可空性），每个字段带中文标题与说明。
  - 字段类型 → 运算符集合：integer/number → eq,ne,gt,gte,lt,lte,in；datetime → eq,ne,gt,gte,lt,lte；string → eq,ne,in,like；可空字段附加 is_null/is_not_null；TEXT 长文本仅可选取不可筛选/排序。
  - 二进制列 attachments 全部排除在目录外；products.supplier_ids 按长文本处理（仅选取）。
  - 分页与超时：每资源 default_limit=20、max_limit=200（=网关 DEFAULT_FETCH_LIMIT）、max_offset=10000、timeout_ms=5000；数据源硬上限 request_timeout_cap_ms=8000。
  - 默认排序主键升序；inventory_snapshot / tickets 作为 P01-07 占位（available=False + 原因），P01-07 初始化后置可用。
  - 导入时完整性校验 `_validate_catalog()`：标识符白名单正则（表/字段 `[a-z][a-z0-9_]*`，别名允许连字符）、字段唯一、主键存在、上限关系、默认排序可排序。
- 单元测试 `backend/tests/test_data_catalog.py` 9 passed（不依赖数据库）；后端全套 pytest 10 passed。
- 在线验收 `backend/tests/p01_03_verify_catalog.py` RESULT: PASS（21/21）：4 资源全部 60 个目录字段经网关 `fields` 参数可选取（全部 200）；53 个可排序字段经 `sort=<col>;asc` 全部 200；7 类运算符 RSQL 形式实测生效（eq 主键单行、in 双主键、gt 整数、gte datetime、like 子串、is_null/is_not_null）；limit/offset 分页错行正确。
- 契约细化 `docs/contracts/tools.md` §3：别名与资源清单、类型→运算符矩阵、取值格式（datetime=ISO `YYYY-MM-DDTHH:MM:SS`、like=子串匹配由服务端包裹 % 并转义、in 值禁含 `,()`）、分页/超时上限、示例改用真实列名（id/customer_id，跨表展示字段说明 v1 无 join）。

### P01-01 / P01-02（2026-11-01 通过）

- P01-01 基线验证：`backend/tests/p01_verify_baseline.py` RESULT: PASS。
  - 账号隔离实测：work1_app 无 northwind 读取权限；northwind_reader 可读 northwind.orders（48 行），对 work1 库无读写权限、对 northwind 无写权限。
  - 订单 30 锚点：customer_id=27（Company AA），明细含 `Northwind Traders Beer`×100、`Northwind Traders Dried Plums`×30（数量列为 DECIMAL，断言用 int() 归一）。
  - 客户 1–8 订单数分布已记录，供 P01-05 的 A/B 授权范围选择。
- P01-02 DB2Rest 接入开发 compose（`compose.yaml`）：
  - 镜像固定 `kdhrubo/db2rest:v1.6.8`（`db2rest/db2rest` 仓库不存在，官方发布仓库为 `kdhrubo/db2rest`；tag 拉取后核对 digest）。
  - 仅绑定 `127.0.0.1:${DB2REST_PORT:-8080}`（netstat 实测仅 127.0.0.1 LISTENING）；depends_on mysql healthy；容器 healthcheck 用镜像自带 wget 探测 `/actuator/health`，`docker compose ps` 显示 healthy。
  - 连接 northwind：`DB_URL` JDBC 指向 northwind、账号 `MYSQL_NORTHWIND_USER`（SELECT-only），`INCLUDED_SCHEMAS=northwind` 白名单；应用库 work1 不可达（元数据缺失 400 + 账号无授权双重限制）。
  - 认证显式开启：`ENABLE_AUTH=true` + `AUTH_PROVIDER=apiKey`，鉴权文件经 compose 顶层 `configs` 内联注入（`${DB2REST_API_KEY}` 从 .env 插值，密钥不落任何仓库文件）；`.env` 新增 `DB2REST_API_KEY`（随机生成，未回显）与 `DB2REST_PORT=8080`。
  - 网关授权模型：GET `/v1/rdbms/**` 需角色 northwind-reader；POST/PUT/PATCH/DELETE 绑定无人持有的 write-denied 角色 → 网关层拒绝（实测 401 Authorization failure）；`/actuator/**` 显式排除。`ALLOW_SAFE_DELETE=false`、`DEFAULT_FETCH_LIMIT=200` 作网关兜底。
  - 验证脚本 `backend/tests/p01_02_verify_gateway.py` RESULT: PASS（10/10）：健康 200 UP 无需 key；无/错 key 读 401；正确 key 读 200 有数据；`filter=id==30` 单行且 customer_id=27；POST/DELETE 401；`users`、`work1.users` 均 400 不可达；无目录列举。
  - `/api/health/ready` 翻转：`backend/app/api/meta.py` 从 P00 占位改为真实检查（GET `{db2rest_url}/actuator/health` 期望 `{"status":"UP"}`），整体 ready 语义改为 mysql AND db2rest。实测：网关在 → `"db2rest","ready":true`（HTTP 200, 485ms）；`docker compose stop db2rest` → status `unavailable` + ready=false（"All connection attempts failed"）；重启后恢复。
  - 回归：backend pytest 1 passed；`docker compose config --quiet` 校验通过（避免插值后密钥回显）。

### P00（上一轮，全部通过）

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

- P01 验证脚本：`backend/tests/p01_verify_baseline.py`（P01-01 账号隔离与订单 30 锚点）、`backend/tests/p01_02_verify_gateway.py`（网关鉴权与隔离）、`backend/tests/p01_03_verify_catalog.py`（目录与网关一致性）、`backend/tests/p01_04_verify_query_tool.py`（query_database 全链路）、`backend/tests/p01_05_verify_scopes.py`（A/B 授权隔离）、`backend/tests/p01_06_verify_cases.py`（订单 30 与四类异常案例）、`backend/tests/p01_07_verify_demo_data.py`（合成库存/工单）、`backend/tests/p01_08_verify_mapping.py`（O1001 映射可执行验收）、`backend/tests/p01_09_verify_grants_reset.py`（受限授权与重置）、`backend/tests/test_data_catalog.py`、`backend/tests/test_query_database.py`、`backend/tests/test_authorization.py`（单元）
- P01-08 映射说明：`docs/northwind.md`《O1001 演示映射与测试身份》章节
- P01-07/P01-09 演示数据：`scripts/demo/init_work1_demo.py`（幂等初始化 + `--reset` 仅重置自建样例，均只作用于 work1_demo）
- P01-07 演示数据：`scripts/demo/init_work1_demo.py`（幂等初始化，仅 work1_demo）
- P01-05 授权：`backend/app/modules/tools/authorization.py`（映射/条件编译/调试身份）
- P01-04 适配层：`backend/app/modules/tools/query_database.py`、`backend/app/api/admin/tools.py`（调试端点）
- P01-03 资源目录：`backend/app/modules/tools/data_catalog.py`
- P01-02 服务编排：`compose.yaml`（db2rest 服务 + 内联鉴权 configs）、`backend/app/api/meta.py`（db2rest 就绪检查）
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

- DB2Rest 文档站 `docs.db2rest.com` 网络不可达（TLS 拦截）：官方文档实际地址为 `https://db2rest.com/docs`，并用镜像内 `BOOT-INF/classes/application.yml` 交叉核对 v1.6.8 的环境变量名（ENABLE_AUTH/AUTH_PROVIDER/AUTH_DATA_SOURCE/DB_URL/INCLUDED_SCHEMAS/DEFAULT_FETCH_LIMIT 与文档一致）。
- DB_ID 语义踩坑：`/v1/rdbms/db/{table}` 中的 `db` 是数据源标识（DB_ID 默认值），不是字面量。首配 `DB_ID=northwind` 导致所有读报 "Failed to parse RQL - DB not found"；改回默认 `db` 后正常。
- orders 表经网关返回的主键列名为 `id`（非 order_id）；filter 参数须用 `filter=id==30`。后续资源目录以网关元数据列名为准。
- 首次健康等待误报：PowerShell Invoke-WebRequest 对 chunked 响应返回 byte[]，`-match` 字符串匹配恒假；服务实际 200 UP（717ms）。改用状态码判断 + 独立探测脚本。
- 网关 RSQL 取值格式实测（P01-03）：datetime 列必须 ISO `YYYY-MM-DDTHH:MM:SS`（仅日期 400 "Error converting to LocalDateTime"）；空值运算符必须显式带值 `field=isnull=true`（裸 `=isnull=` 400）；`in` 为 `=in=(v1,v2)`；like 走 SQL LIKE 通配符。均已写入目录模块常量与契约文档。
- 网关对目录外列（如 attachments）不设防（fields 请求 400 仅因 BLOB 不可序列化，其他列 200）：列级收敛必须由服务端目录白名单保证，不能依赖网关 —— P01-04 校验层据此设计。
- 网关停机恢复演练：`docker compose stop db2rest` → `/api/health/ready` 立即降级 unavailable；`start` 后自动恢复（就绪检查含在 60s 内实测通过）。
- MySQL checkpoint 排序规则冲突（1267）：定位为 SELECT_SQL 中 `json_table` channel 列的隐式排序规则与服务端默认不一致；修复为投影显式 `convert(channel using utf8mb4) collate utf8mb4_unicode_ci`。已用"重启后新连接恢复"场景（重新 compile 同一图 + `Command(resume=...)`）验证通过。
- Alembic autogenerate 两次失败及修复：`ModuleNotFoundError: app`（env.py 显式插入 backend 目录到 sys.path）；`Access denied ... using password: NO`（config.py 根目录计算错误 parents[2]→parents[3]）；`versions/` 目录缺失（创建）；`now()` 缺省不被 MySQL 8 接受（改 `CURRENT_TIMESTAMP`）。
- API 首次启动失败两处及修复：入口文件缺 sys.path 引导（补 BACKEND_DIR 插入）；structlog 25.5.0 的 configure 参数名为 `cache_logger_on_first_use`（原文误写 `cache_log_on_first_use`）。
- Worker 首次停止验证未走信号处理器（PowerShell Stop-Process 不产生 Python 信号）：为 worker_entry 增加 Windows SIGBREAK 处理，并以 CREATE_NEW_PROCESS_GROUP + CTRL_BREAK_EVENT 实测优雅退出（exit 0 + 清理日志）。
- Vite 7 默认仅绑定 IPv6 ::1：双域名方案（P11）主机名将解析到 127.0.0.1，两个应用 vite.config 显式 `host: '127.0.0.1'`。

## 尚未通过或被阻塞的验收项

无（P00、P01 全部通过；真实模型测试按计划在 P04 进行）。

## 下一项任务与执行入口

P02-01 验证并锁定 MySQL checkpoint 适配器与 LangGraph 兼容版本；核对初始化、保存、读取与重启恢复行为。入口：`backend/tests/p02_01_verify_checkpointer.py`（版本核对 + setup 幂等 + 独立子进程 `--resume-phase` 重启恢复）；适配器基类 `backend/app/infrastructure/checkpointer.py`（P00 已修复排序规则冲突）。

## 新增或修改的技术决策及原因

- DB2Rest 镜像固定为 `kdhrubo/db2rest:v1.6.8`：官方发布仓库即 kdhrubo/db2rest，`db2rest/db2rest` 不存在；版本以文档站点与镜像内 app.version 一致性核对。
- 鉴权文件用 compose 顶层 `configs.content` 内联 + `.env` 插值生成：API Key 只存在于 .env 与运行时容器，不进入任何仓库文件；compose 校验一律用 `--quiet` 防止插值后密钥回显。
- 网关写拒绝放在鉴权层（写方法绑定无人持有的角色）而非依赖 ALLOW_SAFE_DELETE：与 northwind_reader 账号 SELECT-only 形成双保险，任一层失效仍有兜底。
- 网关 `DEFAULT_FETCH_LIMIT=200` 仅为兜底；应用侧资源目录已定义更严格的分页/超时上限（P01-03 落地：default 20 / max 200 / offset≤10000 / 单查询 5s、适配层硬上限 8s）。
- 数据源别名定为 `demo-business`（与 P00 契约示例一致），engine=db2rest、db_id=db；别名只做目录精确查找、允许连字符，表/字段名走严格标识符白名单后拼入网关请求。
- 目录类型体系收敛为 5 类（integer/number/string/text/datetime）：tinyint 按整数展示（discontinued 0/1 语义写入说明），避免布尔→tinyint 翻译歧义；TEXT 类型自动不可筛选/排序。
- RSQL 值一律引号化：网关解析器不接受含空格裸值（400）；引号内 `\` 与 `"` 转义实测可用。数值保持裸值。授权条件与服务端条件的 AND 在片段列表层拼接，杜绝把用户输入拼进过滤串。
- truncated 判定用「生效 limit+1 探测行」而非保守的 len==limit：当前演示表均 <200 行，不受网关 DEFAULT_FETCH_LIMIT 缺省行为影响；截断时才多发一次 /count 请求补 total_available。
- 授权范围编译收敛在 run_query_database 单一入口（而非各调用方自行注入）：P01-05 首版曾在调用方编译，HTTP 端点漏注入导致 A 头请求返回全表 48 行——重构为入口内编译后所有路径（HTTP 端点/服务层/授权层白名单推导）统一强制。
- order_details 授权用 order_id 白名单而非宽放行：RSQL 无子查询，白名单经 scoped orders 查询推导并进程内缓存（northwind 静态只读）；超 in 上限或推导截断均 fail-closed 403。
- 演示数据重置采用 `init_work1_demo.py --reset`（仅 DELETE work1_demo 两表后重建固定种子）而非 TRUNCATE/DROP：语句范围显式排除 northwind 与应用库，重置后以表指纹（COUNT+SUM(id)）实测证明未受影响；幂等 upsert 与 reset 两种模式并存，前者修值不删行、后者可清掉测试遗留行。
- Node 采用本地 `.tools\nodejs`（v22.23.4）而非系统安装：系统 PATH 无 Node，离线环境从 npmmirror 引导，避免污染系统环境；所有脚本优先使用该目录。
- pip 使用阿里云镜像、npm 使用 npmmirror：pypi.org 与 registry.npmjs.org 在当前网络不可达（TLS 拦截）。依赖版本全部锁定到 `backend/requirements.txt`。
- `pytest` 锁定 8.4.1（9.x 与 pytest-asyncio 1.2.0 冲突）；`structlog` 25.5.0（镜像最新）；`langchain` 采用 1.4.7（镜像可用版本）。
- LangGraph checkpoint 表不由 Alembic 管理：适配器 `setup()` 自建且随版本演进，迁移层显式排除（EXCLUDED_TABLES），避免双向管理冲突。
- MySQL checkpoint 排序规则修复放在应用层子类（`FixedCollationPyMySQLSaver`）而不是改数据库排序规则：后者需重建库并违反"保留现有数据"约束。
- API 路由前缀：用户端 `/api/user`，管理台 `/api/admin`，健康检查 `/api/health/*`，OpenAPI `/api/docs`。
- 前端 dev server 显式绑定 `127.0.0.1`：Vite 7 默认 localhost 仅绑 IPv6 回环，双域名模板（P11）主机名解析到 IPv4。
