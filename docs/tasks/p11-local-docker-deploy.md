# P11 本地 Docker 部署（无域名切片）

日期：2026-11-08

## 目标

用 Docker 在本机部署一套完整可用的 SkillTailor：用户端、管理台、API、Worker、MySQL、DB2Rest 全部容器化，浏览器经本机端口即可访问。不做域名与 HTTPS，是 P11-01/P11-02 的本地化切片，也是后续双域名部署模板的底座。

## 范围

- 新增独立部署栈 `deploy/`：Compose 项目名 `skilltailor-deploy`，与根目录开发用 Compose 项目（网关）互不影响。
- 新增后端镜像（API 与 Worker 共用）与前端镜像（用户端、管理台各一，多阶段构建）。
- 两个 Web 入口用 nginx 静态托管前端并把 `/api` 反向代理到同一 API，本机端口 `127.0.0.1:8180`（用户端）与 `127.0.0.1:8181`（管理台）。
- MySQL、DB2Rest、API、Worker 一律不发布宿主机端口，只在部署网络内部访问。
- 一次性初始化服务：Northwind 导入与只读账号、应用库迁移、默认管理员、合成演示库。
- `deploy/.env.example` 无秘密；`deploy/.env` 由生成脚本写入随机秘密，加入 `.gitignore`，不在对话、日志或提交中回显。

## 不做

- 不做域名、HTTPS、公网访问；COOKIE_SECURE 保持关闭。
- 不动现有开发环境：不碰 `mysql-3306` 容器与 `mysql-3306-data` 卷，不碰开发网关 `skilltailor-db2rest-1`，不复制开发库数据——部署库是全新空库，按新环境初始化顺序灌入。
- 不配置真实模型 Key（登录管理台后由管理员填写）；不跑真实模型对话。
- 不做备份恢复演练、保留策略定时任务、正式验收文档（P11-06/07/08/09 后续批）。

## 关键决策

| 决策 | 选择 | 理由 |
| --- | --- | --- |
| 数据来源 | 全新独立 MySQL 卷，按新环境顺序初始化 | “部署”验证的是交付物可从零拉起；同时保证开发库数据零风险 |
| 双入口实现 | 端口区分（8180/8181），两个 nginx 同构配置 | 本地无域名；配置模板与未来按域名拆分时同构，仅换 server_name 与证书 |
| 部署网络边界 | 仅两个 Web 入口发布到 `127.0.0.1`，其余内部 | 与 P11-02“网关与数据库仅内部”一致 |
| 初始化方式 | 一次性服务（`db-init` → `app-init`），幂等可重跑 | 对应 P11-04 顺序：库 → 迁移 → Northwind → 演示库 → 管理员 |
| CSRF 来源白名单 | 显式包含 8180/8181 的 localhost 与 127.0.0.1 形态 | 生产不继承开发地址（P11-03） |
| 管理员口令 | 生成随机值写入 `deploy/.env` 的 `BOOTSTRAP_ADMIN_PASSWORD` | 用户可自行查看；不在对话中回显；建议首登后修改 |

## 产品代码改动

- `scripts/demo/init_skilltailor_demo.py`：连接地址与凭据支持进程环境变量覆盖（默认行为不变，仍为 127.0.0.1 + 根目录 .env）。原因：容器内初始化时 MySQL 地址是服务名，且不应挂载开发 .env。

## 验收口径

1. `docker compose -f deploy/compose.yaml` 一套命令拉起全部服务，健康检查通过。
2. `http://127.0.0.1:8180` 与 `http://127.0.0.1:8181` 返回各自前端页面，`/api/health/ready` 两端口均 `status=ok`（MySQL 与 DB2Rest 就绪）。
3. 管理台端口可用 `deploy/.env` 中管理员口令登录成功（purpose=admin），拿到管理会话 Cookie；用户端注册/登录链路由用户在浏览器复核。
4. 部署库存在：`skilltailor` 30 张表 + 迁移版本 `e6c9b3d7f2a4`、`northwind` 20 表 511 行、`skilltailor_demo` 两表固定种子。
5. 开发环境不受影响：`mysql-3306` 与开发网关容器状态不变。
6. SSE 代理验证降级：未登录走真实 SSE 端点只能到 401（证明路由与代理生效）；登录后的真实事件流留待用户浏览器复核。

## 回退

- 部署栈整体删除：`docker compose -f deploy/compose.yaml down`（保留卷）或 `down -v`（仅删除 `skilltailor-deploy_mysql_data` 这一部署卷，绝不影响其他卷）。
- 不修改任何开发库数据；产品代码改动（演示初始化脚本）默认行为不变，可独立回退。

## 施工与验收记录

- 2026-11-08 施工：新增 `.dockerignore`、`docker/backend.Dockerfile`（API/Worker 共用镜像）、`docker/frontend.Dockerfile`（多阶段构建，`WEB_APP` 参数区分两端）、`deploy/compose.yaml`（项目 `skilltailor-deploy`，mysql/db-init/db2rest/app-init/api/worker/user-web/admin-web 八个服务）、`deploy/nginx/web.conf`、`deploy/init/northwind-init.sh`、`deploy/.env.example`、`deploy/generate-env.sh`（随机秘密只写文件不回显）。产品代码唯一改动：`scripts/demo/init_skilltailor_demo.py` 支持进程环境覆盖连接地址与凭据，默认行为不变，已在开发库幂等回归（3+3 行不变）。
- 2026-11-08 偏差与修正：
  - 多服务共用同一镜像标签并行构建报「image already exists」：改为仅 `api` 服务构建 `skilltailor-backend:local`，`worker`/`app-init` 复用同一标签。
  - 首次启动 Web 入口 `/api` 502：部署环境漏设 `API_HOST`，uvicorn 绑定容器回环——容器自身存活检查（同容器回环）不暴露此问题，跨容器代理才暴露；补 `API_HOST=0.0.0.0` 后恢复。
  - 验证口径注意：`/api/health/ready` 依赖未就绪时仍返回 HTTP 200 + `status=unavailable`，就绪判定必须检查响应体的 `status` 字段而非状态码。
  - 用户实测反馈「所有变更操作报变更操作不被信任」：部署环境漏设 `ALLOWED_ORIGINS`，后端回落开发默认白名单（5173/5174/8000），登录后带 Cookie 的全部变更操作被 CSRF 来源校验拒绝（`csrf_origin_rejected`）。首轮冒烟只测了登录——登录不带会话 Cookie、按设计豁免来源校验，恰好漏过此缺陷。修复：`app_env` 显式注入 8180/8181 的 localhost 与 127.0.0.1 四种来源；验证升级为「登录后带 Cookie 的变更请求」，空请求体在四种来源下均到达参数校验层（422）而非 403，且该用例已纳入后续部署验收口径。
- 2026-11-08 用户实测：前台对话 403「用户不存在、已停用或无授权范围」（`actor_unresolvable`）——新环境由管理员创建的普通用户尚无业务数据授权范围，执行上下文解析失败属预期权限行为而非部署缺陷；操作路径为管理台「用户管理」行内编辑授权范围（客户编号，逗号分隔）。README 部署章节已补充该冷启动说明。
- 2026-11-08 验收：
  - 八服务全部达到预期状态：mysql/db2rest/api healthy，db-init 与 app-init 退出码 0，worker/user-web/admin-web 持续运行。
  - 部署库核对：`skilltailor` 30 张表、迁移版本 `e6c9b3d7f2a4`；`northwind` 20 张表（导入脚本校验 SQL 通过）；`skilltailor_demo` 2 张表固定种子 3+3 行；`northwind_reader` 仅持有 `northwind` 与 `skilltailor_demo` 的 SELECT。
  - 入口核对：8180/8181 分别返回用户端（「Agent 平台」）与管理台（「Agent 平台管理台」）；两端口 `/api/health/ready` 均 `status=ok`（MySQL 与 DB2Rest 就绪）。
  - 登录链路：管理台端口以 `deploy/.env` 口令登录 `admin` 成功，下发 `skilltailor_admin_session` Cookie，`/api/admin/me` 返回默认管理员身份；未登录访问 SSE 事件端点返回 401（代理路由与鉴权均生效）。登录后带 Cookie 的变更请求在四种入口来源下均通过 CSRF 校验（2026-11-08 修复后复验）。
  - 重启保留：全栈 `docker compose restart` 后应用库仍 30 张表、ready 恢复 `ok`、管理员可重新登录。
  - 初始化幂等：重跑 `app-init` → 迁移无变更、管理员已存在跳过（不重置口令）、演示数据 3+3 行不变。
  - 开发环境未受影响：`mysql-3306` 与开发网关 `skilltailor-db2rest-1` 全程运行未动；本栈新增数据卷 `skilltailor-deploy_mysql_data`，未触碰 `mysql-3306-data` 与既有 `skilltailor_mysql_data`。

- 2026-11-08 用户实测「对话报 connect_error」：生效配置修订 #2 的 Base URL 填了 `http://127.0.0.1:18791/v1`（宿主机本地模型网关）。容器内 `127.0.0.1` 指向容器自身，Worker 连接被拒；`host.docker.internal:18791` 实测可达。处置：直接修正部署库修订 #2 的 base_url（运维修正，偏离「修订不可变」产品语义，仅因无法读取已加密 Key 代用户重建修订；部署库无成功运行受影响）。修正后连接测试 `ok=true`（deepseek-v4.1-flash，1066ms）；`deploy/.env.example` 与 README 补充容器内本地服务地址必须用 `host.docker.internal` 的说明。
- 2026-11-08 内置浏览器全流程走查（探针账号 probe-a，授权 1/3/4/27）：登录→首登强制改密→真实对话「查询 30 号订单的客户和商品」→事件流→整页刷新会话恢复→技能仓库/我的技能/运行记录/账户页；管理台以真实 admin 会话只读走查五页。结果：端到端答案与演示规格完全一致（Company AA、Beer 100、Dried Pluns 30，拼写按数据为准）；运行 `succeeded`，5 次工具调用中第 1 次「查询销售订单」失败后 Agent 自愈重试成功；用量计量入账（10 次调用）；审计动作清单完整。
- 2026-11-08 走查发现的产品观察（非阻塞，改进候选）：(1) 最终成功的任务因中间一次工具失败被标「有失败步骤」，文案对普通用户有迷惑性；(2) `tool_call_results` 表本轮 0 行，5 次对话工具调用未入记录表，F3 覆盖范围待核对；(3) 前端事件获取走 `events?after=N` 游标拉取，未见 EventSource 长连接使用，与「SSE 进度」架构描述的客户端实现口径待核对；(4) 前端事件获取、登录等链路无问题，但「切换确认卡片在页底不自动滚动」「无价格修订时切换禁用无就地引导」两条可用性问题维持前述记录。走查另确认：IAB 内置浏览器的 Playwright click/Enter 事件派发有怪癖（DOM click 正常），属自动化工具问题非产品缺陷。
- 2026-11-08 走查账号处置：`probe-admin` 已停用（未使用过）；`probe-a` 保留（含一条演示对话记录），可在管理台「用户管理」停用。

## 未验证与后续

- 用户浏览器真实 UI 操作（登录、用户注册、对话、技能制作）未自动化执行；服务端链路已通，界面体验由用户在 127.0.0.1:8180 / 8181 复核。
- 真实模型对话与登录后的 SSE 事件流未验证：部署栈未配置 Provider Key，需管理员在管理台配置后体验。
- Worker 仅确认启动日志正常（worker_started、无错误循环），未执行真实任务。
- 保留策略定时任务（`retention_entry`）未纳入部署栈；备份恢复未演练；双域名/HTTPS 模板未做——均属 P11 后续批次。
- 镜像基础标签未固定 digest、未做多平台与体积优化；正式交付批再固化。
- 用户实测暴露的可用性观察（产品改进候选，非部署缺陷）：管理台「切换」按钮点击后确认卡片渲染在页面最底部且不自动滚动，容易误以为点击无效；且目标配置修订无同模型价格修订时确认按钮禁用、无就地提示。改进方向：beginSwitch 后 scrollIntoView 确认卡片，并在无匹配价格修订时给出引导文案。

