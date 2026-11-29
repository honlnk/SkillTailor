# 开发进度记录

> 依据 `docs/development-plan.md` 第 7.2 节模板维护。只记录实测通过的内容；检查失败保留具体错误与修复入口。
> 本文件不包含任何密钥、真实凭据或用户业务查询内容。

## 当前阶段和任务

上一轮缺陷修复 F0–F6 的实现与提交保留为历史。2026-11-08 复核修复批（R1–R4，执行清单 `docs/review-remediation-checklist.md`）已完工：在途授权、升级迁移、写工具幂等、刷新恢复、旧快照收敛、计费与契约及真实验收证据的缺口全部修复并经独立真实证据验收；同日收尾批 R5 处理复核发现的三项残余缺口（迁移终态事件 1062 冲突、快速门禁隔离、旧数据副本演练补齐），**当前 F6/P10 维持「通过（重新验收）」，P11 阻塞解除但按原计划独立执行、本轮未开始**。P10 各任务记录保留于下方专节，旧 CI 证据仍按各自有效性声明理解。

## 已通过阶段

项目标识于 2026-11-08 统一为 SkillTailor 系列。历史记录中的旧应用库名、演练库名、脚本名和当时工作目录保留原文，不再代表当前配置；现行名称与本地无损迁移记录见 `docs/tasks/project-identity-rename.md`。

- [x] P00 工程初始化与接口契约（2026-11-01 通过，全部 7 项任务 + 验收清单）
- [x] P01 演示数据与 DB2Rest 查询（2026-11-01 通过，P01-01 ~ P01-09 全部任务 + 阶段验收）
- [x] P02 Worker 与中断恢复技术验证（2026-11-01 通过，P02-01 ~ P02-08 全部任务 + 阶段验收）
- [x] P03 身份认证与权限服务（2026-11-02 通过，P03-01 ~ P03-06 全部任务 + 阶段验收）
- [x] P04 Provider 配置与模型用量（2026-11-02 通过，P04-01 ~ P04-08 全部任务 + 阶段验收；真实 DeepSeek 兼容验证通过）
- [x] P05 对话 Agent 与用户端基础闭环（2026-11-03 通过，P05-01 ~ P05-08 全部任务 + 阶段验收；真实模型 + DB2Rest 真值对照验证通过）
- [x] P06 流程协议与个人技能后端（2026-11-03 通过，P06-01 ~ P06-11 全部任务 + 阶段验收；真实模型经 run_workflow 父子链路 + DB2Rest 真值对照验证通过）
- [x] P07 对话制作技能与个人管理界面（2026-11-04 通过，P07-01 ~ P07-09 全部任务 + 阶段验收；真实模型在线 E2E 制作→修改→试运行问答→保存→新对话复用全链路 + 隔离与禁用核验通过）
- [x] P08 共享仓库与版本安装（2026-11-05 通过，P08-01 ~ P08-10 全部任务 + 阶段验收；E2E 跨项衔接 + 真实模型在线对话走仓库三工具核验通过）
- [x] P09 管理台完整交付（2026-11-05 通过，P09-01 ~ P09-07 全部任务 + 阶段验收；管理台五步闭环 + 真实连接测试 + 普通用户调管理接口全量被拒核验通过）

提交基线（按第 1.4 节规则补记上一阶段提交）：P01 阶段完成提交 cbaee9b（P01-02 网关接入与账号基线）、54c3cc2（P01-03..06 数据目录/受限查询/A-B 授权作用域）、5d3be5e（P01-07..09 演示数据、O1001 映射、授权边界重置）、9b85ea3（P01 阶段验收记录与进度清单）。P02 阶段完成提交 54fe3a8（P02-01 checkpoint 验证）、f6cc390（P02-02 任务队列）、d5c37cc（P02-03/04 最小流程与问题幂等）、2b0a105（P02-05/06 答案与取消竞态）、fc7f3b8（P02-07/08 Worker 与强杀窗口）、02028da（P02 阶段验收记录与技术验证实测）。P03 进行中提交 19388a2（P03-01 身份表迁移与 identity 模块）、45e4329（P03-02 会话生命周期与凭据重置）、24a5776（P03-03 会话用途分离、安全 Cookie 与 CSRF 来源检查）、39c3415（P03-04 正式执行上下文与统一对象归属）、2f2b650（P03-05 账号启停与执行上下文复查点）、1506cfc（P03-06 两端登录页面与路由状态恢复）、1ffe7d8（P03 阶段验收记录）。P04 进行中提交 da17671（--no-ff 合并 codex/usage-billing：P04-06/P04-07 纯用量计费内核，合入前审查代码与 11 项内核测试、合入后全套 pytest 86 passed）、939d388（P04-01 Provider 配置修订/价格修订/单行指针与 DeepSeek 模板）、95a1f63（P04-01 进度记录）、cbf8d29（P04-02 Key 服务端加密保存）、9510fae（P04-02 进度记录）、5145fff（P04-03 保存/连接测试/明确切换 + 真实 DeepSeek 兼容验证）、cb3eaf4（P04-03 进度记录）、a26af88（P04-04 统一模型调用入口 + 真实端点流式/工具/取消验证）、4172706（P04-04 进度记录）、fcb6191（P04-05 model_calls 落库 + 真实调用计量在线验证）、5655361（P04-05 进度记录）、1c4cdf8（P04-07 流式调用落库与归属接线 + 真实网关在线验证）、5cdf034（P04-08 Provider 管理页面/用量接口/页面验证记录与计划勾选）、b67c698（P04 阶段验收记录与进度更新）、4ebc490（P06 校验器预集成基线登记）。P05 进行中提交 3aafe38（P05-01 agent 循环）、17710ae（P05-02 工具接入与 GraphInterrupt 穿透修复）、7ac3b82（P05-03 会话/消息/对话任务持久化与串行）、cc021bb（P05-03 进度记录）、2661ac0（P05-04 读取/SSE/游标/快照）、55a3f10（P05-04 进度记录与 P05-05 执行入口）、e8b23c0（P05-05 用户端四区工作区与真实事件流恢复）、769080a（Worker 任务耗尽收敛孤儿运行 + chat 工厂传会话工厂，含 2 项回归）、eba3e3f（P05-05 进度记录与计划勾选）、b4f101f（P05-06 问题正文历史与输入区上方唯一操作表单）、f00f171（P05-07 用户停止端点与取消传播子运行、空结果失败及停止竞态收敛）、4c155b7（P05-07 等待收线重发问题事件，重连不误报断连）、e7345e9（P05-07 恢复执行预算按执行时段重置，不含用户等待时间）、01b1a61（P05-07 输入区停止/停止中/等待/断连/错误状态与流自建重连）、22bae94（P05-07 进度记录与计划勾选）、86e0b9f（P05-08 阅读暂停跟随与回到最新入口，切换会话从底部开始）、45a948b（P05-08 进度记录与计划勾选）、cee4897（P05 Worker 空闲对账补写强杀窗口丢失的 run_finished，含回归）、f9aa7ab（P05 阶段验收记录与进度更新）。P06 进行中提交 15ebfe2（P06-05/06 技能不可变修订与受限文本文件存储，正式工具契约接入校验器）、1d46a54（P06-07 技能 CRUD、草稿、启停与删除）、02e7f2d（P06-08/09 合法配置编译 LangGraph 执行，run_workflow 正式与试运行）、6d25a9d（P06-10/11 父子任务关联、幂等唤醒与终态信封回填）、ade5dfc（P06 阶段验收记录与进度更新）。P07 进行中提交 4274b96（Worker 执行异常路径固化任务标识字段，任务行被外部删除时处置 lost 不再逃逸 ObjectDeletedError，含 2 项回归）、c826faf（P07-01 manage_workflows/validate_workflow 接入 Agent 与进度记录）、926198c（P07-02 制作循环落地，校验与修正各设 5 次上限，超限如实收敛）、548503f（P07-03 技能成果入口与右侧流程/修改/校验三标签，skill_updated/skill_validated 事件随运行流推送）、2806962（P07-04 流程预览执行路径对照、修改标签业务摘要与文件差异、校验问题定位节点）、77f335d（P07-05 页面试运行入口，收集输入经同一 create_skill_run 服务执行，轮询展示步骤结果与命中路径）、87f60b2（P07-06 页面保存修订入口，草稿必过统一校验，通过即新个人修订本人可用）、c6595ad（P07-07 我的技能页面，搜索/来源筛选/详情/使用/对话修改/复制修改/启停/删除/历史修订，写路径与工具同服务）、491f107（P07-08 运行记录页，跨技能运行列表与详情、等待中返回原问题就地作答、重新执行创建新运行）、8ac3282（P07-09 输入区技能选择与版本片、可移除引用标签随消息携带，技能页使用/修改预选回当前会话不自动运行）、12d8923（P07 阶段验收修复——制作提示内嵌合法样例、校验反馈点名多余字段、会话内子技能问答可经答案端点恢复，含 3 项回归）、52388c9（P07 阶段验收记录——在线 E2E 26 项全过、修复登记与基线补记）。P08 进行中提交 491a5ae（P08-01 共享仓库数据模型——共享技能/不可变版本/安装记录/推荐指针与个人修订分开保存）、ab875ce（P08-02 上传绑定明确选定的个人修订/共享版本号/共享意图——保存与试运行不触发上传，说明文本不授予意图）、be68855（P08-03 上传包内容筛查——疑似凭据阻断不落行（掩码反馈），疑似业务数据标记随版本落库待人工复核）、aa54b6f（P08-04 包入口限定——仅从个人修订上传，无归档导入端点，最终包同闸门校验与纵深防御锁定）、bbead57（P08-05 版本状态机——四态流转表与退回原因必填，推荐指针保护，内容列任何流转不可变）、897c971（P08-06 管理员仓库 API 与基础界面——版本校验/发布/废弃/推荐指针，多版本并存发布）、3974297（P08-07 仓库搜索/详情/版本视图——作者与输入示例依赖已发布版本，他人未发布 403 不可读）、11193bb（P08-08 指定版本下载/兼容检查/安装与仓库页——副本来源哈希可追踪，安装不增权限）、ef9de1b（P08-09 主动升级同一副本追加修订——旧运行原快照，废弃阻止新装保留历史）、b73e276（P08-10 仓库三工具接入对话 Agent——八工具注册完整，固定流程禁用，上传需明确共享意图）、ea26104（P08 阶段验收 E2E——全生命周期跨项衔接与下载面卫生/哈希实测）。P09 进行中提交 f0e0a4d（P09-01 管理台布局完善——AdminShell 四模块导航骨架、AdminApi/契约对齐后端、用量费用与用户管理独立页、浏览器 GUI 验证全过）、3aef0d9（P09-01 进度记录与计划勾选）、a1d57f5（P09-02 Provider 配置与价格维护完善——连接测试结果带被测上下文与时间，Key 替换语义说明，修订表创建时间列，空态属性修复）、3f03c47（P09-03 用量费用页筛选完善——model-calls 六参数服务端筛选与同范围汇总、币种卡片下钻、filter_options 去重模型、UsageView 筛选工具栏与 GUI 验证）、90bfa4d（P09-04 明细展示当时价格/缓存分类/请求状态及完整性——价格快照随行返回与九列明细、JS 点击 GUI 验证）、eab735f（P09-05 共享技能列表/版本列表/版本详情完善——结构化处理记录、校验复核四区视图、推荐版本解析定位、流转时间戳数据库时钟统一）、9c27625（P09-06 用户维护操作——新建/范围/启停/重置/关联用量全操作落地与两处实现期缺陷修复）、dfa794f（P09-07 审计信息记录——admin_audit_log 只追加表与独立事务落行、11 个管理写端点成败全接入、审计查询端点与管理台只读页、六夹具清理补齐）。P10 进行中提交 0d494a6（P10-01 连接测试 tested_at 顶层契约修复）、bc75509（P10-01 验收报告与矩阵执行记录）、c7d3251（P10-02 A16 强杀接管续跑预算时段重置修复）、e3c8ca1（P10-02 A18 SSE 具名心跳帧+客户端帧超时看门狗+停泊轮询去 20s 上限）、f79bee5（P10-03 跨用户响应/并发冲突答案/回答停止竞态/停用改权恢复四项 HTTP 层回归）、a60d0b5（P10-03 进度记录，哈希按 1.4 节规则于本轮补记）、02e32c5（P10-04 对话运行 pinned 模型配置随运行持久化修复）、33f1c68（P10-04 进度记录，哈希按 1.4 节规则于 P10-05 轮补记）、6523e80（P10-05 主题令牌双套/切换/711 处颜色清零/问题卡片与工作区头部重排/Markdown 渲染/全局 CSS 重置）、3edb327（P10-05 对话运行工具过程事件与三项回归）、e6266eb（P10-05 效果图对照与主题交付记录——A22 视觉部分转通过，响应式断点转 P10-06，哈希按 1.4 节规则于 P10-06 轮补记）、7daa4c3（P10-06 共享 useViewport 四档断点/列表与导航抽屉/详情覆盖视图/表格局部滚动，含三处真实缺陷修复）、352fe75（P10-06 响应式实测记录与 A22 转通过，哈希按 1.4 节规则于 P10-07 轮补记）、b6b0575（P10-07 长内容与异常态五处真实缺陷修复——详情页长名折行、失败原因可读、连点去重、工作区标题兜底）、fbfbf13（P10-07 长内容与异常态八项实测记录与 A22 证据，哈希按 1.4 节规则于 P10-08 轮补记）、3de690b（P10-08 六类上限集中声明并实读/`GET /api/limits` 生效值与来源/修掉查询上限与超时两处死配置/保留清理策略与引用保护）、8280d2f（P10-08 上限配置与清理策略记录，哈希按 1.4 节规则于 P10-09 轮补记）、adf2471（P10-09 CI 三档门禁、自动集成分组、真实模型与浏览器显式任务、跳过不计通过）、4d99737（P10-09 CI 门禁记录与 P10 阶段任务完成，哈希按 1.4 节规则于下一轮补记）。P00 基线 a06d900。另：codex/integrate-workflow 会话已于 2026-11-02 将 P06 流程校验器预集成上主线——8a9a21a（合并 codex/workflow-validation@540c6ae）、24870aa（根依赖 jsonschema==4.25.1）、b45e8c5（在该结果上合入 P04-07 主线链 e9f1414）、09c0b42（集成记录），P04-08 与阶段验收即在含该模块的合并树上通过（全套 260 passed = P04 基线 144 + 校验器 115 + P04-08 新增 1）。

## 本次完成内容

### 复核修复批 R1–R4（2026-11-08 完成，基线 main@5cfce14；P10 恢复「通过（重新验收）」、P11 阻塞解除）

- **R1 在途授权与升级迁移**（d8cd300 + df445db）：`runs.authorization_version` 锚点迁移 d4a8c2f6e1b9 + 收敛补偿迁移 e6c9b3d7f2a4；start/resume/子唤醒三入口对账 + 图内版本守卫，改权后旧执行上下文的模型轮与写请求 fail-closed（authorization_changed），重登恢复可用；授权时序回归 8 passed（在途改权可控事件序），全量单元 237 passed。
- **R2 幂等、恢复与问题契约**（e0eb4d5、7f24943、5bcfa78）：R2.1/R2.2 写工具幂等（执行前查记录先于快照预检、RecordedWriteOutcome.replayed 契约、上传重放快路径防同名冲突）；R2.4 user_question 事件补 response_schema、R2.5 协议一致性对账 + 三类不兼容立即升级中止（终态取消+问题失效+事件一次+父唤醒一次）；R2.3 前端 loadSnapshot 请求代数、活动运行补水增量恢复、事件按 sequence 去重与收敛防回退。全量单元 285 passed（含 R2.4 取回暂存 7 项）。
- **R3 计费、契约与运维**（bc923ca、a7d5e64、99c499b、76d63c5、fa09698）：R3.1 计费组合矛盾下界（缺输入 out+reasoning、缺输出 inp+reasoning、缺输入 hit+miss）；R3.2 保存失败结构化 issues 单一收集器（保存与独立校验等价）；R3.3 count 严格守卫与契约 total_available；R3.4 测试库建库脚本 pymysql `%%` 转义（F0 尾巴清偿）；R3.5 工具步骤落库摘要只含工具名+参数键名；R3.6 运行级 stop_run 服务 + POST /runs/{run_id}/stop + RunsView 独立取消入口（R3.7 尾巴如实登记）。
- **R4 验收机制与真实证据**（3f5741c、04bc5ce、13f6637、d6aaf2e）：R4.1 发布聚合门禁 --release（三组不短路、分组标签、退出码 0/1/2）；R4.2 跨进程竞态 9/9（三份独立报告，父子层停止语义分层如实登记）；R4.3/R4.4 真实模型演练 9/9 腿（创建/校验/保存修订 1.0.0–1.0.2、动作快照 params 12 键含 content_hash、拒绝零版本、同意恰一个 pending）；R4.5 在线烟测 4/4 + 浏览器全路径走查（走查新发现 2 个缺陷并修复：首登待改密登录死路、等待回答连接中断误报）；R4.6 门禁全绿（迁移 ×2、646 passed/0 skipped、前端 typecheck+build、应用库 CHECKSUM 不变）；R4.7 清理与复扫（进程全停、凭据文件删除、测试库重建、零密钥泄漏）。
- **提交清单**：d8cd300、df445db（R1）、e0eb4d5（R2.1/R2.2）、7f24943（R2.4/R2.5）、5bcfa78（R2.3）、bc923ca（R3.1）、a7d5e64（R3.2）、99c499b（R3.3）、76d63c5（R3.4）、R3.5/R3.6 修复与前端（含在 76d63c5 与相邻提交）、fa09698（R3 门禁文档）、3f5741c（R4.1）、04bc5ce（R4.6 测试契约同步）、13f6637（走查缺陷 #1）、d6aaf2e（走查缺陷 #2）、本提交（文档同步）。
- **未按计划实现**：R4.3 演练未预设「真实模型会反问参数澄清」——初版断言与脚本三处偏差（S1 误把 snapshot_hash 列当契约、M 腿等待未处理反问、演练缺一次性 MASTER_KEY）在真实运行中暴露，逐一修正后全绿；修正过程全部留痕于施工记录。
- **留尾巴**：24 个历史在线验证脚本未改造（R3.7 登记）；应用库走查遗留数据（走查账号 2 个、演练技能 1 个、Provider 指针指向本地桩修订 #2——用户使用前需经管理台切回真实 Provider 并配 Key）；制作额度进程内存计数残留与成果事件独立短事务取舍（R2.1 登记）；IAB 截图面超时以 DOM 快照留证。

### 复核修复批收尾 R5（2026-11-08 完成，基线 main@268303d；P10 维持「通过（重新验收）」、P11 未开始）

- **复核发现（三项残余缺口）**：①两条升级迁移（f4c6e8a2b1d9/e6c9b3d7f2a4）在目标运行已有取消终态事件（run_finished + dedup_key='cancelled'）但仍处等待态时，直接 INSERT 同 dedup_key 终态事件撞 `uq_run_event_dedup` 唯一约束（MySQL 1062），升级中断——f4 原迁移与补偿迁移均受影响；②快速门禁 `test_review_authorization_boundary.py` 恢复入口两用例（waiting_user / running）未隔离 `_cancel_open_questions` 的全局会话工厂，快速门禁下读取项目配置触发 quick_guard 拦截；③上一轮旧数据副本演练未覆盖「已有取消终态事件」「旧版错误迁移遗留孤儿」等场景，不能作为完整副本演练证据。
- **R5.1 迁移修复**（1d4d094）：红先行——集成回归 `tests/integration/test_upgrade_terminal_event_reuse.py`（真实 MySQL 独立测试库，runpy + Operations.context 直执行迁移体）冲突三场景 + 重跑幂等 4 failed / 6 passed（1062，红证据 `.tmp/r5-migration-red.log`）→ 修复后 10 passed。修复口径与运行时 emit_event 唯一冲突处理一致：先读同键已提交事件，存在即复用并只把运行行收敛到该事件已声明的终态（UPDATE 带 waiting_user 守卫，已收敛状态不重复取消、不伪造第二条终态事件）；补偿迁移 running 分支补 `cancel_requested_at IS NULL` 守卫（更早取消请求不刷新、重跑幂等）。正常父子等待、级联中止、running 子运行交 Worker 收敛、可排水保留、历史已完成不变、非升级中止父任务不补偿等既有语义由同文件 6 项用例锁定；单元层补两条迁移源码结构守卫（4faacf8）。
- **R5.2 快速门禁修复**（4faacf8）：离线测试桩掉 `_cancel_open_questions` 数据库入口并断言其被调用（关闭式终止必须一并失效开放问题）；authorization_changed、关闭式终止、不重建执行图断言全部保留，未删测试、未降断言、未放宽门禁。
- **R5.3 旧数据副本演练**：真实 MySQL 8.0.46 独立演练库 `work1_f6_drill_r5`，空库迁移到旧版本 b8e3adc4b04e → 构造代表性旧版本数据（18 运行，覆盖 10 项场景：正常父子等待、无法排水的旧等待运行、子中止父级联、已有取消终态事件仍等待、旧版错误迁移遗留孤儿子运行、running/queued/waiting_user 子运行各自补偿、历史已完成不变、开放问题正确关闭、每个运行终态事件恰一次、迁移重跑无新冲突无重复副作用）→ `alembic upgrade head`（f4→d4a8→e6c9）→ 逐场景断言 → downgrade→upgrade 重跑验证。10 场景 23 步全 OK；结构化报告 `.tmp/r5-drill-report.json`（记录数据库类型与版本），演练库已 DROP、临时对象已清理。
- **R5.4 门禁结项**：快速门禁 exit 0（293 passed / 0 skipped，前端 typecheck + 双构建，不读凭据不连库，`.tmp/r5-quick-gate.log`）；默认门禁 exit 0（官方脚本重建独立测试库 → 迁移 ×2 → 全量后端 658 passed / 0 skipped → 前端 typecheck + 双构建 → 应用库 CHECKSUM 前后一致，`.tmp/r5-default-gate.log`）。
- **提交清单**：1d4d094（迁移复用同键事件 + 集成回归）、4faacf8（快速门禁隔离 + 源码守卫）、本提交（文档结项）。
- **未按计划实现**：无计划外业务改动；演练脚本两处自身缺陷（事件列表比较类型、场景未置可排水问题行）当场修正后重跑，与迁移行为无关，已登记施工记录。
- **未验证清单**：真实模型、跨进程竞态、真实浏览器本轮未重跑——引用 R4 既有留存证据（R4.2/R4.3/R4.4/R4.5），不冒充新证据；默认门禁应用库不变性为门禁时点 CHECKSUM 快照口径。
- **留尾巴**：沿用 R1–R4 尾巴清单（24 个历史在线脚本、应用库走查遗留数据、制作额度内存计数、成果事件独立短事务取舍）；本轮无新增尾巴。

### F6 全链路重新验收与首版门禁（2026-11-08 完成，P10 重新验收登记通过；提交 1d0fe99）

- **① 独立测试库与数据副本**：默认门禁五步 exit 0——`skilltailor_test` 全新库校验 → `alembic upgrade head` 连续两次 → 后端全量 **578 passed / 0 skipped** → 前端 typecheck + 双构建 → work1 前后快照一致；`--quick` exit 0 且断网实测（真实数据库驱动/业务网络/项目凭据文件加载被 `quick_guard` 拦截即失败）；默认门禁在合成凭据下收集清单不含 real_model/online 显式任务。既有数据副本 `work1_f6_drill` 演练升级、回退、升级中止 **19/19 通过**（无法排水的 waiting_user 旧运行标 `upgrade_aborted` 取消、可排水运行走兼容路径、回退后新版本写入被旧代码安全忽略）。
- **② 双进程跨进程验证**（六腿 15/15，`.tmp/f6_process_drill_report.json`）：改权即时生效（停用→DB 终态→旧令牌 /me 401→重登后工具目录与客户范围即时收敛，B2 错误码 `actor_unavailable`、B3 无新模型轮、B4 model_calls 如实落库）；Worker 接管（kill -9 worker1 → 租约失效 → worker2 接管，`claimed_by` 换主、attempt 1→2）；回答与取消竞态两方向各恰一胜出（本轮 stop-won，与前轮 answer-won 互补，终态一致收敛）；完成事件去重（对账补发 `dedup_key=succeeded` 唯一约束兜底）；写工具跨 Worker 重放恢复（worker2→worker3 换主后重放 `records=1 skill_updated=1` 不重复执行）。
- **③ 真实模型**：`scripts/ci.py --real-model` **3 passed、exit 0、输出无密钥泄漏**（凭据运行时从 zcode Provider 配置注入环境变量，指纹 `1a9b576f` 与 P04 记录一致，全程不回显）。**验收偏差（已修）**：该测试文件在 F6 前从未实际执行过（历史记录为 SKIPPED），首跑暴露断言引用 `ModelCallResult` 顶层不存在的 `error_code`/`content`——修正为 `result.ok`/`result.final.*` 实际契约后通过（提交 1d0fe99）。产品端到端 **9 腿 + L6b 补验全过**（`.tmp/f6_real_e2e_report.json`，API :8010 + Worker + `work1_f6_drill` + 真实网关）：Provider 经管理台正常配置（创建→配置修订→价格修订→连接测试→切换指针）；L1 最小问答；L2 真实只读查询（订单 30 → `customer_id=27` 与容器内根查询真值一致，摘要「返回 1 条」）；L3 对话内制作技能并保存修订；L4 问题恢复多轮作答（selection 按内部值 express 作答，succeeded）；L5 共享上传（v1 上传→管理员驳回草稿→v2 复用 repository_skill_id→发布）；L6 安装已发布版本 + L6b 对话内 `run_workflow` 运行安装副本（子运行 skill_run 计数 0→1）；L7 拒答探针（越权请求零工具事件、诚实拒绝）。
- **④ 真实浏览器**：截图 8 张（`.tmp/f6b_*.png`）——对话页深色与浅色 1280（工具芯片「查询销售订单 · 返回 1 条」、答案富文本、技能运行卡片 succeeded）、响应式 900 与 390（390 导航转抽屉、对话满宽）、问题卡片（深色）、运行记录详情（深色）、**F5 门禁③补齐**：页面保存失败 → 错误横幅 + 「校验问题清单」卡片（`entry_missing@entry`，原因/修正提示与独立校验同构）。DOM 快照 4 份（`.tmp/f6b_*_snapshot.txt`）——我的技能（3/3 + 来源筛选）、技能仓库（F6共享-f6dr-4e507f-048e「1 个已发布 · 最新 v2」）、管理台模型配置（**Key 只显指纹 `1a9b576f…` 不回显本体**；价格修订 USD/百万 tokens/输入 0.001/输出 0.002）、用量费用（USD 73 次调用 · 不完整 37 ·「待确定（已观测可计部分：0.000224519）」；未知币种 10 次 ·「待确定（暂无可计金额）」——F5 两种文案口径真实页面同屏正确）。双主题切换持久化核验（`data-theme` + localStorage）。
- **⑤ 复扫与日志审计**：复扫预演 work1（0 版本）与演练库（2 版本 **0 凭据命中**）；model_calls 83 条全为 `chat`(73)/`connection_test`(10)、0 错误、无计划外调用；admin_audit_log 动作全为演练预期；密钥泄漏扫描零命中（usage_raw/run_events payload/audit detail/消息正文无 `sk-`/`Bearer` 模式，provider_revisions 全为密文 + sha256 指纹，`.tmp` 全部日志与报告无密钥模式）；越界为零（work1 无 f6dr-/f6drill-/F6- 残留，northwind 48 单只读未动）。
- **⑥ 文档与验收登记**：`docs/acceptance-report.md` 新增「F6 全链路重新验收」一节（A 矩阵逐项重验证据表，A21/A23 明确保留 P11）；`docs/current-code-review.md` F6 记录将 25+3 项逐项转为「修复且验收通过」；本计划 F6 九项清单与施工日志写盘；**P10 阶段验收登记为「通过（重新验收）」，P11 阻塞解除**。
- **留尾巴与偏差**：①真实模型测试断言契约修正（1d0fe99）属「从未运行的测试首次执行」暴露的验收前置缺陷，非产品缺陷；②IAB 原生截图表面本会话多次「surface preparation timed out」且恢复窗口不稳定，管理台与用户端列表页以完整 DOM 快照留证（像素截图覆盖对话/问题/运行详情/保存失败/双主题/三档视口），管理台关键路径本身以真实登录与页面交互完成并由快照与 L0 API 流程双重留证；③DB2Rest 演示数据实际位于 `northwind` 库（应用账号无授权，真值查询经容器内 root 只读执行，与产品走 DB2Rest 只读链路一致）；④L6b 首轮误判（提示词用错技能名致模型走 manage_workflows）作废重跑，改用安装副本真实名称 + 子运行计数断言后成立；⑤演练库、演练进程、临时转储在验收后清理，`.tmp` 脚本/截图/报告不入库；⑥`create_test_database.py` pymysql `%` 缺陷仍未修（F0 尾巴延续）。
- **补充验证（2026-11-08，用户指定第二端点 wb2api 本地网关）**：应用户指示，真实模型链路在第二个真实端点上完整重跑——本地 wb2api 网关（`http://127.0.0.1:18791/v1`，模型 ID `cn:deepseek-v4.1-flash`，支持工具调用）：`scripts/ci.py --real-model` **3 passed / exit 0 / 无密钥泄漏**（1.48s）；产品端到端九腿在全新演练库 `work1_f6_wb2api`（迁移 ×2 幂等 + 种子）上**全部通过**（`.tmp/f6_wb2api_e2e_report.json`）：管理台配置连接测试 + 切换指针 → L1 最小问答「收到」→ L2 真值对照 `customer_id=27` → L3 制作保存 → L4 问题恢复作答 → L5 驳回/复用/发布 → L6+L6b 安装副本运行 skill_run 0→1 → L7 拒答零工具事件；日志密钥泄漏扫描零命中。至此真实模型链路在两个独立供应商端点（远程 enabled 网关 + 本地 wb2api）均验证通过，A01–A03/A05/A07 相关真实模型证据不依赖单一端点。演练库与授权已于验证后删除。

### F5 计费、工具契约与用户反馈（2026-11-07 完成，默认门禁五步全过 + 用量页种子实测；提交 4515c7e）

- **问题 4 矛盾 Token 仍生成金额**：`usage_billing` 矛盾判定扩展——总数非空且无既有矛盾时，总数小于任一已知分项（输入/输出/命中/未命中/推理），或输入缺失但 hit+miss 超过总数，即整条 `total_mismatch`；`calculate_cost` 对矛盾返回已知金额与最终金额都未知（原仅「输入与输出都在」才校验总和）。仅缺字段无矛盾仍按已观测部分计价，不一概清零（守卫用例锁定）。
- **问题 5 未知费用显示下界或零**：`call_log.summarize_amounts` 组内 known 从 None 起仅累加观测行已知金额（`Fraction(0)` 是真实观测零，按 `is not None` 区分、不落确定的零），整组无任何已知金额时 known=None（未知而非零）；final 仍仅全部记录完整时形成。`UsageView.vue` 金额与汇总统一 `pendingAmountText` 文案：有已知部分「待确定（已观测可计部分：X）」、无任何已知「待确定（暂无可计金额）」、真实零才显示零。
- **问题 7 查询输出契约不一致**：`skills/contracts.py` 查询输出契约 `total_available` 允许 `["integer", "null"]`（适配器输出本就含 null，仅声明写错，CONTRACT_VERSION 不变）；空结果/未截断/截断且计数成功/截断但计数失败四种实际结果序列化后经 Draft 2020-12 全部通过正式输出 Schema，未知不补成零。
- **问题 8 保存丢失校验原因和提示**：`SkillFileRejected` 携带与 `ValidationIssue.as_dict` 同构的 issues（错误码/节点/配置路径/原因/修正提示），`infrastructure/errors.py` `error_body`/`handle_app_error` 透传 `error.issues`（既有 `app_error` 错误码与草稿不变语义保留）；页面保存（POST /api/user/skills/{id}/revisions → 400 + issues，`RightPanel.vue` 渲染问题清单）与模型工具保存（`skill_tools._error_result` 结构化回填）复用同一结构。
- **问题 14 草稿事件缺技能 ID**：`save_draft` 结果带 `skill_id`，skill_updated 成果事件随之携带同一技能标识——仅保存草稿、连续创建到保存修订、刷新事件回灌三类场景事件与成果卡片均定位正确技能。
- **问题 16 多余字段提示误报合法字段**：`workflow_validation/validation.py` `additionalProperties: False` 诊断与声明 properties 求差集只列真正未声明字段；覆盖合法非法混合（节点与 arguments 两层）、全部合法无诊断、空 properties 报任意字段、开放 schema 接受多余字段、additionalProperties 为子 Schema 时失败归因子 Schema 本身不产生字段名单。
- **实测（2026-11-07）**：新增 18 项失败先行/守卫回归（usage_billing 矛盾与汇总守卫 6、call_log 汇总 2、查询契约 1、validation 诊断 6、skill_tools 三方等价与事件标识 2、用户技能 API 保存错误 1）；后端全量 578 passed / 0 failed / 0 skipped（560 基线不回退）；`python scripts/ci.py` 默认门禁 exit 0 五步全过；前端 vue-tsc 与双构建绿。**用量页种子实测**：经真实 `record_call_result` 路径种入六行（USD 完整/真实零/全未知、CNY 部分已知/矛盾、EUR 全未知），管理员登录 /usage 逐串 DOM 断言五态——汇总卡 CNY「待确定（已观测可计部分：0.4）」、USD「待确定（已观测可计部分：0.0009）」、EUR「待确定（暂无可计金额）」；明细行矛盾→「待确定（暂无可计金额）」（usage_issues 含 total_mismatch）、全未知→「待确定（暂无可计金额）」、部分已知→「待确定（已观测可计部分：0.4）」、完整→「0.0009 USD」、真实零→「0 USD」；截图 `.tmp/f5_usage_page.png`（页内 DOM→canvas 渲染，IAB 原生截图同 F4 持续超时）。既有费用数据处理：修复后内核对 work1 存量只读扫描，model_calls 0 行——无矛盾记录、无已形成确定金额的矛盾账，复核清单不适用。门禁 5 道全过。
- **留尾巴**：矛盾推导仅覆盖「总数小于任一已知分项」与「输入缺失且 hit+miss>总数」两类可确定矛盾（其余形式未穷举，issues 机制保留扩展位）；门禁③页面保存失败后的浏览器全链路未在本阶段实跑（等价性由集成测试覆盖，F6 重验补齐）；矛盾数据「已知改未知并记录」无存量对象（work1 model_calls 为 0 行），新增矛盾行落库即已知为 NULL；验收种子/清理/扫描脚本与截图留 `.tmp` 不入库；`create_test_database.py` pymysql `%` 缺陷仍未修（F0 尾巴延续）。

### F4 用户回答、动作确认与共享意图（2026-11-07 完成，默认门禁五步全过 + 真实浏览器闭环；提交 69136d3）

- **问题 1/22/R-01 问题结构三面同构与类型化答案**：快照 `question_summary`、运行详情 `inspection._open_question`、SSE `user_question` 事件统一携带 kind/options（items 值·文案对，旧 choices 回退）/response_schema/action（`question_action_summary` 对 {name,params} 做 sha256 内容指纹）；答案接口接受受限 JSON 值（`JsonAnswerValue`），服务端按 `response_schema` 重校验（字符串 "12" 不再隐式当数字），问题行持久化、interrupt 恢复载荷与 `steps.<id>#` 引用全程保持原始类型。
- **问题 19 确认动作与共享意图**：确认问题绑定动作快照（只读查询/共享目标），确认卡片显示动作名、参数明细、内容指纹（12 位短指纹 + 全量 title），「确认执行」「拒绝」两独立动作均不预选；拒绝/取消/重复提交/失效问题全由服务端裁决；历史确认问题缺动作快照时前端只读展示、仅可拒绝或停止。`upload_skill` 工具 schema 移除模型可填的 `confirm_share` 布尔授权，执行时生成绑定完整共享快照的 confirmation 问题，用户同意后实际执行时再次校验身份、修订归属与内容哈希；拒绝返回真实「用户未共享」结果、零版本写入；确认同意恰产生一个待验证版本（pending，管理员发布独立闸门）；「我的技能」新增共享表单（页面直传 `confirm_share: true` 即用户真实意图），与 Agent 工具共用归属、内容扫描与版本规则。
- **两入口类型化作答**：新共享组件 `QuestionAnswerForm.vue` 覆盖 8 类控件（choice 显示文案提交内部值 / boolean 是·否不预选 / number·integer 整数校验 / object·array JSON 语法与顶层类型校验、非法时提交按钮禁用 / text / confirmation 卡片），对话区 `QuestionForm` 与运行记录页 `RunsView` 共用；`QuestionCard`/`ChatPanel`/`chat.ts`（`QuestionHistoryItem`）随问题结构同步。
- **升级中止**：迁移 `f4c6e8a2b1d9` 把「无开放问题行且无待执行恢复任务」的 waiting_user 旧运行取消并标记 `error.code=upgrade_aborted`、补发 run_finished(cancelled) 事件（F3 去重键口径）；可排水旧运行（有开放问题/有排队恢复任务）保留兼容路径不动。
- **DB 驱动答案机制**（本阶段引入）：langgraph resume 值按序匹配 interrupt，`update_state` 时钟重置会使恢复值错位到同批首个 interrupt——改为问题行作为唯一事实源：`await_question_answer` 先查问题行答案，无答案才 interrupt 挂起；错位值被消费后再次挂起等本题答案。该错位属 F4 之前已存在的潜在缺陷，由 F4 答案机制首次暴露并修复。
- **实测（2026-11-07）**：新增 15 项失败先行/回归（test_f4_user_answers_and_share：8 类型 HTTP 全链路 + 三面同构 + 确认同意恰一版本/拒绝零版本 + 跨用户跨运行跨修订重复确认全拒 + 历史缺文案回退 + 升级中止迁移三类行为；test_agent_repository_tools 随 schema 重设计更新）；后端全量 560 passed / 0 failed / 0 skipped（545 基线不回退）；`python scripts/ci.py` 默认门禁 exit 0 五步全过；前端 vue-tsc 绿。**真实浏览器闭环**（Chrome，截图存 `.tmp/f4_screens/`）：种子 9 节点全类型工作流，对话区依次提交 number 12.5 / integer 7 / boolean 是 / object {"a":1}（非法 JSON 提交禁用）/ 文本 / 选项「加急处理」→内部值 express，数组 [1,2] 经运行记录页第二入口提交（两入口问题结构一致）；确认卡片确认执行后运行 succeeded，输出 8 类原始类型保真，9 步各执行一次，确认执行连续双击不产生重复执行；流程中途刷新恢复问题与草稿；375×812 移动端两入口表单截图正常；共享表单提交成功「待管理员发布」（库内恰 1 条 pending）；对话内共享确认卡片（share_skill）拒绝后运行 succeeded、库零新增。六道阶段门禁全过。
- **留尾巴**：本地无真实模型凭据，浏览器闭环使用本地脚本化 OpenAI 兼容桩 LLM（HTTP 全链路真实，仅模型响应为脚本），F6 以真实模型重验；两入口同构为抽样覆盖（数组题走运行页、其余走对话区），未逐类双入口重复提交；IAB 截图表面准备持续超时，截图改用页面内 DOM→canvas 渲染；dev 库迁移曾落后需手动 `alembic upgrade head` 补齐（验收数据已全部清理、Provider 指针已恢复模板值）；`create_test_database.py` pymysql `%` 缺陷仍未修（F0 尾巴延续）。

### F3 完成事件与写工具幂等（2026-11-07 完成，默认门禁五步全过）

- **问题 6 完成事件并发补写重复**：`run_events` 增可空 `dedup_key`（迁移 `ad83c2cc837b`）+ 唯一约束 `(task_id, event_type, dedup_key)`——仅需要领域幂等的事件赋键：run_finished=终态 status、error=错误 code，空键不参与约束，普通过程事件照旧由序号唯一约束兜底。`emit_event` 增 `dedup_key` 参数：唯一冲突时回滚开新快照读取并复用已提交同键事件（不换序号重插），无键事件仍按序号冲突取下一序号各占其位。八个 run_finished 产生点全部赋键（minimal_flow / skills/agent_runner 的正常完成与取消收敛、`answers.cancel_run` 与 `conversations._cancel_locked_run` 的同事务直插、`worker.reconcile_run_finished_events` 空闲对账），正常完成与对账共用同一键（run_finished=status），`fail_run_with_error` 赋键（error=code）。迁移回填：每组（task, 类型, 终态类型）最早一条（MIN(sequence)）补键，其余历史重复保留空键与原序号不删除，重复组报告输出到迁移日志。
- **问题 13 写工具重放缺幂等**：`tool_call_results` 表（迁移 `b8e3adc4b04e`）以（run_id, call_id）唯一，存工具名、规范化参数 sha256（不存参数原文）、业务结果、完成时间；`agent/tool_idempotency.py::execute_recorded_write` 把业务副作用与记录同一事务提交，重放按记录查回——参数一致返回首次结果（不把第二次业务错误冒充首次结果）、不一致抛 `ToolCallConflict` 关闭式拒绝并记 `tool_call_conflict` 审计事件（按调用标识去重）、并发同调用由唯一约束兜底（后到方整体回滚后复用先提交方结果）。`manage_workflows`（七种写操作，额度守卫与 skill_updated 事件只在首次执行消耗/发布）、`install_skill`、`upload_skill` 三个执行器经 `record_run_id` 接入；只读操作不入记录可重复执行；run_workflow 子运行沿用既有 `(parent_task_id, parent_call_key)` 唯一键、结果信封按运行态重导出（天然幂等，不重复入表）。
- **实测（2026-11-07）**：新增 11 项回归（test_event_dedup 4：双对账者屏障并发恰一条 run_finished（旧实现两条序号 1、2 复刻）、同键去重复用、无键事件不受影响、迁移在重复副本数据上回填不删行且新重复被拒；test_tool_call_idempotency 7：真实图同批 ask_user 中断重放逐类验证删除/草稿/修订/安装/上传只执行一次（上传续传旧实现三版本→两版本、删除旧实现 not_found 冒充首次结果）、同调用换参数关闭式冲突 + 审计 + 不同调用正常执行、只读操作不入记录）；全套后端 545 passed / 0 failed / 0 skipped（534 基线不回退）；`python scripts/ci.py` 默认门禁 exit 0 五步全过（全新库重建 → 迁移 ×2 → 545 测试 → 前端 typecheck + 双构建 → 默认应用库快照一致）。
- **留尾巴**：save_draft 重放用例为修复后加固验证（旧实现同内容覆写无确定可区分观察量，失败先行证据在错误冒充类与真重复类用例）；「业务提交后、检查点保存前崩溃」按同批 interrupt 整节点重放等价覆盖，未单独伪造进程强杀；测试库重建沿用测试账号 DROP/CREATE 绕开，`create_test_database.py` 的 pymysql `%` 缺陷仍未修（F0 尾巴延续）。

### F2 问题、草稿与取消一致性（2026-11-07 完成，默认门禁五步全过）

- **问题 9 保存修订丢并发草稿**：`skills/crud.save_revision_from_draft` 进入服务即 `SELECT … FOR UPDATE` 锁定技能行（与 `save_draft` 共用 `_locked_skill` 同一把锁），读草稿、全图校验、创建修订、移动当前指针、清空草稿在同一事务一次提交；校验失败回滚，草稿原样保留。新增 `tests/integration/test_revision_draft_interleave.py`（3 项）：双事务+屏障交错（断言不变量式：并发保存的 B 或进修订或在草稿，永不丢失）、无冲突正常清草稿、坏工作流校验失败指针/草稿不动。
- **问题 2 历史已答问题阻止停止**：停止判定（`conversations/service._stop_conversation`）与取消判定（`answers.cancel_run`）只把仍开放的问题视为可取消对象——历史已答问题不再阻止停止（连续提问、等待子运行都可停）；仅当「等答案 + 开放问题已全部消失 + 已答问题刚出现」（答案已受理、恢复任务排队窗口）拒绝停止/取消，先提交者获胜。用例：第二问开放时停止成功且历史答案保留、三屏障回答/停止并发恰一方生效（6 连跑稳定）。
- **问题 10+R-03 省略拒绝分支无法编译**：`skills/runner.build_app` 确认节点存在 `on_reject` 时才挂条件边，省略时只挂同意侧固定边；拒绝在节点内抛 `SkillRunCancelled` 走统一取消收敛（原为 `reject_unhandled` 运行失败）。无分支工作流保存/编译/运行全通：同意 → succeeded + 动作步骤；拒绝 → cancelled（无输出无错误、恰一条 run_finished 事件）。
- **问题 11 问题序号与标识漂移**：技能侧删除按数据库最大序号自增的 `_next_question_seq`，序号改为 `_ask_sequence` = 检查点 path 内该节点完成次数 + 1——重放期间稳定不漂移；对话侧问题标识 `{run_id}:agent-ask:{sha256(call_id)[:12]}` 由 `make_ask_user_executor(question_id_for=…)` 写入 interrupt 载荷随检查点持久化，`ensure_question_row` 按标识查回任意状态行（接管/重放不再创建幻影 open 行），`_pending_interrupt_for_question` 按标识精确匹配（历史检查点无标识载荷退回文本匹配）。用例：技能侧答案未消费时两次直调恢复单一标识单一解决事件、对话侧崩溃接管重放恰一行已答、同文本两问标识区分且解决事件一一对应。
- **问题 12 取消收敛自锁 50 秒**：`skills/runner._finalize_cancelled` 重写——锁前读图状态（`_graph_values`），锁内同一事务把 executed_path 作为运行行属性写入、终态落库、开放问题失效；终态事件以 `event_exists` 幂等（崩溃窗口补发恰一条），父任务唤醒一次。消除「外层持运行行锁、内层另开会话更新同一行」的 innodb 自等待：运行中节点边界取消与 Worker 启动发现取消两条路径均 <15 秒（实测 skills_runner 全套 17 用例 4.41 秒，修复前两条路径各 ~50 秒锁等待超时）。
- **实测（2026-11-07）**：新增/改写 12 项回归（interleave 3 + skills_runner 5 + conversations 4）；全套后端 534 passed / 0 failed / 0 skipped（522 基线不回退）；`python scripts/ci.py` 默认门禁 exit 0 五步全过（全新库重建 → alembic×2 → 534 测试 → 前端 typecheck + 双构建 → 默认应用库快照一致）。
- **留尾巴**：同文本连续提问区分标识用例为修复后加固验证（失败先行证据在同文本+接管交错的幻影行用例）；测试库重建沿用测试账号 DROP/CREATE 等效绕开，`create_test_database.py` 的 pymysql `%` 缺陷仍未修（F0 尾巴延续）。

### F1 身份、权限与上传内容安全（2026-11-07 完成，默认门禁五步全过）

- **问题 21 授权版本未生效**：新增迁移 `e8a2c4d9f1b6`（`users.authorization_version` 整型非空默认 0），`AuthSession.authorization_version` 在登录时随用户快照落行；`_authenticate_request` 鉴权成功后比较会话内版本与当前用户版本，不一致（管理员重置授权后旧会话）一律 403 `authorization_stale` 要求重新登录。管理端改范围/重置授权的写路径递增版本并提交（`replace_customer_scope` 交由调用方提交，禁用路径内部提交）。双进程实测：Worker 循环中的运行在另一连接上被改权/禁用后，下一轮工具调用即失败。
- **问题 26 待改密会话可正常使用**：`_authenticate_request` 在鉴权后增加统一门禁——`must_reset_password=True` 的会话一律 403 `password_reset_required`（仅 `/auth/*` 的 me/password/logout 走 `sessions.authenticate` 直连，天然豁免）。59 个存量 HTTP 测试因 `create_user` 恒置待改密而需要补「已改密」建模：新增 `tests/fixtures.py::settle_password`（显式列 UPDATE 置 False），13 个测试文件接入。管理台重置流程同步验证：重置后旧会话 401（会话吊销）→ 用户改密 → 恢复。
- **问题 27 执行期身份复查缺失**：`build_agent_graph` 新增 `identity_guard` 注入（`agent/loop.py`），agent 节点在发起模型请求前、tools 节点入口与每次工具调用执行前复查；命中即置 `stop_reason=actor_unavailable` 收敛，不再发起新模型轮、不执行后续工具，已提交的动作与已完成的模型用量保留。`conversations/agent_runner.py` 以 `get_actor_scope(run.owner_user_id) is not None` 作为守卫。技能执行器复核确认已是 fail-closed（`skills/runner.py` `_execute_query` 无作用域即 `actor_unavailable`），无需改动。实现口径为「关闭式失败」而非「以最新上下文继续执行工具」，偏差已在施工日志登记。
- **问题 28 Cookie 写操作无来源检查**：用户端聚合路由挂 `APIRouter(dependencies=[Depends(enforce_mutation_origin)])`——`security.py` 已有但从未被用户端路由引用的 `enforce_mutation_origin` 落地到 8 个 Cookie 写端点。安全方法（GET/HEAD/OPTIONS）与非 Cookie（Bearer）请求不受影响；CSRF 检查先于会话守卫生效（FastAPI 路由依赖先于处理函数）。管理端路由此前已覆盖。
- **问题 18 凭据筛查只阻断上传不阻断存量**：`screening.py` 新增 `credential_findings`（凭据类 kind = `CREDENTIAL_PATTERNS` 精确名 + `JSON 敏感键` 前缀），业务数据类标记维持 P08-03 人工复核语义不阻断。落库后四处门禁：待验证版本不得发布（409）、已发布版本停止新安装与升级（`InstallRejected`/`UpgradeRejected`）、不可设为推荐（409）、已安装副本清单带 `repository_credential_risk` 提示且不静默删除。结构不变量（skills 模块不得 import repository）经 API 层组合保持：`crud.list_skills` 返回 `source_repository_version_id`，`repository.service.annotate_credential_risk` 在用户端 `/skills` 路由组合标注。新增复扫脚本 `scripts/rescan_repository_packages.py`：预演默认只读、`--apply` 合并 scan_flags（掩码摘录、去重）、撤销命中版本推荐指针、追加 `rescan_block` 审计、幂等重跑不重复审计；拒绝测试模式与 `_test` 库名、输出永不回显完整密文。对 `work1` 实际执行复扫：仓库表 0 行、0 命中，无需 apply。
- **实测（2026-11-07）**：新增回归 `test_authorization_version.py`（7 项，含跨进程改权）、`test_must_reset_gate.py`（5 项）、`test_identity_recheck.py`（3 项集成）、`test_mutation_origin_gate.py`（4 项）、`test_repository_scan_gating.py`（7 项）、`test_rescan_script.py`（4 项子进程）、`test_screening_json.py`（10 项单元）、`test_agent_loop.py` 增 4 项守卫单元——共 44 项新增/改写。全套后端 522 passed / 0 failed / 0 skipped；`python scripts/ci.py` 默认门禁 exit 0 五步全过（全新库校验 → alembic×2 → 478 收敛 + 新增测试 → 前端 typecheck + 双构建 → 默认应用库快照一致）。
- **留尾巴**：`scripts/create_test_database.py` 的 pymysql `%` 格式化缺陷（含 `%` 的口令在 `CREATE USER` 通配符处炸裂）——本轮以宿主侧独立脚本绕过完成建库，脚本本体未修；复扫对 `work1` 为零命中（共享仓库为空），apply 路径只有测试库证据。

### F0 测试隔离与门禁可信（2026-11-07 完成，默认门禁于真实 MySQL 五步全过）

- **测试目录即分类**：`backend/tests/unit`（离线）、`integration`（显式独立库）、`online`（HTTP 烟测/在线数据库探针）、`real_model`（真实模型）物理分目录；`tests/conftest.py` 只按目录声明 marker，未声明分类的新测试拒绝收集，不再扫描源码子串。快速模式只收集 `tests/unit`；默认模式只收集 `unit + integration`；`online` / `real_model` 只能由 `scripts/ci.py --online` / `--real-model` 显式选择。
- **独立测试库强制**：新增 `app/infrastructure/testing.py`。集成测试、检查点和 Alembic 在 `SKILLTAILOR_TEST_MODE=1` 下只读 `TEST_MYSQL_*` / `TEST_CHECKPOINT_MYSQL_DATABASE`，必须与显式确认值一致、库名以 `_test` 结尾、专用测试账号；缺失或指向 `work1` 时在任何连接、迁移或写入前失败。`scripts/create_test_database.py` 用显式管理员环境变量创建 `skilltailor_test` 与仅授权该库的 `skilltailor_test` 账号。
- **默认应用库保护**：`scripts/app_db_snapshot.py` 只认显式 `APP_DB_SNAPSHOT_URL`，输出表清单与 `CHECKSUM TABLE`；默认门禁在测试前后各拍一次并强制一致，不一致判失败，缺连接判“未完成”。
- **快速模式外部访问保护**：`tests/quick_guard.py` 以审计钩子拦截项目 `.env*` 读取与业务 socket 连接（放行标准库 asyncio 唤醒 socketpair）；`scripts/ci.py --quick` 强制启用。
- **清理语句收敛**：新增 `tests/fixtures.py` 按本用例用户/作者清理技能、修订、文件、共享版本、安装与推荐指针；至少 14 个原先无过滤整表清理的测试改为按范围清理；`tests/unit/test_cleanup_guard.py` 用 AST 静态禁止新的无过滤 `delete()` / `update()`。
- **结构化门禁汇总**：`scripts/pytest_result_plugin.py` 逐用例记录 outcome；`scripts/ci.py` 按通过/失败/跳过汇总，任何跳过或必需环境缺失返回 exit 2“未完成”，零退出码或文本匹配不再作为通过依据。在线服务不可达记环境缺失；已响应但 5xx 直接失败（`test_online_http_smoke.py`，文件名不再称 browser，明确只是 HTTP 烟测）。
- **实测（2026-11-07）**：`python scripts/ci.py --quick` = 后端离线 196 passed + 4 workspace typecheck + 双前端 build，exit 0；`--real-model` 缺凭据 = 1 passed + 2 skipped，exit 2；`--online` 服务未运行 = 4 skipped，exit 2；默认门禁缺独立库 = 前置检查明确“未完成”，exit 2。集成目录可无库收集 282 项。清理守卫初版把 `dict.update` / `hashlib digest.update` / `httpx client.delete` 误报为表级写（19 处全是此类），已收敛为只匹配 `Model.__table__.delete()/update()` 与 sqlalchemy 导入的 `delete()/update()` 两种写法，并用含真实违规的探针文件验证能命中探针两行后移除探针。
- **默认门禁实测（2026-11-07，`mysql-3306` 容器 + `skilltailor-db2rest` 演示网关）**：独立库 `skilltailor_test` 与同名专用账号（仅该库全权，跨库仅 USAGE，门禁 SHOW GRANTS 检查通过）、快照账号仅持 `work1.*` SELECT。`python scripts/ci.py` 默认门禁 exit 0 五步全过：全新库校验（无业务表残留）→ `alembic upgrade head` 连续两次成功（迁移幂等）→ 478 passed / 0 skipped（196 单元 + 282 集成，结构化结果逐用例核对）→ 前端 typecheck + 双前端 build → 默认应用库前后快照表清单与 CHECKSUM 一致。首轮快照即抓到测试向 work1 写入 4 张 checkpoint 表的真实泄漏：`test_checkpointer_roundtrip` 经 `.env` 连到应用库，已改走 `TEST_*` 显式连接；另 24 个同样读 `.env` 的历史验证脚本迁入 `tests/online/stage-verification/`，`tests/integration/` 只剩 `test_*.py`。
- **全量集成三轮收敛（478 通过 0 失败 0 错误，库零残留）**：首轮 32 失败/96 错误的根因链——夹具收尾异常（`Query.scalars` 误用或 FK 1451）→ 会话带未提交事务外泄 → 空表 supremum 间隙锁 → 后续插入整片 1205 锁风暴。三层修复：①`tests/fixtures.py` 清理助手补齐外键闭环（`skill_revisions.created_by` 按创建者兜底删除；无共享技能分支不再跳过个人技能清理）；②conftest 每用例 hookwrapper 清扫——引擎回收、同账号连接强杀（KILL）、非终态任务清除（防跨用例抢先认领）、孤儿运行清除（`runs.owner_user_id` 无外键，漏删不报错）；③`cleanup_runs` 统一运行链清理并修正 REPEATABLE READ 快照陷阱（`create_user` 末尾 `refresh` 使夹具会话快照停在 setup 时刻，用例体在其它连接提交的行对清理不可见——清理入口统一先 `rollback`，且必须先于其它手动删除调用）。共享技能名全局唯一后，13 处字面量改名断言同步收敛到夹具生成的唯一名。
- **留尾巴**：`tests/online/stage-verification/` 的 24 个历史验证脚本待改造为在线门禁条目；个别夹具收尾仍可能先抛错再关连接（由 conftest 清扫兜底）；测试模式 MASTER_KEY 为固定合成值（32 字节、非任何真实凭据）。

### P10-09 CI 检查（2026-11-06 完成，门禁分三档、显式任务缺凭据只跳过不算通过；结论已被 F0 复核推翻）

- **门禁分档（新增 `scripts/Ci.ps1`）**：默认门禁 = 后端全量 `pytest`（含真实 MySQL 集成）+ `alembic upgrade head` 幂等 + 前端 `typecheck`（4 workspace）与 `build`（两应用）；`-Quick` = 只跑不连库的单元测试（189 项）+ 前端两项，供没有数据库的环境验证逻辑；`-WithBrowser` 与 `-RealModel` 为**显式任务**，不属于默认门禁。
- **真实 MySQL 是默认门禁的硬前置**：脚本先做 `SELECT 1` 探活，不通直接 `exit 2` 并提示「P10-09 要求真实 MySQL 集成，可用 `-Quick` 只跑无库部分」——不会因为库不可用就悄悄降级成单元测试然后报绿。
- **后端分组（新增 `backend/tests/conftest.py`）**：按模块源码是否引用 `get_session_factory` / `create_app(` / `session_scope` 自动打 `integration` 标记（不要求 36 个模块各写一行 `pytestmark`，新增同类测试自动归类；判定刻意保守，宁可多标也不把连库用例漏进快速门禁）。实测分组 281 集成 / 189 单元 = 470。`pyproject.toml` 注册 `integration` / `browser` / `real_model` 三个 marker。
- **真实模型显式任务（新增 `tests/test_real_model_task.py`）**：凭据只认环境变量 `REAL_MODEL_BASE_URL` / `REAL_MODEL_API_KEY` / `REAL_MODEL_NAME`，**不读库里的 Provider 配置**（存着的 Key 不该被当成可随意取用的测试资源）、不读仓库文件、不回显。缺凭据时 `pytest.mark.skipif` 跳过并写明缺哪几项；另有一条「错误 Key 必须失败且错误信息不回显 Key」的正向约束。实测缺凭据：`1 passed, 2 skipped`，跳过原因完整打印。
- **浏览器层显式任务（新增 `tests/test_browser_gate.py`）**：验证两个前端 SPA 入口可取（`<div id="app">` 与 `/src/main.ts`）、JS/CSS 资源 200、`/api/health/live` 与 `/api/limits` 可用、未登录访问受保护接口必须是 401/403 而非 5xx。未运行时 `pytest.skip` 并写明是哪个服务。**刻意不引入 Playwright**：一次 CI 变成浏览器下载几百 MB 不值得，真实交互已由 P10-05~07 的浏览器实录覆盖，发布前仍需人工/显式浏览器任务。
- **「跳过」不等于「通过」在脚本层被强制**：`-RealModel` 时若 pytest 退出码为 0 但输出含 `skipped`，记为 `[SKIP] real model task (credentials missing - NOT a pass)` 并追加一行醒目提示「存在跳过项，跳过不等于通过；发布验收须实际执行显式任务」，而不是混进 `[PASS]`。
- 实测：①`-Quick` 全绿（189 passed + typecheck + build），exit 0；②`-Quick -RealModel` 时真实模型两项 `SKIPPED` 并带原因，汇总区分 `[PASS]` 与 `[SKIP]`，exit 0；③`-WithBrowser` 完整默认门禁 **475 passed, 2 skipped**（后端）+ 迁移幂等 + typecheck + build + 浏览器层 4 passed，exit 0。
- 诚实记录：①脚本首版用单引号包 `Invoke-Step` 名称且名称内含括号，Windows PowerShell 5.1 解析报 `Missing argument in parameter list`；改双引号并以 UTF-8 BOM 保存后正常（含括号的字符串在 PowerShell 的 `Invoke-Step` 位置参数里必须避免裸单引号歧义）。②用 `| Select-String` 包装调用时观察到的 exit=1 是管道吞掉了 `$LASTEXITCODE`，直接调用为 exit 0——不是脚本缺陷，属调用方式差异。③全量测试再次清空 `repository_*`（既有夹具行为），已按外键顺序从 `.tmp/p1008_domain_backup.pkl` 恢复 1 技能 / 2 版本 / 4 文件，推荐指针回 v2。④库中另有 11 个历史阶段遗留的临时 Provider（`dbg-*` / `t-p503dbg-*` / `t-p610-*`，均无真实调用或仅 2 次测试调用），不属本轮产物，未擅自删除，登记备查。

### P10-08 上限配置记录与保留清理策略（2026-11-06 完成，修掉一处死配置）

- 盘点结论（先查现状）：六类上限此前散落在各模块常量里——包大小在 `skills/storage`、轮次与工具次数在 `agent/loop` 与 `agent/skill_tools`、事件批量在 `conversations/events`、查询在 `tools/data_catalog`；`Settings.query_max_limit` / `query_timeout_seconds` 定义了却**全应用无人读取**，属于「看着可配、实际不可配」。清理策略完全没有实现，`run_events` 与旧修订只增不减。
- **集中声明（新增 `backend/app/infrastructure/limits.py`）**：六类上限（包大小 / 查询量 / 模型轮次 / 工具次数 / 超时 / 事件窗口）共 28 项，每项带键、值、单位、说明与来源（`default` / `env` / `default(invalid)`）。`load_limits()` 每次现读环境变量而不缓存——只有十几次 `getenv`，相对一次模型调用可忽略，换来改配置后下一次调用即生效。非法值（非数字、≤0）一律回退默认并在来源上标注，不静默生效。
- **执行侧接同一来源**：`storage.MAX_TOTAL_BYTES/MAX_TOTAL_FILES/MAX_REFERENCE_FILES/FILE_MAX_BYTES/REFERENCE_MAX_BYTES`、`AgentLimits` 三项默认值、`skill_tools` 制作配额、`events.BATCH_LIMIT/HEARTBEAT_SECONDS/POLL_INTERVAL_SECONDS` 全部改为从 `load_limits()` 取值，默认值不变。`test_executing_modules_read_the_same_source` 逐项比对，锁死「记录的值 ≠ 执行的值」这类漂移。
- **修掉死配置**：`QUERY_MAX_LIMIT` 现在与资源目录 `max_limit` 取更严者（`translate_query` 实测 limit=5000 → 生效 5、探测位 6）；`QUERY_TIMEOUT_SECONDS` 与资源预算、适配层硬上限三者取最小，且超时错误提示里的预算数字改用同一 `budget_ms`（原先提示写资源值、实际按更小值超时）。
- **配置出口**：`GET /api/limits` 返回 28 项实际生效值与来源（无鉴权，与 health 同类只读元信息；实测响应不含 apikey/password/secret/token 任何字段）；`.env.example` 登记 8 个可覆盖项与默认值；契约文档 `docs/contracts/runtime.md` 新增第 8 节「运行上限与保留」，含完整取值表。
- **清理策略（新增 `backend/app/modules/retention.py`）**，两段各自可干跑、默认 `dry_run=True`：
  - 事件：只删**终态**且已结束超过 `EVENT_RETENTION_DAYS`（30 天）的运行所产生的事件；进行中/等待中的运行事件一律保留（流仍需从事件表补发）。运行行、步骤、问题、消息与 `model_calls` 不删——账目与历史结论必须留存。
  - 修订：每技能保留最近 `RETENTION_KEEP_REVISIONS`（20）个，更旧的删除（`skill_files` 随外键级联）。**仍被运行（`runs.skill_revision_id`）、当前指针（`skills.current_revision_id`）或共享版本来源（`repository_versions.source_revision_id`）引用的修订永不删除**，实际保留数因此可能大于 N，报告把这类计入 `protected`。
  - 两者都返回 `considered / deleted / protected` 计数；命令入口 `python -m app.retention_entry`（默认干跑，`--apply` 才删，另有 `--events-only` / `--revisions-only` / `--retention-days` / `--keep`），已实测帮助与干跑输出。
- **测试（新增 `tests/test_limits_and_retention.py`，11 项）**：六类类别齐全、执行侧与快照同源、`QUERY_MAX_LIMIT` 真实收窄 limit、环境变量覆盖进 `overridden`、非法值回退并标记、`/api/limits` 无敏感字段、被运行引用的旧修订受保护（`deleted=0, protected=1`）、当前指针受保护、无引用旧修订确实被删（反向确认不是「什么都不删」）、超窗事件只删终态运行（`deleted=1, protected=1`，`running` 事件留存）、三个入口 `dry_run` 默认各为 True。
- 检查：全量 `pytest` **470 passed**（较 P10-07 的 448 增加 22）；受影响模块定向回归 54 + 52 passed；`/api/limits` 实测返回 28 项且 `overridden` 为空；带 `QUERY_MAX_LIMIT=5` 等四个变量的进程内验证生效 limit=5、`AgentLimits.max_tool_calls=4`、事件批量不变。开发库清理干跑 `considered=0`（数据都在窗口内且未超保留数，符合预期）。
- 诚实记录：①跑测试前停了两个 Worker 实例（发现同时存在两份 `app.worker_entry`，其中一个为重复启动），测试后已重启单个。②按既有硬规则先备份技能/运行域 17 张表（`.tmp/p1008_domain_backup.pkl`），全量测试确实清空了 `repository_*`（该夹具组无过滤清空，属 P10-01 已登记行为），已按外键顺序（先剥离 `recommended_version_id` 指针 → 插技能 → 插版本/文件 → 回填指针）完整恢复 1 技能 / 2 版本 / 4 文件，与备份逐表数量一致。③测试首次失败暴露的是**测试假设错误**而非实现缺陷：`rev2` 是当前指针、`rev1` 被运行引用，二者都受保护，所以 `deleted=0` 才是正确行为——据此改写为「被引用即保留」+「无引用确实会删」两条断言。

### P10-07 长内容与异常态（2026-11-06 完成，修复五处真实缺陷）

- 构造方式：单个临时用户（客户范围 1/3/4/27）+ 临时 Provider（真实网关、运行期注入 Key）+ 一个「无数据用户」专门看空列表；八项全部在真实浏览器（IAB）逐项构造量测，临时对象与不可达修订用完即删、指针回模板三件套。
- **长回答**：真实模型一次生成约 1000 字说明 → 正文 2164 字符 / 6 个二级标题，逐段渲染正常；流式期间自动跟随到底部，回复完成后文档级横向溢出 0。
- **长表格**：orders / order_details 真实查询 → 1 个表、6 列、2 行；`**` 与 `|---` 原文残留 0（Markdown 解析正确）；窄屏交 `.ui-table-scroll` 局部横滚。
- **超长技能名**：用 `storage.create_skill` 建 190 字符名（**全是无断点字符**，最坏情况）。列表与技能选择器原已省略号 + `title`；**详情页原先把名字撑到 2551px 被容器裁掉**（缺陷 1）；工作区标题修复后 367 可见 / 2041 内容 / 省略号 + 完整 `title`。
- **空列表**：无数据用户逐页打开 → 对话「还没有对话，点击上方新建」、技能「还没有个人技能，在对话中让助手制作一个」（计数 0/0）、运行「还没有技能运行——在对话中运行技能或在技能页发起试运行」、仓库搜索无匹配「没有匹配的共享技能」（搜索中先显示「搜索中…」）。四页文档级溢出 0。技能页另用搜索词造了「有数据但筛选为空」的第二形态（计数 0/2）。
- **全部失败状态（双路径）**：① 建「必然失败」技能（筛选未登记字段），页面试运行 → 运行列表「失败」徽章、详情「失败」+ 失败步骤行 + 错误块（`query_invalid` / 「字段 'definitely_not_a_field' 不在资源目录中」）；390 下步骤表内容 931 在 340 容器内局部横滚、错误 JSON 自动折行。② 临时把指针切到不可达端点（后删该修订）制造对话级失败 → 过程行收起为「执行失败」，展开后见缺陷 2。
- **输入法**：合成 `compositionstart → input(isComposing) → keydown(Enter, isComposing) → compositionend`，组合期间按 Enter 不发送（气泡数不变、输入保留），上屏后才可发送；实现见 `Composer.vue` 的 `event.isComposing` 守卫。
- **滚动保持**：会话滚到 300 → 打开右侧工作区（326，布局变化自动跟随）→ 关闭后精确回 300，容器未被重建。
- **重复提交**：首条消息连点发送 3 次 → 只落 1 条用户消息 + 1 个运行 + 1 条助手回复，首击后发送按钮立即禁用并出现停止按钮，无 409 红字（修复前见缺陷 3）。
- **缺陷 1｜详情页长名撑破容器**（技能/运行/仓库三处同构）：`h1` 是 flex 项且未限制宽度，190 个无断点字符使 min-content 宽 2551px，超出部分被裁且无法滚动看到。改 `max-width:100%` + `min-width:0` + `overflow-wrap:anywhere`（`anywhere` 参与 min-content 计算，`break-word` 不参与）。修复后 1280 下 864 宽折 3 行、390 下 366 宽折 8 行，容器 `scrollWidth` 回到可见宽；同时补上 `title`（缺陷 5）。
- **缺陷 2｜失败原因只显示技术码**：`error` 事件的 `code` 与 `detail` 里只有前者被渲染，用户看到 `worker_job_failed` 不知该做什么（与 ui-design 第 100 行「失败动作、可理解的原因」相反）。但 worker 写入的 `detail` 是 `str(exc)`，形如 `ModelEntryError('…')`，直接显示又会把 Python 类名甩给用户。新增 `humanReason()`：剥掉 `XxxError('…')` 外壳只留引号内原因，认不出的形态原样返回（不改写后端给的业务原因），原始 code 移入 `title`。实测呈现「该配置修订未保存 API Key，无法发起模型调用」。
- **缺陷 3｜连点发送产生 409 误报**：`sending` 标记原在「新对话首条消息先建会话」的 `await` 之后才置位，连点三次都穿过 `idle` 守卫，后两次被后端会话串行驳回（409），把「当前对话任务仍在进行中」显示在**已经发出**的消息下方。改为任何 `await` 之前置位，并把整段包进同一个 `try/finally`——否则新建会话失败的两条 `return false` 会让发送按钮永久禁用（本轮自引入、当场发现并修掉）。复测：连点 3 次仍只 1 条消息 1 运行、无红字。
- **缺陷 4｜工作区标题恒为「技能」占位**：技能页「使用/对话修改」引用一个**已有**技能时，既不产生 `skill_updated` 成果事件、也没有摘要可读，`artifactName` 两个来源都落空。新增会话级 `skillNames`（预选与发送时记录名称）作为标题最后一级兜底；并让预选即选中该技能，使发送前工作区就显示对应流程，而不是「暂无技能成果」空白。
- 检查：`npm run typecheck`（4 workspace）、`npm run build`（两应用）通过；验收对象清理残留 0（含父子运行 `waiting_on_run_id` 互指的 FK 处理）、Provider 指针保持模板三件套。截图：`docs/screenshots/p10-07-longname-mobile.png`、`p10-07-chat-failure.png`、`p10-07-empty-skills.png`。

### P10-06 响应式断点（2026-11-06 完成，A22 转通过）

- **断点单一来源（新增 packages/ui/src/viewport.ts）**：`useViewport()` 四档 `wide≥1280 / desktop 1024–1279 / tablet 768–1023 / mobile<768`，同时给出 `isWide/isDesktop/isTablet/isMobile/isNarrow`。全应用共享一个 `resize` 监听（不是每个组件各建 `matchMedia`），避免多点状态漂移。**踩坑修复**：初版用 rAF 节流写宽度，后台/非渲染标签页里 rAF 被暂停，断点永远停在初始值（实测 1280 下仍按 narrow 渲染、列表被藏起）；改为回调里直接写 `width.value`（resize 本身低频，Vue 会合并渲染）。
- **共享样式（packages/ui/src/styles/theme.css）**：新增 `.ui-table-scroll`（`overflow-x:auto` + `-webkit-overflow-scrolling:touch` + `overscroll-behavior-x:contain`）与 `--touch-target: 44px` 令牌，两端表格与触控目标统一走这两个约定。
- **用户端 /chat 四档**：≥1280 四区共存；1024–1279 打开右侧时自动收起分类列表（对话至少保留 400px）；<1024 列表与图标导航转左侧抽屉（遮罩、Esc 关闭）；<768 导航随抽屉滑出、右侧工作区转全宽覆盖视图。自动收起记「意图」——断点/开右侧触发的收起在空间恢复时还原，用户手动收起的不还原。七档实测：1280 与 1024 为 56/240/984 与 56/240/728；900 与 768 列表收起且有「展开列表」入口；700 与 390 导航滑出（x=-56）、对话满宽（x=0，w=700/390）；回 1280 列表自动还原 240px。各档文档级横向溢出 0。
- **抽屉与覆盖视图实测（390）**：抽屉 286px、x=56，遮罩 `rgba(0,0,0,.32)`；Esc 与遮罩点击都关闭并把焦点交回「展开列表」。**踩坑修复两处**：（a）原用 `<Transition>` 包裹 `CategoryPanel` + `v-show`，leave 过渡未完成导致元素仍 `display:flex` 关不掉——移除 Transition，可见性交给 `v-show`；（b）`closeList()/closeWorkspace()` 同步改状态后立刻 `focus()`，此时 `v-if` 的入口按钮尚未创建（ref 为 null），改为 `nextTick` 后聚焦。覆盖视图 x=0/w=390、对话 `display:none`、缩放条隐藏；关闭前把会话滚到 900，覆盖期间容器未被重建，关闭后 `scrollTop=900` 精确回位，焦点回「工作区」。
- **管理台导航抽屉 + 表格局部滚动**：<1024 顶部出现 44×44 汉堡、导航转 260px 抽屉（`aria-expanded` 同步、跳页自动收起、遮罩点击关闭）；≥1024 导航常驻、无汉堡。五页在 390 下文档级横向溢出均为 0，宽表交 `.ui-table-scroll` 局部横滚（users 1021px/容器 370 → 滚 651；usage 980 → 651；audit 720/355 → 365；repository 860 → 516；providers 最小宽 780）。
- **用户端主从三页（skills/repository/runs）**：<1024 转「列表 / 详情」单栏——无选中时列表占满、选中后详情占满并带「列表」返回条，抽屉模式配遮罩与 Esc；<768 图标导航也转抽屉（列表头 44×44 汉堡入口，Esc 后焦点归位），不再静态占掉 56px（此前 390 下列表宽 390 从 x=56 起、右缘 446 被裁切，详情只剩 334px）。
- **窄屏表格修复**：版本表/用户表/审计表等只给 `th` 或不给 `nowrap`，390 下「文件大小」「上传用户」「2026/…」被压成逐字符竖排。给数据表 `th/td` 补 `white-space: nowrap`，审计的动作/对象/原因与运行步骤的摘要列保留折行；修复后版本表 504px 在 340 容器内局部滚 164、用户表 1021 在 370 容器内滚 651，表头与日期均单行。
- 检查：`npm run typecheck`（4 个 workspace）、`npm run build`（两应用）通过；两端验收对象清理残留 0，Provider 指针保持模板三联（`…ds0000000001` / `…ds00000000c1` / `…ds00000000p1`）；源码提交 7daa4c3。

### P10-05 效果图对照与浅色/深色主题（2026-11-05 完成）

- 对照口径：两张定稿效果图（`docs/assets/ui-chat.png` 1440×796、`ui-skill-builder.png` 1440×841）逐区取色（自写 PNG 解码脚本采样像素，不依赖外部工具）+ `getBoundingClientRect` 多指标量测，吸取 A22 首轮 `scrollWidth` 假通过教训。
- **主题令牌（新增 packages/ui/src/styles/theme.css）**：两套调色板同一结构。浅色取效果图实测值——导航 `#191B1F`、列表 `#232529`、列表选中 `#363940`、主区 `#FFFFFF`、右侧工作区 `#F8F9FB`、边框 `#E6E8EC`、强调 `#1668DC`、主按钮 `#252A33`、用户气泡 `#F0F2F5`、等待胶囊 `#FBF3D9/#8C6D1F`、成功点 `#34A853`；深色同结构整体加深（导航 `#101114` → 主区 `#17181C` → 卡片 `#232529`），`color-scheme` 跟随使表单控件/滚动条由 UA 按主题渲染。两套令牌名 parity 由脚本校验（62/62 一致）。
- **主题切换（新增 packages/ui/src/theme.ts）**：`data-theme` 挂 `<html>`，解析顺序「已保存偏好 → 系统 prefers-color-scheme → 浅色」；`localStorage` 不可用（隐私模式）时退回系统偏好并在本次会话生效。入口放在图标导航账户弹层（不改变已确认的四区结构），两个前端 `main.ts` 均 `initTheme()` 早于挂载，admin-web 经共享包零成本获得同一主题能力。
- **颜色字面量清零**：脚本按「CSS 属性 + 语义」映射 711 处（颜色 → `var(--token)`），覆盖 user-web 14 个组件/视图 + admin-web 10 个 + packages/ui 5 个；仍用字面量的文件为 0（`grep` 复核）。分类列表在两套主题下都保持深底（效果图如此），其专用令牌单列（`--list-*`）。
- **发现并修复：过程行没有工具动作（本轮实跑确认）**——效果图过程行是「查询订单 · 返回 1 条」，实现里对话运行只发 `run_started`/`run_finished`（`tool_started`/`tool_completed` 只由技能子运行发），展开过程组是空的。修复：`agent_runner._with_tool_events` 在查询/校验/制作/仓库三工具调用前后各发一条事件（业务名 + 入参摘要 + 结果摘要，如「查询销售订单 · 返回 1 条」「校验通过」「2 个问题」），按 `(run, call_id)` 查重保证崩溃重放不产生重复过程行；`ask_user`（由 `user_question` 表达）与 `run_workflow`（由 `_emit_child_started` 发布关联子运行事件）不包装以避重复。前端 `ProcessGroup` 兼容新旧载荷键（`tool`/`tool_name`），单次调用终态摘要直接用业务行，多次调用收为「N 次工具调用 · 已完成」。
- **问题卡片按效果图重排**：白卡 12px 圆角（原为黄色底框）、问题文本左 + 右上「等待你回答」黄色胶囊（原在左上）、选项横向平铺且不预选（原纵向卡片按钮）、左下蓝色「取消运行」链接 + 右下深色「提交并继续」（原只有单个提交按钮，文案「提交回答」）。取消走既有 `stopConversation`（服务端裁决，问题随之失效）。
- **右侧工作区头部按效果图重排**：48px 栏左侧「技能工作区」+ 右侧关闭 ✕（原为技能名 + 右箭头）、下方独立标题区「技能名 / 个人修订 N · 仅自己可见」，替代原先「技能名 + 状态胶囊」一行。
- **新增 Markdown 正文渲染（MarkdownContent.vue）**：效果图正文是富文本，原实现按纯文本显示 `**`/`##`/`|---`。自写块级 + 行内解析器（标题/段落/列表/管道表格/围栏代码/引用/分隔线 + 粗体/行内代码/斜体/链接），**不使用 v-html**——模型输出按文本插值渲染，天然无注入面；链接仅放行 `http(s)`。实测订单 30 对话：表格 1 个（表头「商品 ID/数量/单价/折扣/小计」、2 行）、标题 1 个、粗体 7 处，`**`/`|---` 原文 0 处。
- **全局 CSS 重置（本轮实测发现）**：`body` 默认 8px 外边距让四区整体内缩（实测导航 x=8），与效果图贴边布局不符；补 `margin:0` + `box-sizing:border-box` + 基础字体栈。重置后 1440 宽实测：导航 x=0 w=56、列表 x=56 w=240、主区 x=296 w=984、无横向溢出（`scrollWidth-clientWidth=0`）。
- 检查：`npm run typecheck`、`npm run build`（两应用）通过；浅/深主题切换在真实浏览器双向验证（导航/列表/主区/气泡/表格边框/代码底色逐项取计算值，浅色与效果图实测值一致、深色无未跟随元素）；后端新增 3 项过程事件回归 + 相关模块 64 passed。
- 诚实记录：①首轮回归出现 3 项失败，定位为本机后台 Worker 抢走了测试任务（任务 `claimed_by` 为常驻 worker 而非测试 worker）——停 Worker 后重跑 64 passed，非代码缺陷；这也再次确认「跑 pytest 前必须停 Worker」的既有约束。②`test_repository_upgrade` 等含仓库夹具的模块本轮未运行，技能域表备份文件保留（`.tmp/p1005_skill_backup.pkl`）。③截图接口在本轮后段多次 `surface preparation timed out`，故浅/深核对以 DOM 计算值 + 一次成功截图（1440×820 浅色）为证据，未强补截图。

### P10-04 版本与价格变更影响面复核（2026-11-05 完成，pinned 持久化缺陷修复 02e32c5）

- 影响面盘点（先查现状）：①个人技能修订——既有覆盖完整（执行中改修订/删技能不波及已启动运行，test_skills_runner 快照锁定组）；②仓库升级——test_upgrade_semantics 只断言运行创建即固化的快照字段，**旧运行从未在升级后真正执行**（缺口）；③Provider 切换——计量层 pinned 继承有覆盖（test_chat_runner），但对话运行「等待中切指针→恢复续跑」无在途用例（缺口）；④价格变更——「切换后旧运行续跑轮次不回落新价格、新任务取新价」无直接回归（缺口）。
- **发现并修复真实缺陷（提交 02e32c5）**：`make_metered_chat` 的 pinned 只存闭包内存（docstring 本就要求「调用方应把返回的 pinned 随任务持久化」，对话执行器从未落实）——回答恢复（execute_conversation_resume_job）与崩溃接管（子运行唤醒同理）重建工厂时 pinned=None，下一轮调用 `pin_current_config` 重新解析**当前指针**：等待期间管理员切换指针会中途更换在途任务的模型与价格，违反 A12「旧任务用快照」。红测实锤：运行首轮 ask_user 停泊 → 切新配置修订+新价格 → 恢复作答，第二轮 model_calls 实落**新修订 ID**（期望旧修订）。
- 修复设计：`runs.model_pinned` JSON 列（迁移 c5e8b1f7a3d2，存量行 NULL 首段补固定）；`_ensure_run_pinned`（首段固定随 status=running 同事务提交，提交前崩溃一并回滚无半固定态；恢复/接管/唤醒三处构建前幂等调用）；`_default_chat_factory` 读 run.model_pinned 重建 PinnedModelConfig 注入 make_metered_chat（注入式测试工厂签名不变）。修订已删除时沿用 build_entry 既有 fail-closed（明确失败不自动切换）。
- 新回归：`test_resume_keeps_pinned_model_across_pointer_switch`（真实默认工厂 + MockTransport：旧运行两轮全留启动时修订与价格、新任务取新指针值——红转绿）；`test_upgrade_mid_run_old_run_completes_on_old_version`（v1 受理运行在升级 v1→v2 后才被 Worker 领取，输出 v1 标记/哈希/修订指向不漂移，新运行 v2 语义；工作流输出内嵌版本标记使语义可区分）。
- 夹具修复：test_repository_upgrade 首次真实执行技能运行暴露 teardown 漏清 run_steps（FK 1451 连锁致后续 4 项 setup 失败）——补 run_events/run_steps/user_questions 先清；安装者补客户 27 授权（订单锚点查询需要）。
- 检查：受影响模块回归 **86 passed**（test_conversations 29 / test_conversations_read_api+test_chat_runner+test_model_entry_pinning 24 / test_repository_upgrade 4 / test_skills_parent_child+test_skills_runner 20 / test_agent_repository_tools+test_worker 9）；`alembic upgrade head` 应用 c5e8b1f7a3d2 幂等通过。
- 诚实记录：跑 test_repository_upgrade 前未再备份技能域表，模块夹具无过滤清空 repository_*（即 P10-01 已登记的已知夹具行为，非新缺陷）致 P09 演示仓库行再被清空——已从 p1001_repo_backup.pkl 当场完整恢复（1 技能/2 版本/4 文件 + 推荐 v2 指针），并手工清掉连锁失败产生的 18 个 t-p809 残留用户与其运行。教训重申并扩大口径：**凡运行含仓库/技能夹具的模块（非仅全量 pytest）都要先备份技能域表**。Provider 指针本轮终态恢复模板三联。

### P10-03 答案与权限并发复核（2026-11-05 完成，四项 HTTP 层回归补齐 f79bee5）

- 覆盖盘点（先查现状再补缺口）：重复答案幂等（幂等键 resume:{qid}、任务不重复）、冲突答案（先后提交 AnswerConflict）、回答与取消竞态（双线程 + Barrier + 真实行锁，accept/cancel 恰一生效三分支）、停用撤销会话与恢复需重登——服务层自 P02/P03 起已有直接覆盖；缺口为 HTTP 层跨用户响应、真并发冲突答案、回答/停止 HTTP 竞态、停用期间改权恢复后的权限复核四项，本轮补齐（`tests/test_conversations_read_api.py` P10-03 节）。
- 跨用户响应（A08）：B 对 A 的问题提交答案 → 400 answer_rejected（与停止端点一致的写路径归属拒绝，不泄露细节）；问题保持 open、零恢复任务（拒绝即无副作用）；本人作答不受影响。
- 并发冲突答案（A08）：独立 TestClient×2 + Barrier 同时提交不同答案 → 行锁串行化恰一 200 accepted / 一 409 answer_conflict；胜出答案唯一落库、conversation_resume 任务恰一、运行推进恰一次到 succeeded。
- 回答与停止并发（A09）：同一 waiting_user 运行双线程竞态 → 恰一 200：回答胜出时停止 400 stop_rejected、运行按答案 succeeded；停止胜出时回答 400 answer_rejected、运行 cancelled——两分支终态一致收敛，无僵尸状态。
- 停用改权恢复（A13）：停用即撤会话（进行中问题作答 401 session_revoked）；停用期间管理员整体替换客户白名单（1/3 → 2）；恢复不复活旧会话（旧令牌仍 401，需重登）；重登后同一开放问题可作答并推进 succeeded（冻结而非销毁）；授权范围解析即时反映新白名单。
- 检查：`pytest tests/test_conversations_read_api.py` **14 passed**（含新增 4）；关联回归 `tests/test_conversations.py` + `tests/test_account_status.py` **33 passed**（无 Worker 在跑）。

### P10-02 故障与恢复端到端（2026-11-05 完成，A16/A18 两处真实缺陷修复 c7d3251、e3c8ca1）

- 执行口径（计划 §4 P10-02）：Worker 强杀、租约接管、checkpoint 与应用事务之间退出、父子运行完成通知重放、SSE 重连的进程级端到端；矩阵 A07/A16/A17/A18 全部本轮实跑。环境：uvicorn 8000 + Worker + user-web 5173；真实模型经临时 Provider（Key 运行时注入、验收后全套删除、指针恢复模板）；`.tmp` 编排脚本驱动（kill 用 `taskkill //F //T` 全树强杀）。
- **A16 Worker 强杀接管——发现并修复真实缺陷（提交 c7d3251）**：租约 = max(worker_lease_seconds, 预算+60) = 360s > 预算 300s；崩溃接管续跑从 checkpoint 恢复但不重置执行时段时钟（`started_monotonic` 随 checkpoint 持久化），原进程死亡到租约失效的等待被计入预算 → 接管必然 `time_limit_exceeded`（实测踩中：接管任务成功、运行失败超时）。修复：接管续跑分支调用 `_reset_segment_clock`（与 P05-07 用户等待不计时同语义，死等窗口不计预算）；回归测试 `test_takeover_resume_budget_excludes_dead_window`（先红后绿，模块 28 passed）。真实模型 E2E：首轮模型调用落库后强杀 Worker → 新 Worker 租约接管 → 12:19:45 接管 12:19:56 succeeded，1+1 消息、事件按序无重复、订单 30 答案正确。
- **A07 用户问题恢复（进程级，本轮实跑通过）**：问题开放（waiting_user）时 API 与 Worker **双双强杀** → 重启两者 → 会话快照找回同一 question_id（user_questions 行存续）→ 按精确枚举选项作答 → 运行恢复 succeeded，订单 30 明细表逐行正确（100×14.0 / 30×3.5）、4 条事件按序无重复。诚实记录：脚本首版误用 status=='resolved' 判定（实际为 'answered'）产生过一次假「人工复核」，核心结果本就通过。
- **A17 父子任务恢复（本轮实跑通过）**：技能经 `storage.create_skill` 服务层注入（A03 已 GUI 真实模型验证制作链路，本项聚焦恢复路径）；父任务停泊 waiting_user + waiting_on_run_id 指向子运行、子运行 running 中强杀 Worker → 新 Worker 租约接管子运行 → 子 succeeded（mode=found，customer 27）→ 队列重放唤醒父 → 父 succeeded。核对：子运行恰 1 个、父事件无重复、tool_started×1、助手消息恰 1 条。
- **A18 SSE 断线重连——发现并修复真实缺陷（提交 e3c8ca1，三处）**：
  - 缺陷 1（半开断连不可检测）：心跳原为注释帧 `: ping`，对 EventSource 不可见；代理吞掉断连（dev 下 Vite 代理不透传、生产下半开连接）时 `onerror` 永不触发——实测页面停在「执行中」直到手动刷新。修复：具名 `event: heartbeat` 帧（无 id，不进 Last-Event-ID 游标）+ 客户端帧超时看门狗（25s 阈值 = 15s 心跳 + 10s 余量，3s tick，超时主动关闭死连接走既有重连/横幅路径）。
  - 缺陷 2（第二问实时呈现，P10-01 观察）：`startWaitingPoll` 有 20s 硬上限，而停泊可跨子运行执行（>20s）——第二问浮出时既无事件流也无轮询。修复：持续轮询 + 退避（1s×10 → 5s），仅切换会话/状态离开/运行变更时停止。
  - 回归锁定：`test_sse_heartbeat_is_named_frame`（具名帧、无 id、首帧 retry 契约）+ `_parse_sse` 心跳过滤，模块 10 passed。
  - 浏览器 E2E（真实模型）：提交后 5s 强杀后端 → **~25s 内看门狗触发「连接中断，正在自动重连…」横幅（此时服务端已死——修复前该横幅永不出现）**；重启后端 → ≤4s 自动重连、横幅消失、漏发 run_finished 按游标补发、答案恰好一次无重复气泡；问题停泊 **45s（超旧 20s 上限）** 后作答，第二段答案不刷新页面实时呈现（t+12s）；刷新恢复路径此前已复核（12:32 会话刷新后正确恢复已完成态）。截图：.tmp/p1002_a18_banner.png / p1002_a18_recovered.png / p1002_a18_q2_live.png。
  - 诚实记录：断线轮首轮因 run_finished 与强杀相差 0.4s 先行送达而失效（页面正常完成、无断线可测），按原计划重打第二轮成功。
- 过程教训（补录）：全量/模块 pytest 前必须确认无活 Worker（本轮 live Worker 抢跑测试任务致 1 项假失败，杀掉后 10 passed）；pytest 夹具会把 provider 指针翻回无 Key 模板，E2E 前需重指临时修订并记录 price_revision_id。
- 数据与清理：指针先恢复模板三联再删对象；临时 2 用户 / 13 会话 / 15 运行 / 1 技能（含 A17 注入）/ 26 计量 / 19 任务 / 2 问题全级联删除；LangGraph 检查点按 `run-<run_id>` 前缀二次清（首遍按 run_id 精确匹配漏 2 运行 21 行）；终态核对残留 0；含密码 state 文件已删除。

### P10-01 验收矩阵执行（2026-11-05 完成，验收报告 docs/acceptance-report.md 建立）

- 矩阵执行方式（计划 §6）：A01~A24 逐格对照既有测试与各阶段验收记录，证据分「本轮实跑 / 引用 / 待执行」三类逐行标注进 `docs/acceptance-report.md`（P10 交付物，本项建立）。待执行项按计划归属：A07/A16/A17/A18 进程级 E2E → P10-02，A08/A09/A13 并发与权限复核 → P10-03，影响面复核 → P10-04，部署与备份 → P11。
- 当前提交全量检查（基线 0d494a6）：`pytest` 全量 **448 passed**（无 Worker 在跑）；`alembic upgrade head` 幂等 exit 0；`npm run typecheck` 与 `npm run build`（user-web + admin-web）exit 0。
- 真实模型浏览器端到端复跑（临时用户 p10acc-a/b + 临时 Provider p10acc-relay，Key 运行时注入、验收后全套删除、指针恢复模板）：
  - 连接测试 GUI：双项通过（基础 3419ms + 结构化 required_string），**测试时间正确显示 2026-11-05 19:22:19**（tested_at 修复复核）；
  - A01 订单 30：客户 27 Company AA、2 行明细与运费 200.0 与数据库一致（截图 p10-01-a01-order30.png）；
  - A02：订单 10250/99999 如实 not_found；制作流程唯一问题表单（单选 4 项 + 唯一提交入口）；整页刷新同一问题恢复（截图 p10-01-a02-question-form.png）；
  - A03 全链：制作「订单概要查询」→ 校验通过 → 成果卡 + 右侧工作区 → 试运行双路径（30 命中 / 10250 not_found）→ 两次问答 → save_draft → save_revision 个人修订 2（截图 p10-01-a03-skill-saved.png）；期间 create 同名冲突不覆盖、无草稿拒绝保存、round_limit_exceeded 如实失败三处诚实行为；
  - A04：B「我的技能」0/0，A 可见修订 2（截图 p10-01-a04-skill-isolation.png）；
  - A14：A 27 条 chat 计量 198098/9154 tokens、USD 0.037599096（价格取当场所配修订），连接测试 3 条系统归属行金额待确定。
- tested_at 契约修复（提交 0d494a6，P09 验收遗留）：内核把 tested_at 放在 result 内，契约与页面在顶层读——API 响应提升到顶层 + 回归断言（test_provider_admin_api 17 passed → 全量 448）。
- **A22 实测未通过（修复归属 P10-06，已修复并转通过）**：用户端 768 开右侧裁切约 110px、390 对话区可见仅约 70px/工作区不可见；管理台 390 五页溢出 483~604px；根因两端无 CSS 重置且无 @media 断点（唯一断点 1279px）。过程教训：首轮仅以 scrollWidth 差判「无溢出」被 overflow:hidden 裁切欺骗（假通过），改为记录各区域边界后纠正——验收须多指标交叉。P10-06 已按四档断点实现并逐档实测（见上方 P10-06 小节）。
- 新观察（候选缺陷，转 A18/P10-02，**已在 P10-02 修复并复测通过**，见上方 A18 缺陷 2 与提交 e3c8ca1）：同一运行第二个问题浮出时表单未实时渲染（composer 已锁）、刷新后快照正确恢复可作答——疑 SSE 断线或快照推送时机。
- 数据与清理：临时对象 FK 安全清除残留 0、指针恢复模板；**开发库个人技能数据丢失事故（如实）**——全量 pytest 夹具除仓库三表外还会清空 skills/skill_revisions/skill_files（此前未登记），本轮备份仅覆盖仓库表：仓库行已恢复（source_revision_id 置空，等同 ON DELETE SET NULL），p505-demo 演示个人技能（1 技能/2 修订/4 文件）不可恢复（binlog 需 SUPER 权限不可读）；runs/会话/计量/审计不受影响。教训：全量 pytest 前备份全部技能域表或改用独立测试库。

### P09 阶段验收（2026-11-05 通过）

- 验收口径（计划 §4 P09）：管理员可以配置模型、创建用户、观察其真实用量、发布指定技能版本并停用用户；普通用户直接调用任何管理接口均被拒绝。执行环境：backend 目录起 uvicorn 8000 + Worker（app.worker_entry）+ admin-web 5174 / user-web 5173 dev，浏览器两端双会话并行操作；真实 Key 仅在运行时从 zcode Provider 配置读入页面表单提交（不回显、不落任何文档/截图），验收后临时 Provider 全套删除、指针恢复模板（P08 同法）。
- 五步闭环（管理台 GUI 全程操作，审计页同步留痕 7 行成功记录）：
  1. 配置模型：新建 Provider p9acc-relay → 保存配置修订 #1（真实 Key，页面与列表只显示指纹 1a9b576f…）→ 价格修订 #1（USD / 百万 tokens，命中 0.006 / 未命中 0.30 / 输出 1.20）→ 显式切换当前指针，「当前生效」卡显示 p9acc-relay 配置 #1 / 价格 #1。
  2. 真实连接测试（P02-02/P04-03 检查项起 deferred 的真实展示，本项收口）：总体通过——基础响应 succeeded（4381ms）+ 结构化工具调用 succeeded（get_weather，兼容档位 required_string），计量落库 3 条系统归属行（金额待确定口径如实展示，不显示确定零）。
  3. 创建用户：p9acc-demo（一次性口令生成，仅状态行一次性展示；授权范围客户 1）；用户端首登被强制改密后进入工作区（改密前无法使用）。
  4. 观察真实用量：p9acc-demo 新建对话提问「查询订单 30 的客户和金额」——真实模型 + 真实 DB2Rest 工具往返，答复如实说明授权范围外空结果（范围闸门在答复中可见）；管理台用户行「查看用量」跳转用量页（user_id 预置筛选）：2 次调用、USD 合计 0.00213726，明细 5931/81 tokens（缓存命中 5760/未命中 171）、当时价格即管理员所配修订、单行 0.00018306 USD 确定金额。
  5. 发布指定技能版本并停用用户：p905 演示 v1（待验证，含 1 处筛查待复核标记）→ 发布为已发布（推荐指针仍指 v2 不受影响）；停用 p9acc-demo 反馈「已停用（撤销会话 2 个）」（用户端 GUI 会话 + 脚本令牌各一），用户端刷新即被踢回登录页。
- 普通用户直接调用管理接口全量被拒（.tmp/p09acc_forbidden.py，19/19 通过）：p9acc-demo 的 user 用途 Bearer 逐一调用 8 个管理读端点 + 9 个管理写端点全部 401；同凭据 purpose=admin 登录 403（已认证但非管理员=权限拒绝）；无凭据裸调 401。GUI 口径：管理台登录页用普通用户凭据提交被服务端拒绝（提示「仅管理员可登录管理台」，停留登录页）。
- 审计留痕与存续：验收链 7 个动作（新建 Provider/保存配置修订/保存价格修订/切换/新建用户/版本状态流转/账号启停）全部落 admin_audit_log 成功行，detail 只含事实（新建用户行 password_generated: true，无任何口令值）；清理删除用户与 Provider 后审计行仍可按条件查询——actor_user_id 无外键设计实测生效，target_id 字符串即有效历史事实。
- 清理与终态：指针恢复 deepseek 模板 #1/#1；p9acc-relay 全套（计量 5 行 → 价格修订 → 配置修订 → Provider）与 p9acc-demo 级联（问题/事件/任务 → 消息 → 运行 → 会话 → 会话表/授权范围/用户，消息先于运行删除——conversation_messages.run_id 外键）FK 安全清除，p9acc 前缀残留 0；口令暂存文件即用即删（本轮已删）；uvicorn/Worker 按进程树终止。p905 演示技能保留（v1/v2 双已发布、推荐 v2）供后续人工查看。
- 如实记录的边界：①连接测试结果卡「测试时间 —」为空——tested_at 未随结果返回，列入 P10 界面核对项；②普通用户凭据 purpose=admin 返回 403 而管理端点守卫统一 401（前者已认证判权限、后者会话用途不符判未授权），语义各自正确，验收两者均计「被拒」；③两端 Web 会话为 HttpOnly Cookie（无 localStorage 令牌），脚本 sweep 以 Bearer 口径执行，与后端测试同基线。
- 截图证据（.tmp/p09_screens/，不入库）：t14_p09acc_providers.png（模型配置与连接测试结果）、t16_p09acc_usage.png（真实用量明细）、t17_p09acc_audit_chain.png（审计链路页）。

### P09-07 审计信息记录（2026-11-05 通过）

- 现状对照（检查确认无既有审计设施——P08-06 起仅 docstring 注记推迟，版本侧流转由 status_note 承载；管理端写端点共四类 11 个：Provider 新建/配置修订/价格修订/切换、用户创建/范围/启停/重置、仓库状态流转/推荐设置/推荐清空；迁移链头 b7c3e9f2a5d8）：
  - 后端新审计模块（app/modules/audit/）：AdminAuditLog 表（迁移 f4d8a2c6e9b1）——id/created_at（数据库时钟）/actor_user_id+actor_username 快照/action/target_type/target_id/target_label/ok/error_code/detail（JSON 必要事实：编号/开关/计数/原因；不落口令、密钥或明文 Key——生成口令只记 password_generated 布尔值）；只追加不更新；actor_user_id 不设外键（审计行独立存续，不随用户生命周期受限——实现中发现外键会让任何删除用户的既有清理路径失败，改为无外键后另在六个既有测试夹具补审计行清理防脏数据累积）；created_at/action 建索引。
  - 落行语义（app/modules/audit/service.py）：record() 在业务事务之外独立 session 提交——成功与业务失败（AppError 家族 4xx：校验/冲突/未找到/权限）都留行，失败行带 error_code 与 detail.error 原因（「操作失败同样给出可追踪结果」）；未捕获异常（500）不落审计走服务器日志（审计写失败只记日志，绝不影响业务结果或吞掉原错误）。
  - 接入全部 11 个写端点：providers.py（create/config-revision/price-revision/switch，try/except 包裹业务段——失败先落审计行再 raise；switch 成功记指针目标 Provider/两修订号）；users.py（create/scopes/status/reset-password，status 成功记 revoked_sessions，create/reset 记 password_generated 布尔）；repository.py（version_status 记 to_status+note 与「技能名 #版本号」定位，recommended_set 记解析后的「技能名 #2（v2.0-demo）」，recommended_clear）；连接测试不接入（只读探测且已随 model_calls 计量留痕，口径写进模块 docstring 与前端页注记）。repository.py 的 P08-06 注记「审计信息在 P09-07 统一落库」收口改写。
  - 查询与前端：GET /api/admin/audit-logs（action/target_type/ok/limit 过滤，新在前，limit 钳 1~200）+ AdminApi.listAuditLogs/契约 AdminAuditLogItem；admin-web 新增审计日志只读页（/audit 路由 + 导航第五项）：动作/对象类型/结果/行数筛选，动作中文标签表，失败行红字原因 + error_code，detail 摘要（customer_ids 顿号连接、null 跳过），空态与守卫提示。
- 测试（backend/tests/test_admin_audit_api.py 新增 4 项，真实 MySQL + 真实 HTTP）：Provider 链（新建/配置修订/价格修订/成功切换 + 模型不一致切换 422 + 不存在 Provider 存修订 404——逐动作断言成败行、detail 修订号/币种、error_code、target_label）；账号链（创建成功+重名 409+自停 409+范围+启停含 revoked_sessions+重置——断言两条生成口令绝不出现在任何审计行 JSON 中）；仓库链（发布成功+非法流转 409+推荐设置（label 含 #1（1.0.0-audit））+清空）；查询过滤（ok=false/action 精确）与守卫（用户端会话/未登录 401）。夹具按前缀自清（审计行→仓库→Provider 含模板指针复位→用户）。
- 检查与验证：后端全量 pytest 448 passed（含新增 4 项与六个既有夹具清理回归；test_admin_audit_api 首跑暴露重名 Provider 返回 422 而非 409——按实际语义修正断言）；根 npm run typecheck 与 npm run build 全绿。浏览器 GUI 验证（uvicorn 8000 + admin-web dev，管理员会话）：T1 导航第五项「审计日志」高亮、筛选工具栏四控件与口径注记渲染；T2 发布 p905 演示 v2 → 设为推荐（两成功行：版本状态流转 to_status: published / 设置推荐版本 label「p905-… #2（v2.0-demo）」）；T3 停用 p906-demo →「已停用（撤销会话 0 个）」→ 再启用（两行账号启停 status: disabled→active · revoked_sessions: 0）；T4 失败行——直接 HTTP 非法流转（pending→deprecated）409 落失败行，页面红字「conflict + 不允许的状态流转：pending → deprecated」；T5 结果=失败筛选恰剩该行、动作=账号启停筛选恰剩两行。截图证据 .tmp/p09_screens/t12_p0907_audit_page.png、t13_p0907_filter_failed.png（视觉核对：导航高亮/表格六列无重叠截断）。
- 过程记录（如实）：①首版迁移带 actor_user_id→users.id 外键，实现中意识到六个既有夹具 teardown 删除用户会被审计行外键阻塞——降级重建表（downgrade+upgrade，表当时为空）改无外键；②GUI 按钮只提供合法流转，失败行经直接 HTTP（管理员 Bearer，与后端测试同口径）触发；③getByTestId 映射 data-testid 而本应用用 data-test——按钮定位改 locator('[data-test=…]')；④detail 首版显示「note: null」，GUI 发现后补 null 跳过并复检构建。
- 环境收尾：口令暂存文件即用即删（本轮已删）；uvicorn 按进程树终止；全量 pytest 后按既定程序重播种 p905 演示共享技能（v1 待验证含手机号标记、v2 已发布且为推荐——供后续人工查看）。

### P09-06 用户维护操作（2026-11-05 通过）

- 现状对照（后端 API 自 P03-04/05 已完备：POST/GET users、PUT scopes、PUT status（停用撤销全部会话）、POST reset-password，AdminApi 客户端方法齐备；前端 UsersView 仅有列表/筛选——全部操作留待本项）：
  - 前端（apps/admin-web/src/views/UsersView.vue）：新建普通用户表单（角色固定 user——计划边界「不增加管理员增删、角色编辑」；初始口令留空 = 服务端一次性生成，横幅仅展示一次，提示立即转交本人；授权范围逗号/顿号/空格分隔解析去重排序）；行内授权范围维护（整体替换语义，空 = 清空）；启停（停用反馈撤销会话数——如实显示 0；本人行停用按钮禁用并提示「不能停用自己」，服务端同校验兜底）；凭据重置（留空 = 一次性生成口令横幅 / 指定口令两路径；反馈注明会话全部撤销、首登必改密）；关联用量（「查看用量」跳转 /usage?user_id=…）。
  - 前端（apps/admin-web/src/views/UsageView.vue）：路由 query user_id 预置用户筛选（P09-06 关联用量入口），选项加载后下拉显示用户名。
- 修复两处实现期缺陷：①授权范围解析未接受顿号（占位符示例即顿号）——分隔正则补「、」；②状态提示行与表格误入同一 v-else 链——任一操作成功（actionNote 非空）即整表消失，重构为独立 <template v-else> 包裹（状态行链 + 空态/表格对）。
- 测试：后端无改动（tests/test_admin_users.py 4 passed 回归——创建/范围缓存生效/重置撤销会话/守卫）；根 npm run typecheck 与 npm run build 全绿（含上述两处修复）。
- 浏览器 GUI 验证（uvicorn 8000 + admin-web dev，管理员会话）：T1 列表 5 账号，admin 行「（我）」标记与停用禁用（title=不能停用自己）；T2 新建 p906-demo（范围 1001、1003）→ 一次性口令横幅（仅此一次提示）+ 行显示待重置；T3 范围改 1002 → 反馈「授权范围已更新：p906-demo → 1002」；T4 重置凭据（生成路径）→ 横幅 + 反馈「会话全部撤销，首登须改密」；T5 停用 → 「已停用 p906-demo（撤销会话 0 个，该账号从未登录——如实计数）」、行切「已停用/启用」、再启用恢复；T6 p505-demo「查看用量」→ /usage?user_id=<id> 下拉预置且显示用户名、明细恰 48 行全为该用户。截图证据 .tmp/p09_screens/t10_p0906_users_ops.png（操作后整表可见，无口令横幅）、t11_p0906_usage_link.png。
- 过程记录（如实）：①首测新建时顿号解析失败暴露占位符与实现不一致（已修复复测）；②一次性口令横幅曾随截图落入 t10 首版——按「截图不含凭据」规则重截（横幅关闭态）；③IAB 交互继续用 JS click + fill（locator.click 超时不变）。
- 环境收尾：uvicorn 按进程树终止；dev 库新增 p906-demo 演示账号（停用→启用后为 active、待重置口令状态，可留作后续人工查看）。

### P09-05 共享技能列表/版本列表/版本详情完善（2026-11-05 通过）

- 现状对照（P08-06 已有技能卡片×版本表、状态流转、推荐指针与校验查看；差距：处理原因只显示最后一行原文、校验问题无说明口径、发布内容仅自动加载 SKILL.md、推荐版本只有泛化徽标、操作无结果反馈、版本列表缺上传时间）：
  - 后端（app/modules/repository/service.py）：_version_payload 新增 status_history——status_note 追加行（[时间][目标状态] 原因）解析为结构化逐次处理记录，无法解析的行原样保留；前端不再自行解析原文。契约 AdminRepositoryVersionItem 镜像扩展。
  - 后端修复（app/modules/repository/storage.py）：流转时间戳原取宿主机本地时钟（UTC），与 created_at（数据库会话时钟 +08:00）在同一校验视图出现两个时钟（GUI 实测 03:35 vs 11:31）——改为 select(func.now()) 取数据库时钟，与上传时间同口径。
  - 前端（apps/admin-web/src/views/RepositoryView.vue）：校验视图改四区——元信息行（上传时间/上传者/内容哈希/协议版本/流程 ID/文件数与字节数）；处理记录（逐条「时间 · 目标状态 ——原因」，空态带说明）；校验待复核问题（显式口径「疑似业务数据 · 不阻断发布，发布前需人工确认」，标记带掩码摘录说明，无标记时说明凭据类已在上传阻断）；发布内容（文件清单按钮逐个点开查看全文，当前查看文件高亮，服务端白名单读取）。技能卡推荐徽标由「有推荐版本」改为解析指针的具体版本（推荐 #2（v2.0-demo））；版本表新增上传时间列；最近流转列改结构化显示（目标状态：原因）；全部操作（发布/退回/重新提交/废弃/设推荐/清推荐）成功后反馈定位到「技能名 #版本号（共享版本号）」。
- 测试（backend/tests/test_admin_repository_api.py 扩展）：流转链后断言 status_history 逐条 (to_status, note) 序列与每条 at 非空，与 status_note 同源。
- 检查与验证：pytest tests/test_admin_repository_api.py + test_repository_status.py 8 passed（含时钟修复回归；upload/screening 等相邻套件在本项开始时已全量 25 passed）；根 npm run typecheck 与 npm run build 全绿。浏览器 GUI 验证（uvicorn 8000 + admin-web dev，管理员会话，dev 库种子数据走真实服务链——个人技能创建→修订→confirm_share 上传→内容筛查，v1 SKILL.md 带手机号形态合成值生成待复核标记）：T1 列表七列（含新上传时间列）、v1「1 处待复核」着色、无推荐徽标；T2 v1 校验视图——元信息行（哈希/协议/流程 ID/2 文件 777 字节）、处理记录空态提示、待复核问题「SKILL.md：手机号（摘录已掩码：1380…00）」、发布内容 SKILL.md 自动加载且切换 workflow.json 生效；T3 退回 v1（原因必填）→ 反馈「已退回 p905-… #1（v1.0-demo）」、最近流转列显示「草稿：原因」；T4 发布 v2 → 设为推荐 → 卡徽标「推荐 #2（v2.0-demo）」+ 行内推荐徽标、反馈均定位版本；T5 重新提交验证后处理记录两条逐次累积；T6 时钟修复后新流转条目 11:41 与上传时间 11:41:07 同口径。截图证据 .tmp/p09_screens/t7_p0905_inspect_v1.png、t8_p0905_history.png、t9_p0905_clock_fixed.png。
- 过程记录（如实）：①种子数据曾被测试清掉——test_repository_status/test_repository_storage 夹具 teardown 对 RepositoryFile/Version/Skill 全表 delete（无前缀过滤，tests 与 dev 共库），在种子后运行 pytest 即清空；改为「全部测试跑完再种子」完成验证（该清理范围是既有行为，不改）。②IAB 交互沿用 JS click（locator.click 超时、坐标点击对 Vue @click 不稳定）；退回原因输入 fill 正常触发 v-model。③种子脚本 .tmp/seed_p0905.py（不入库），仅演示合成数据，无真实凭据。
- 环境收尾：uvicorn 按进程树终止；本轮无口令暂存文件（会话复用登录）；dev 库新增演示种子行（p905- 前缀，可留作后续人工查看）。

### P09-04 明细展示当时价格、缓存分类、请求状态及完整性（2026-11-05 通过）

- 现状对照（检查差距后实施，既有明细行已含 status/error_code/usage.complete/issues/amount，缺价格单价、缓存拆分与请求状态细节字段）：
  - 后端（app/api/admin/usage.py）：_call_view 新增「当时价格快照」price 块——revision_id/currency/unit_tokens/input_mode/input_price/cache_hit_price/cache_miss_price/output_price，取 ModelCall 落库时钉住的单价列（与金额同源，P04-05 已存但此前未对外）；Numeric(24,12) 定长小数经 _price_string 转简洁字符串（0.006000000000 → "0.006"），NULL 原样传递（未计价行全 NULL）；未计价行的价格币种与金额币种同列（price_currency），口径天然一致。first_chunk_latency_ms 此前仅落库未回传，一并补出。
  - 契约（packages/api-client/src/contracts.ts）：AdminModelCallView 镜像扩展 price 块（全部 string|number|null）与 task_ref/step_ref/total_tokens/finished_at/first_chunk_latency_ms。
  - 前端（apps/admin-web/src/views/UsageView.vue）：明细表扩为九列（时间/用途/归属/Provider/模型/请求状态/用量入出/当时价格/金额）——请求状态列下追加灰字细节（attempt_no>1 显示「第 n 次尝试」、first_chunk_latency_ms 非空显示「首字 nms」）；用量列完整分支追加缓存拆分行（协议上报 cache_hit/miss 才显示，两列全缺省不显示）；新增「当时价格」列：cache_split 显示「{币种} / 百万 tokens」+「命中 x / 未命中 y · 输出 z」，uniform 显示「输入 x · 输出 y」，未计价显示「—」；不完整行维持 issues 列表与「待确定」金额（final NULL 绝不显示确定的零）。
- 测试（backend/tests/test_provider_admin_api.py 扩展 test_model_calls_usage_view）：完整计价行断言 price 块与保存的价格修订同源（revision_id/currency/unit_tokens=1000000/input_mode=cache_split，input_price 为 None、cache_hit "0.006"/cache_miss "0.3"/output "1.2"——Numeric 定长列转简洁字符串）；未计价系统行断言 price 块全 None；first_chunk_latency_ms/attempt_no 随行返回。
- 检查与验证：定向 pytest tests/test_provider_admin_api.py 6 passed；根 npm run typecheck 与 npm run build 全绿。浏览器 GUI 验证（uvicorn 8000 + admin-web dev，管理员会话，dev 库真实计量 60 行全程只读）：九列表渲染，USD 行首行「首字 3203ms」「缓存命中 2944 · 未命中 420」「USD / 百万 tokens，命中 0.006 / 未命中 0.3 · 输出 1.2」，金额 0.000281664 与单价×用量手工核算一致（(2944×0.006+420×0.3+115×1.2)/1e6）；未知币种卡片下钻后仅剩 2 行系统连接测试失败行——「failed（connect_error）」其一附「第 2 次尝试」（attempt_no=2）、「不完整（usage_missing,usage_not_final,input_missing,output_missing,total_missing）」、当时价格「—」、金额「待确定」，卡片高亮与「当前筛选合计」标题随筛选切换。截图证据 .tmp/p09_screens/t5_p0904_price_columns.png、t6_p0904_unknown_drill.png。
- 过程记录（如实）：IAB 环境 locator.click 仍系统性超时，且本次坐标点击币种卡片未触发 Vue 处理器——改用 locator.evaluate(el => el.click()) JS 点击一次成功（绕开输入合成层，@click 处理器正常触发）；截图返回原始 PNG 字节数组，直接落盘 .tmp/p09_screens/。
- 环境收尾：uvicorn 按进程树终止，口令临时文件用后即删；dev 库零写入（全程只读）。

### P09-03 用量费用页筛选完善（2026-11-05 通过）

- 后端（app/api/admin/usage.py）：GET /api/admin/model-calls 在 limit 之外新增 user_id/date_from/date_to/provider_id/model/currency 六个查询参数，统一由 _filter_conditions 组装——date_to 闭区间按「+1 天取下界」实现；currency=UNKNOWN 映射 price_currency IS NULL（与汇总「未知币种」同口径，卡片可下钻）；模型名精确匹配；按用户筛选时系统调用（user_id NULL）自然排除。筛选同时作用于明细页与汇总：汇总在全量匹配行上计算（不受 limit 截断）；响应新增 filter_options.models（其余筛选条件下的去重模型名，排除 model 自身条件——切换模型时下拉选项不塌缩）。
- 契约与前端：AdminApi.listModelCalls query 类型扩展六参数并返回 filter_options；UsageView 重构为筛选工具栏——用户（listUsers）/Provider（listProviders）/模型（响应去重选项）/起止日期/行数，任一变化即时重载（select/date 均原子提交，无逐键请求）；「清除筛选」按钮无筛选时禁用；汇总标题「全量精确合计 ↔ 当前筛选合计」随筛选切换；币种卡片可点击下钻（选中高亮、再点取消，未知币种 ↔ UNKNOWN 同口径换算）；当前模型不在新选项集时自动回退「全部模型」；工具栏下说明行注明「按用户筛选不含系统调用、日期按 UTC 口径」。
- 测试（backend/tests/test_provider_admin_api.py 新增 test_model_calls_usage_filters）：同 Provider 双模型构造 4 行（完整 USD×2、取消不完整 USD、系统未计价），覆盖 Provider 全量与汇总、limit=1 时汇总仍全量、用户筛选后未知币种组消失、模型精确匹配（无模糊）与选项不塌缩、currency=UNKNOWN/USD 下钻、日期当日含全部与次日起为空。排查记录：测试会话首次 SELECT 开 REPEATABLE READ 快照后经 API 提交的行不可见——全部 API 写入先于首次 session 读（与既有用量测试同模式）修正。
- 检查与验证：定向 pytest tests/test_provider_admin_api.py 6 passed；根 npm run typecheck 与 npm run build 全绿。浏览器 GUI 验证（uvicorn 8000 + admin-web dev，管理员会话复用登录，dev 库真实计量 60 行全程只读）：T1 全量基准（USD 58 次合计 0.049051308 + 未知币种 2 次不完整，与 SQL 直查一致；模型下拉来自 filter_options）；T2 Provider 筛选（仅剩 2 行系统调用、汇总仅未知币种、清除按钮转可用）；T3 USD 卡片下钻（卡片高亮、汇总仅 USD、明细全为 USD 行）；T4 币种+用户组合（p505-demo 48 行、汇总 USD 48 次 = DB 按用户计数一致）；T5 日期（结束=2026-11-02 闭区间 10 行且汇总 USD 8 + 未知 2；起始>结束空集时明细/汇总双空态）；T6 模型下拉选择；T7 清除筛选恢复全量、按钮复禁、下拉全部复位。截图证据 .tmp/p09_screens/t1_p0903_usage_initial.png、t2_p0903_provider_filter.png、t3_p0903_currency_drill.png、t4_p0903_date_empty.png。
- 过程记录（如实）：IAB 环境 locator.click 对按钮系统性超时（只读几何诊断无遮挡、elementFromPoint 命中按钮自身），按钮交互改坐标点击（清除筛选、币种卡片），select/fill 正常；日期 fill 曾误判未生效——实为 date_to 闭区间恰好覆盖全部既有数据（11-02~11-04），换 2026-11-02 后正确区分。币种卡片「再点取消高亮」未作为独立 GUI 步骤执行（与点击选中对称、currency 参数往返已在后端测试覆盖），经清除筛选全量恢复路径间接确认状态复位。
- 环境收尾：uvicorn 按进程树终止，口令临时文件用后即删；dev 库零写入（全程只读筛选）。

### P09-02 Provider 配置与价格维护完善（2026-11-05 通过）

- 现状对照（检查差距后实施，P04-08 基础页已有：当前指针区、修订双表、保存/切换/连接测试三表单、Key 指纹遮罩、保存不自动切换消息）：
  - 修复 EmptyState 属性错误：Provider 列表空态原写 `description`（组件 prop 是 `text`/`hint`），空态文字不会渲染——改为 `text="还没有 Provider" hint="先用下方表单创建一个。"`；
  - 连接测试结果补被测上下文（P09-02「显示连接测试结果」完善）：结果卡片新增「被测 {Provider 名} 修订 #{n}（{model}）」与「测试时间」（契约 tested_at 字段，fmtTime 与 UsageView 同格式）；错误路径同样带被测前缀。被测上下文在发起测试时记录本地状态（响应体不含 provider 维度标识，从列表行直接携带）；
  - Key 替换语义说明（「Key 遮罩与替换」完善）：表单 placeholder 改「留空 = 该修订不带 Key」，新增 hint「每个修订独立保存 Key（不继承上一修订）；替换 Key = 保存带新 Key 的新修订后显式切换」——与后端 add_config_revision 语义一致（api_key=None 即该修订无 Key，无继承）；
  - 「旧任务保持原配置」文案：配置/价格保存成功消息补「旧任务保持原配置」（原「不自动切换」基础上显式说明快照语义）；
  - 修订维护信息：配置修订表与价格修订表各新增「创建时间」列（后端 revision_public_fields/_price_revision_view 一直返回 created_at，页面前未展示）；新增 pv-dim 样式（灰字不换行）。
- 检查与验证：npm run typecheck 与 npm run build（根工作区）全绿。浏览器 GUI 验证（uvicorn + admin-web dev，管理员会话）：deepseek-relay 卡片展开后配置修订表（#1/#2 含指纹、备注、创建时间 2026-11-02 17:39:30 / 18:12:41）与价格修订表（新时间列）渲染正确；Key 表单 hint 与 placeholder 快照确认；显式切换确认框打开（价格选项按模型过滤出 #1/#2）→ 取消后卡片消失（无请求发出）；截图证据 .tmp/p09_screens/t6_p0902_providers.png。
- 验证边界（如实）：连接测试结果上下文未做真实网络调用展示——dev 库 relay Provider 是 P05 历史常驻（内网网关），对它发起测试会产生真实外呼与系统归属计量行；端点与双项结果展示在 P04-03 已真实验证，本项渲染路径经 typecheck + 既有展示结构确认，真实调用展示留 P09 阶段验收（届时按 P08 同法临时注入 Key）。Provider 空态在 dev 库无法触发（12 个 Provider 常驻），EmptyState text/hint 用法与 RepositoryView/UsersView（P09-01 已实测渲染）同组件同 prop。
- 环境收尾：uvicorn 按进程树终止，口令临时文件用后即删，测试标签关闭；dev 库零写入（只读验证 + 取消切换）。

### P09-01 管理台布局完善（2026-11-05 通过）

- AdminApi 与契约类型重写（packages/api-client/src/）：contracts.ts 新增 AdminProviderRevision / AdminPriceRevision / AdminProviderView / AdminCurrentSelection / AdminUserView / AdminModelCallView / AdminUsageSummaryItem / AdminRepositoryVersionItem / AdminRepositorySkillView / AdminRepositoryVersionDetail / AdminConnectionTestResult 全套管理端视图类型，字段逐一对照后端 app/api/admin/* 真实响应（AdminConnectionTestResult 验收时补齐 revision / tested_at / attribution 字段与后端一致）；endpoints.ts 旧 AdminApi（虚构端点形状、零调用方）替换为与后端路由一一对应的实现——providers（列表/新建/配置修订/价格修订/切换/连接测试）、usage（model-calls）、users（列表/详情/新建/范围/状态/重置口令）、repository（技能列表/版本详情/读文件/状态流转/推荐指针）。apps/admin-web/src/lib/api.ts 导出 adminApi 单例，四模块页面统一走 AdminApi。
- 管理台骨架布局（AdminShell.vue）：顶部品牌栏（品牌 → 模型配置、当前用户名（管理员）、退出登录）+ 左侧展开文字导航四项（模型配置 / 用量费用 / 共享技能 / 用户管理，各带一句副题），当前路由高亮（border-left + active class，实测 router-link-exact-active 对应）；登录/改密/404 页不走骨架（showChrome=false，无侧边导航）。路由重写：/ 为 AdminShell 父路由挂四模块子路由（requiresAuth），根路径重定向到模型配置（独立管理台不再有「首页」聚合页，AdminHomeView 删除）；登录后守卫跳转目标改为 admin-providers。
- 四模块视图：ProvidersView（P04-08 既有页迁移 AdminApi + 契约类型，本地 RevisionView/PriceRevisionView/ProviderView/CurrentView/ConnectionTestResponse 五个接口全删；onMounted(loadAll) 迁移中误删后补回）、UsageView（从 ProvidersView 拆出的独立页：行数选择 + 按币种汇总 + 近期调用明细，待确定展示规则原样保留——final NULL 一律「待确定（已知 ≥ …）」绝不显示确定的零）、UsersView（新增：列表 + 用户名/状态筛选 + 空态/错误反馈；维护操作按计划留给 P09-06）、RepositoryView（P08-06 既有页迁移 AdminApi + 契约类型，本地 ScanFlag/VersionView/SkillView 接口删除）。全部页面统一 AppButton/PageHeader/StatusTag/EmptyState（text/hint）基础组件，AppFrame 从所有视图退包（改为普通容器）。
- 检查与修复：npm run typecheck 与 npm run build（根工作区）全绿——中途暴露三处死导入（computed/onMounted 未用、AdminRepositoryVersionDetail 未引用）与 onMounted 缺失，逐一修复后复跑无报错。浏览器 GUI 验证发现并修复一处布局骨架 bug：AdminShell 用 `<slot />` 渲染路由子组件（挂载后 main 区恒空），改为 `<RouterView />` 后页面渲染正常。
- 浏览器 GUI 验证（真实 uvicorn + admin-web Vite dev，管理员账号实际登录，逐项快照+截图交叉验证）：
  - T1 登录 → 自动跳转 /providers（waitForURL 断言）；
  - T2 模型配置页：当前指针区（deepseek 模板、Key 未保存、价格 #1）+ Provider 列表 12 个（含 P08 环境注记的常驻 relay/dbg Provider，如实展示）+ 新建/配置/价格表单完整渲染；导航高亮 class 实测正确；
  - T3 用量费用页：USD 汇总（58 次、不完整 0、合计 0.049051308）与「未知币种 2 次、不完整 2、待确定（已知 ≥ 0）」并存，待确定规则实测生效；明细表 50 行渲染；
  - T4 共享技能页：空态「仓库暂无共享技能」正确显示（dev 库当前无共享技能）；
  - T5 用户管理页：4 个账号列表渲染；搜索「admin」过滤到 1 行、无结果空态带提示、退格清空恢复 4 行（fill 空串在 IAB 下不触发 v-model input 事件，用真实退格键路径验证）；
  - T6 404 页独立布局（无导航、居中空态），后退可返回；退出登录 → 回登录页；未登录直访 /users 与 / 均重定向登录页（?next= 保留）。
  - 布局几何实测：顶栏 1249×53、侧栏 221 宽、主区 1028 宽，1280×720 视口内无重叠遮挡；截图证据 .tmp/p09_screens/t1-t5（登录/模型配置/用量/共享技能/用户管理五页）。
  - 环境收尾：uvicorn 按进程树终止（taskkill /T），管理员口令临时文件用后即删，管理台测试标签关闭；dev 库与 Provider 数据零改动（只读验证）。

### P08 阶段验收（2026-11-05 通过）

- E2E 全生命周期跨项衔接（tests/test_p08_acceptance.py，真实 MySQL + 真实 HTTP，单链路串 REPO-01..07 与 A05/A10/A12/A20 的 P08 部分；提交 ea26104）：
  - 发布前不可装：A 上传 V1 即 pending——他人浏览整体不可见、安装 409「已发布」；兼容检查以当前工具契约重校验后才可装；
  - 发布→安装：管理员发布+设推荐 → 安装者浏览可见、兼容通过、安装成功，UserCustomerScope 前后一致（安装不增业务权限）；
  - 快照固定（A12/REPO-06）：安装者运行 202 任务，快照哈希=V1；
  - 多版本并存→升级：发布 V2（同技能两版本同时 published、version_no 递增）→ 升级为同一副本追加修订，旧运行仍用 V1 快照、新运行用 V2，事实行 V1 superseded / V2 installed；
  - 废弃（A20/REPO-07）：推荐指针指向 V1 时废弃被拒（409）→ 切指针至 V2 → 废弃成功 → 陌生人装 V1 409、推荐指针恒为 V2、历史版本与安装记录保留；
  - 绕过阻断：引用未声明/不在契约注册表的工具（execute_sql）在修订保存处即被拒——坏依赖无从上传进仓库。
  - 第二项测试锁定下载面卫生与哈希：文件全集恰为包内 4 个允许文件、无凭据/密码/会话/日志/客户 ID 子串，content_hash 用与 skills/storage 相同的算法逐文件重算一致。
- 全套回归：443 passed（无活 Worker，含验收 E2E 两项与此前全部专项）。
- 在线验证（真实模型 + uvicorn + Worker + MySQL + DB2Rest）：installer 真实对话「帮我从共享技能仓库找一个查订单的技能，先确认兼容再安装」——模型自主 browse_skill_repository 搜索→install_skill 安装，运行 4 条计费行（多轮工具往返）；数据库核验 9 项全过：个人副本 1 个且 source_repository_version_id 绑定共享版本、副本修订 content_hash 与共享版本一致（5071d2a5…）、安装事实行 installed、UserCustomerScope 仍仅 [1]、assistant 答复 565 字如实汇报；第二轮消息明确「还没要共享、别上传」——installer 名下 pending 共享版本 0 条（upload_skill 意图闸门零落库），模型答复明确重申「上传只在明确提出共享意图时发生」。Key 运行时从 zcode Provider 配置注入临时修订、全程不回显；验收后 Worker/API 按进程树终止、指针恢复模板、临时 Provider 全套删除、3 个烟测用户（p08-acc-…）及全部关联 FK 安全清除，终态核对残留为 0。
- 环境注记（如实）：dev 库另存有 P05 起的开发环境常驻 deepseek-relay Provider（真实网关配置，P05-05 在线验收创建、P07 验收复用，计费行 58 条）与 P05-03 调试 Provider（2 条）——历史验收既有状态，本次未动；本次验收后指针在模板 Provider（无 Key），后续在线验证按 P05 同法临时注入切换。
- 计划勾选同步：§5 P08 任务全部 [x]（此前逐项勾过），§7.1 阶段表补记 P06/P07/P08 [x]——P06/P07 此前漏勾，据各自阶段验收记录与基线提交（ade5dfc、52388c9）补记。

### P08-10（2026-11-04 通过）

- 仓库三工具（app/modules/agent/repository_tools.py，与 skill_tools 同模式：页面与对话共用同一 repository 服务，每调用独立短事务，AppError 结构化回填循环继续）：
  - browse_skill_repository（只读）：search（名称/简介）/skill_detail（含 my_installation）/version_detail（输入/依赖/示例/节点/文件）/compatibility（当前契约重校验）/download（文件全集+哈希）；可见性与页面同源（已发布或本人上传，他人未发布 permission_denied 回填）。
  - install_skill：install/upgrade 两动作——与页面共用 install_version/upgrade_version（副本、事实行、同副本追加修订语义完全一致）；守卫错误（同版本/其它版本指引升级/pending/未安装指引先安装）作为结构化结果回填，模型据此指引用户。
  - upload_skill：共享意图闸门在服务之前——confirm_share 非 true 一律 missing_share_intent 零落库（缺省不能是共享）；显式 true 才绑定 skill_id+revision_id+display_version 与「新建名或续传 ID」二选一，版本插入即 pending；归属错误（他人技能/未知修订）结构化回填。
- 八工具注册表完整：agent/tools.py 定义 TOOL_NAMES（与 api-client contracts.ts 同清单），build_tool_schemas 汇总 query_database/ask_user/run_workflow/manage_workflows/validate_workflow + 仓库三工具——恰好八个，不多不少，有测试锁定两侧集合。
- 场景限制（计划 2.3 节 / A06）：固定流程 tool 节点只能声明 query_database/ask_user（skills.contracts.tool_contracts 注册表机制不变）——校验器测试参数化补齐 browse_skill_repository/install_skill/validate_workflow（upload_skill 原有）；服务端注册表下逐工具复核被拒。三工具仅对话 Agent 可用，run_workflow 子流程同样写不出这些节点（不可递归安装/上传）。
- 系统提示增共享仓库段（skills/prompt.repository_prompt，agent_runner 拼装）：先 search 后介绍、安装前 compatibility、结果如实转述、upload 只在用户明确提出共享时调用——与工具描述互补的跨工具纪律。
- 测试（test_agent_repository_tools.py 7 项，真实 MySQL）：注册表恰好八工具与 Schema 枚举/必填项；固定流程禁用（服务端注册表复核）；browse 全动作+只读零副作用；install/upgrade 经执行器全链路（副本/事实行/守卫矩阵）；upload 意图闸门（缺/false/字符串 "true" 均拒绝零落库，显式 true 创建 pending 并绑定修订）；对话级接线（真实 Worker 路径：browse→install 两轮工具调用经 ToolMessage 回填，图构建时八工具完整传入，副本落库可追踪）。相邻回归 184 passed（agent 工具/对话/校验器）+ 仓库关键词 52 passed；前端无变更，typecheck 通过。
- 过程教训：夹具清理顺序——conversation_messages 有 run_id 外键，必须先删消息再删运行；个人技能（source 指针）先于仓库版本删除；setup 中途抛错不执行 teardown，全局唯一名残留会级联放大后续 setup 失败（清库后再跑）。浏览器验证不适用于本项（纯 Agent 侧接入，无 UI 变更），真实模型对话路径在 P08 阶段验收 E2E 覆盖。提交 b73e276。

### P08-09（2026-11-04 通过）

- 升级语义（service.upgrade_version + POST /repository/versions/{id}/upgrade）：升级=**同一份个人副本**追加新修订（save_revision，展示版本「共享 {版本号}」）并移动当前指针——旧修订不可变保留，草稿刷新为新版本内容，来源指针 skills.source_repository_version_id 改指新版本；安装事实行追加（旧行标 superseded、新行 installed，历史完整可查）；多版本可来回切换，每次切换同样追加修订与事实行。
- 新安装版本只影响新运行：运行创建时自带快照（Run.skill_snapshot/content_hash/skill_revision_id，P06 固化）——升级前创建的运行与等待中的问题继续用原快照，升级后的新运行用新修订；测试直接断言升级前后两个运行行的哈希与修订指向。
- 浏览/详情暴露 my_installation（installation_id/skill_id/version_id/content_hash）作为升级入口数据源；安装其它版本 409 指引走升级（P08-08 埋点，本项联动验证）。
- 废弃阻止新安装与升级（目标必须 published），但已有副本、修订与安装历史不受废弃影响——副本照常运行，仍可升级到其它已发布版本；废弃版本不可再成为安装目标。
- Installation.status CHECK 增 superseded（迁移 b7c3e9f2a5d8：superseded=升级到其它版本、removed=副本删除，两种状态都保留事实行与历史）。
- 守卫：未安装 409 指引先安装、同版本 409「已是当前版本」、目标 pending 409「只能升级到已发布版本」、不存在 404、未登录 401。
- 用户端仓库页：版本表行动作随 my_installation 切换——已安装版本显绿色「已安装」徽标（禁用），其它已发布版本显「升级」按钮；升级成功提示副本修订号+新哈希+「旧运行和等待中的问题继续用原快照，新运行使用新版本」。api-client 增 upgradeRepositoryVersion 端点与 RepositoryUpgradeResult/RepositoryMyInstallation 契约。
- 测试（test_repository_upgrade.py 3 项，真实 MySQL + 真实 HTTP）：升级语义全链路（快照隔离/旧修订不可变/事实行 superseded+installed/来回切换三条事实行）；守卫矩阵；废弃阻止新装保留已有（副本/指针/修订/事实行原样，仍可升级 v2）。仓库全套 38 passed + 技能相邻回归 47 passed；前端 typecheck/build 全 workspace 通过。REPEATABLE READ 教训：HTTP 提交后先 session.rollback() 释放本会话快照再断言落库值。
- 浏览器实测（用户端 5173 + 后端 8000，冒烟数据事后清理）：安装 v1 → 行变「已安装」徽标、v2 出「升级」→ 升级 v2 成功（副本修订 2 + 新哈希 + 快照语义说明）→ 徽标移到 v2、v1 变可切回 →「我的技能」副本修订历史 2 条（修订 2 当前「共享 2.0.0」、修订 1 保留原内容），草稿即 v2 内容。提交 ef9de1b。

### P08-08（2026-11-04 通过）

- 指定版本下载（service.download_version + GET /repository/versions/{id}/download）：允许文件全集 + 内容哈希（完整性核对）；可见性闸门与浏览同源（已发布或本人上传，他人 pending 403）。
- 安装前兼容检查（compatibility_report + GET …/compatibility）：以**当前**工具契约重校验版本流程（validate_workflow + skill_contracts.tool_contracts）——上传时通过不代表今天仍兼容（契约演进）；返回 compatible/issues（code/node_id/config_path/reason）/dependencies/protocol_version。测试用直接插库的历史坏版本（绕过入库校验，仓库内容不可变）验证检查器会给出 incompatible 与问题清单。
- 安装（install_version + POST …/install）：只装 published；副本=个人技能（create_skill 修订 1 + 同内容草稿，与「复制修改」同语义）；来源指针 skills.source_repository_version_id、副本修订 content_hash=共享版本哈希（同一 sha256 算法，来源与内容可追踪）；安装事实行固定版本+哈希；同名自动「共享副本」后缀一次，再冲突 409；同版本重复 409、已装其它版本 409 指引走升级（P08-09）；安装不碰 UserCustomerScope（不增加业务权限，数据访问仍按运行时授权复查——P06 已固化）。副本已删的陈旧安装事实行在下次查询时惰性标 removed。
- 启停：安装副本即个人技能，经既有 PATCH /skills 启停（不新增端点）。
- 入口面复核更新（test_repository_package_limits）：全应用仍无 multipart 路由；仓库 POST=JSON 上传 + 无请求体动作（安装/管理端状态/推荐指针），安装内容来自已入库版本行，不经任何文件导入。
- 用户端仓库页（user-web RepositoryView + 路由 /repository/:skillId? + 图标导航开放）：左栏搜索（服务端名称/简介，防抖）+ 技能列表；详情=版本表（推荐徽标/状态中文化/仅已发布可安装）+ 版本面板（哈希前缀、输入字段（必填标星）/依赖契约/示例/节点/文件、兼容检查结果、下载哈希与文件、SKILL.md 预览）；安装成功提示带「去我的技能」链接。api-client 增 6 端点与契约类型。
- 测试（test_repository_install.py 4 项，真实 HTTP）：下载 published/pending 403/作者自读；兼容报告 compatible 与坏版本 incompatible；安装全链路（pending 409、副本指针/哈希/草稿/事实行、授权范围不变、同版本与其它版本 409、启停）；同名后缀与双占用 409。仓库全套 35 passed + 技能相邻回归 47 passed；前端 typecheck/build 全 workspace 通过。
- 浏览器实测（用户端 5173 + 后端 8000，冒烟数据事后清理）：安装者只见 v1（作者 pending v2 不可见）→ 兼容检查「以当前工具契约重校验通过」→ 安装成功（修订 1 + 哈希前缀提示）→ 重复安装提示「已安装该版本」→「我的技能」出现副本（未保存草稿 · 个人修订 1，文件与版本一致）。提交 11193bb。

### P08-07（2026-11-04 通过）

- 用户端浏览 API（app/api/user/repository.py 增补）：GET /repository/skills?q= 搜索（名称/简介模糊匹配）、GET /repository/skills/{id} 技能详情（作者显示名/简介/推荐指针/可见版本）、GET /repository/versions/{id} 版本详情——输入 Schema、依赖清单、示例（examples.json 解析，缺省 null）、节点概览、文件清单（安装前兼容检查数据源，P08-08 接续）。
- 可见性规则（服务层 _visible_versions）：版本已发布或本人上传；无任何可见版本的技能对陌生人整体不出现在搜索/详情（403，与平台"他人对象 403"同语义；不存在 404）。管理端仍是全量视图（P08-06）。
- 测试（test_repository_browse.py 3 项，真实 HTTP）：陌生人只见已发布技能与 published 版本、作者见自己 pending/整技能；搜索命中与零结果；版本详情 inputs/dependencies/examples/nodes/files 逐项断言；他人 pending 403、作者 200、不存在 404、未登录 401。相邻回归（upload/screening/admin/status）25 passed。提交 3974297。
- 用户端仓库浏览界面随 P08-08 安装页一并交付（同一页面承载浏览+安装）。

### P08-06（2026-11-04 通过）

- 管理端 API（app/api/admin/repository.py，路由级管理台守卫 + CSRF 来源白名单）：GET /repository/skills 全量清单（含未发布/草稿/废弃版本、scan_flags、status_note、作者与上传者显示名）；GET /repository/versions/{id} 详情（元数据/流转记录/筛查标记/文件清单）；GET /repository/versions/{id}/files/{path} 文件内容（校验复核，白名单外与不存在同样 404）；POST /repository/versions/{id}/status 状态流转（与 P08-05 状态机同一实现，非法流转 409、未知状态 422）；POST/DELETE /repository/skills/{id}/recommended 推荐指针设置/清空。审计信息 P09-07 统一落库，版本侧流转历史暂由 status_note 追加承载。
- 管理台界面（admin-web RepositoryView + 路由 /repository + 首页入口）：技能卡片 × 版本表——状态中英对照、筛查标记计数（待复核着色）、最近流转摘要；操作按状态出现：发布/退回（原因内联必填）/重新提交验证/废弃（原因）/设为推荐/清空推荐/校验查看（展开详情 + SKILL.md 内容 + 标记明细）；非法流转 409 原文展示。多版本并存：推荐是指针，同技能两个已发布版本可来回切换。
- 测试（test_admin_repository_api.py 4 项，真实 HTTP）：清单含 scan_flags 且掩码不回显完整号码；退回缺因 409→记因退回→重新提交→发布→published→pending 拒 409→未知状态 422；未发布不可推荐 409、双版本同发布、废弃被推荐版本 409→切换指针放行→清空指针；未登录/用户端会话访问管理端 401。前端 vue-tsc 与 build 全 workspace 通过。
- 过程教训：测试夹具在 yield 前抛错不会执行清理（无 teardown）——首错是 create_user 未传 role="admin"（默认普通用户，管理台登录 403），后续全被共享名全局唯一冲突掩盖；先清理泄漏行再修根因。提交 897c971。

### P08-05（2026-11-04 通过）

- 状态机（repository/storage.py set_version_status + ALLOWED_TRANSITIONS）：pending→published（发布）/ pending→draft（验证不通过退回，原因必填否则拒绝）/ draft→pending（重新提交验证）/ published→deprecated（废弃）；同状态重复、published 回退（提示"已发布内容不原地覆盖，修改请上传新版本"）、draft 直达 published、deprecated 复活、未知状态全部拒绝。
- status_note 只追加：每次流转以 [时间][状态] 原因 一行追加，退回原因/废弃原因按时间序累积可查（A20 历史可查的数据面）。
- 推荐指针保护（A20"推荐版本始终指向明确已发布版本"）：废弃被推荐版本前必须先切换（set_recommended_version）或清空（新增 clear_recommended_version）指针；set_recommended_version 仍只接受已发布且本技能版本（P08-01）。
- 内容不可变实测（test_repository_status.py 4 项）：draft→pending→published 全流转后 content_hash/version_no/display_version/file_count/total_bytes/source_revision_id/scan_flags 与文件行逐项不变；修改=上传新版本（新 version_no，旧行原样）；流转表穷举拒绝路径、指针切换/清空后废弃放行、status_note 追加断言。提交 bbead57。

### P08-04（2026-11-04 通过）

- 决定：不支持归档导入，仅从个人修订上传（计划的第二分支）——上传内容只取库内修订文件行，无解包通道；"限制解压后大小、文件数与路径，拒绝穿越和符号链接"由同等校验实现：文件本就不落磁盘（库内 MEDIUMTEXT 行），符号链接无从产生，穿越形态在路径规范化即拒（P06-06 规则）。
- 测试锁定（test_repository_package_limits.py 3 项）：① 全应用路由无 multipart 文件上传端点（依赖树含 UploadFile/File 参数的路由为零），仓库写入口唯一 POST /repository/upload（JSON）；② 最终包闸门——仓库侧 create_version 对穿越/绝对路径/反斜杠/盘符、单文件超限、文件数超限全量拒绝且不落版本行（与个人修订同一 validate_file_set）；③ 纵深防御——穿越路径在创建个人技能时即被拒，不可能成为可上传修订。提交 aa54b6f。

### P08-03（2026-11-04 通过）

- 内容筛查（repository/screening.py，作用于上传包全部文本文件——说明/配置/示例/引用同权）：凭据类 10 种形态（私钥块/AKIA/云秘密 Key/sk- 模型 Key/ghp_/xox-/带 ≥12 字符字面值的密码类赋值/Bearer/JWT/带凭据连接串）命中即阻断上传（422 ScreeningRejected），不产生版本行；错误反馈只含路径+类型+掩码摘录（首 4 … 尾 2），绝不回显完整密文（测试断言原文片段不在 message/detail）。
- 疑似业务数据不阻断、转人工：手机号/18 位身份证号形态/16~19 位长数字/非合成域邮箱记入 repository_versions.scan_flags（新增列，迁移 a4b8d2e6c9f1 已应用；JSON 数组：路径/类型/掩码摘录），随上传插入、管理员复核（P08-06 展示）；合成域（example.com 等）与说明性文本（提到字段名而无值）不标记；上传响应回 scan_flags 供上传者知悉。
- 包来源限定（测试固化）：上传包文件路径=选定修订的允许文件路径（白名单 SKILL.md/workflow.json/examples.json/references/*.md|txt，P06-06 起在个人修订侧即拒白名单外路径）——会话、执行日志与模型 Key 无进入通道；模型 Key 塞进 workflow.json 参数名会被 schema 校验直接拒（additionalProperties），藏进描述等自由文本则被筛查阻断（两层覆盖）。格式/路径/依赖/大小校验复用 validate_file_set 同一实现（P08-01 测试已固化）。
- 验证：test_repository_screening.py 13 passed（含 8 组凭据参数化 + workflow 自由文本阻断 + 标记不阻断 + 合成不误报 + 包来源等同 + 掩码/说明文字单元）；相邻回归 test_repository_upload/test_repository_storage/test_user_skills_api 18 passed。提交 be68855。

### P08-02（2026-11-04 通过）

- 上传服务（repository/service.py upload_from_revision，唯一仓库版本创建入口）：三要素显式绑定——revision_id 必填且按点名修订复制内容（不默认当前指针，指针可能已移动）；display_version 必填（≤32 字符）；confirm_share=True 必填（缺省 False：没有显式意图即拒绝）。归属沿用 ensure_owned（他人技能/修订 403、不存在与错配 404）；共享名公共资源——新建全局唯一（409），续传版本仅限该共享技能作者（created_by，他人 403）；简介缺省取 SKILL.md 首个标题行（服务不解析说明语义，只取首行文本）。
- API：POST /api/user/repository/upload（用户端会话守卫），返回共享技能/版本标识与 source_revision_id（绑定可追溯）；未登录 401、参数缺失 422、名冲突 409。
- 不触发上传（test_repository_upload.py 4 项）：保存草稿/保存修订/试运行后仓库四表零行（行为），且 skills 的 crud/runner 源码无 repository import（结构性锁定）；SKILL.md 写明"请立即上传共享给所有人"也不能自行授予意图（缺 confirm_share 仍 422 且不落行）；点名修订 1 上传时当前指针在修订 2，内容/哈希取修订 1。
- 验证：新增 4 passed；相邻回归 test_user_skills_api/test_skills_crud/test_skills_storage/test_repository_storage 44 passed。提交 ab875ce。

### P08-01（2026-11-04 通过）

- 数据模型（app/modules/repository/models.py + 迁移 e3a7c9f5d1b8，已应用到 work1）：repository_skills（共享名全局唯一、recommended_version_id 显式指针）、repository_versions（不可变只插入：version_no 技能内递增唯一、status CHECK 四态、content_hash 与个人修订同一 sha256 算法、source_revision_id SET NULL 软化）、repository_files（version_id+path 复合主键，MEDIUMTEXT 副本）、installations（事实行固定版本+哈希、skill_id SET NULL、status installed/removed）；同时兑现 P06 预留的 skills.source_repository_version_id 与 runs.installed_version_id 外键。推荐指针经 ALTER 后置添加，避免与版本表循环依赖（同 P06 current_revision_id 手法）。
- 存储原语（repository/storage.py）：create_skill（名全局唯一冲突 409）/create_version（复用 skills.storage.validate_file_set 同一文件集校验与哈希——上传包与个人修订单一规范，插入即 pending）/set_recommended_version（必须本技能且已发布，跨技能或未发布拒绝）/record_installation（只插入，固定哈希）/mark_installation_removed（幂等只改状态）/version_files（下载/安装复制用全集）。
- 分开保存实测（test_repository_storage.py 5 项，真实 MySQL）：删来源个人技能→共享版本保留、source_revision_id 置空、内容状态不受影响；删安装副本→安装记录保留、skill_id 置空、历史哈希不变；同一文件集两侧同哈希；上传包走个人修订同一拒绝（白名单外路径/缺必选/workflow 引用未声明依赖）且失败不留版本行；SHOW CREATE TABLE 逐项核对新约束与两个兑现外键。
- 回归：全套 pytest 393 passed（388 + 5）。InnoDB 教训固化：同语句级联删 repository_versions 时不跳过本语句待删行持有的推荐指针引用——清理须先 UPDATE 置空指针再按子行优先显式删除；SQLAlchemy expire_on_commit=False 下外部删除后断言前 session.expire_all()。
- 服务层/API 未动（P08-02 起接上传绑定）；本项无界面改动。

### P07 阶段验收（2026-11-04 通过）

- 验收口径：按计划验收语——普通用户完成「制作订单查询技能 → 修改为先询问明细或摘要 → 校验 → 试运行 → 保存 → 新对话复用」；只有私人内容被保存、其他用户不可读；禁用影响新运行、历史记录可查。两层验证：pytest 覆盖映射（既有专项测试）+ 在线 E2E（真实 DeepSeek 网关、真实 DB2Rest 真值，HTTP 全链路）。
- pytest 覆盖映射：制作循环（起草→校验→修正→创建，含上限与如实收敛）= test_agent_skill_tools.py 13 项；页面读写路径（试运行/保存修订/运行详情与 ask_user 拒绝/隔离 403/停用）= test_user_skills_api.py 9 项；跨用户隔离另有 test_skills_crud 专项；对话内父子与问答 = test_skills_parent_child.py（含本次新增会话通道作答回归）；全套 388 passed（385 + 验收修复新增 3）。
- 在线 E2E（uvicorn + Worker + MySQL + DB2Rest + 真实模型，26 项检查全过）：普通用户对话内制作「订单存在性查询」→ 事件流 skill_validated(valid=True)→skill_updated(create)→run_finished，create 即修订 1 正式可用；改为先询问明细或摘要（草稿含 ask_user 选择节点，校验通过）；对话内试运行订单 30——子运行经 run_workflow 发起、waiting_user 浮出问题、答案经会话端点恢复、trial 成功且输出真值（2006-01-15、客户 27、运费 200.0、明细 2 行）；保存为修订 2（草稿清空）；新会话带引用前缀（P07-09）复用——formal 子运行成功、再答一问、助手给出业务结论；页面对话外试运行 ask_user 流程 422 诚实拒绝（提示在对话中运行，不产生运行行）；他人读详情/发起运行 403、清单与运行记录不含；停用后新运行 422（技能已停用）、历史运行（trial/formal）仍可查。验收后清理验收用户与技能，Provider 指针恢复模板。
- 验收发现并修复三处真实缺陷（12d8923）：① 纯要点式制作提示下真实模型写不出 schema 合法的 workflow.json（连续五轮校验全败，additionalProperties/缺字段/oneOf 多种失败）——authoring_prompt 内嵌完整合法样例（结构由回归测试锁定），模型改为"照结构改业务"，首次校验即通过；② additionalProperties 校验反馈只报数量不报字段名，模型无从修正——reason 点名多余字段（字段名是 schema 层事实，值不外泄）；③ 对话内 run_workflow 子技能运行命中 ask_user 时问题无处可答——会话快照只浮出会话任务自身问题，且子运行问题经会话答案端点会误入对话恢复（空线程上 invalid_interrupt 失败）；修复为快照补浮出等待子运行的开放问题、答案端点按运行种类分流（skill_run 走 skill_resume 在技能图/线程重放，确认题文本转 true/false）。
- 过程记录（操作层教训，非产品缺陷）：修复代码后须同时重启 API 与 Worker（首轮重跑仍败即因 Worker 进程持有旧提示代码）；在线 E2E 与全量 pytest 不可同时进行——两者共用 jobs 表，活动 Worker 会抢跑测试任务导致双向锁等待超时（先后出现 5 项假失败，停 Worker 后复跑 12/12 与全套 388 全过）。

### P07-09（2026-11-04 通过）

- 引用状态与消息合成（stores/chat.ts）：PendingSkillRef（skill_id/name/mode formal|draft/revision_no/version_label）存于对话工作区 store——跨页保存，技能页预选后回对话仍在；skillVersionLabel 统一版本口径（修订 N / 草稿（试运行））。后端消息契约不变（仍为纯 content），sendMessage 把引用合成文本前缀（（引用技能：name · 版本）+ 换行 + 正文），发送成功即消耗（失败保留可重试），消息历史自解释、助手可见显式引用。
- 输入区选择器（Composer.vue）：底部栏新增「选择技能」按钮与向上弹层——每次打开重取 GET /skills（对话里刚制作/启停的技能即时可见）；仅列已启用技能（停用不能发起新运行，如实不列出并在有停用技能时注明）；技能行右侧版本片：修订 N（current_revision_no 非空才有）与草稿（has_draft 才有），同技能同版本再次点击=取消引用。选中后输入框上方显示可移除引用标签（技能名 + 版本 + × 移除；再次选择即切换），标签不随草稿文本存取。
- 技能页入口改造（SkillsView.vue）：使用/对话修改不再新开对话——预选引用后回到当前对话（activeId 不变，URL 带会话 id 便于刷新恢复）：使用默认当前修订（无修订则草稿），对话修改有草稿选草稿、否则当前修订。不自动运行、不切换会话，诉求由用户在输入区确认后手动发送。
- 验证：前端 vue-tsc 全 workspace 通过、build 全 workspace 通过；后端未改（消息契约不变），全套 pytest 385 passed 复跑确认无回归。

### P07-08（2026-11-04 通过）

- 读取面（inspection.py）：list_all_skill_runs 跨技能聚合本人技能运行（新在前，上限 50；行含 skill_id/skill_name/conversation_id——技能名取自运行自带快照，技能删除后历史仍可查）；_run_row 增技能与对话上下文字段；详情重构为 _detail_payload 共用体（技能路径与全局路径同构），waiting_user 时附 open_question（user_questions 最新未决行：question_id/node_id/kind/question/options）。owned_skill_run_detail 不经过技能路径——归属=本人技能运行，否则 404。
- 路由：新 GET /api/user/runs（跨技能列表，P07-08 runs.py）；单运行详情复用既有 GET /runs/{run_id}（conversations.py）按 kind 分支——会话运行保持 P05-04 快照摘要语义不变，技能运行换 inspection 详情（修复方案：避免同路径双路由按注册序遮蔽）。答案仍经 POST /conversations/{id}/questions/{qid}/answers（详情返回 conversation_id 供前端定位，答案语义与对话内一致：提交即恢复执行）。
- 前端「运行记录」页（新路由 /runs/:runId?，RunsView.vue；图标导航第三入口启用）：左侧列表（技能名/状态徽标/模式·版本/时间，技能已删除如实标注）+ 右侧详情——头部名称与状态/模式/版本徽标、重新执行按钮（原输入与模式再创建运行；技能已删除禁用并提示；ask_user 流程被拒时如实展示服务端信息）；等待中运行展示原问题卡片并就地作答（choice 下拉、自由文本输入，提交经对话答案端点后继续轮询）；非终态 1500ms 轮询（上限 200 次，Worker 缺位提示）；输入/命中路径（节点链）/步骤表（顺序·节点·类型·状态·输入输出摘要·错误）/错误与输出 JSON。ChatView 与 SkillsView 挂载时同步 nav 激活态（此前从技能页返回对话导航高亮不符）。
- 验证：pytest 增 1 项（真实 MySQL，test_runs_listing_detail_and_open_question）——三运行跨技能聚合新在前（秒级时间戳显式错开）、行字段（source=draft/current_revision、skill_name、conversation_id）；waiting_user 详情返回原问题（question_id/question/options/inputs 回显）；非等待不带问题；删除技能后详情与列表仍可查（快照自足）；他人 404/他人列表空/不存在 404。fixture 运行清理补 user_questions（新 FK 路径）。前端 vue-tsc 全 workspace 通过、两应用 build 通过。全套 pytest 385 passed。

### P07-07（2026-11-03 通过）

- 管理端点（api/user/skills.py）：PATCH /skills/{id}（改名/启停，name 与 status 至少一项，status 枚举校验 422；同一事务内先 rename 后 set_status）、DELETE /skills/{id}（删除前置归属校验再级联，404 语义与工具一致）、POST /skills/{id}/copy（复制修改——当前修订文件集复制为本人新技能，storage.create_skill 后写同内容草稿：修订 1 = 复制内容、草稿起步，对话修改/试运行/保存走已有通路；新名缺省「原名 副本」，同名 409）。三者与 manage_workflows 工具同一 crud/storage 服务。inspection 增 revision_files_for_copy（读修订全部文件内容）。api-client 增 patch 方法与 updateSkill/deleteSkill/copySkill 封装（UpdateSkillResult/CopySkillResult 契约）。
- 前端「我的技能」页（新路由 /skills/:skillId?，SkillsView.vue）：左侧列表（名称/可用·停用徽标/草稿与修订号/更新时间）+ 搜索（名称本地过滤）+ 来源筛选（全部/有草稿/已保存/已停用）+ 计数；右侧详情——头部名称、状态与草稿徽标、修订号/展示版本，操作区：使用（新开对话；P07-09 输入区技能选择落地前的入口）、对话修改（新开对话）、复制修改（成功后列表刷新并选中新技能）、启停（停用注明不影响历史运行只影响新运行）、改名（行内表单）、删除（两步确认，级联修订/文件/草稿的如实提示）；修订历史表（修订号/展示版本/文件数/大小/保存时间，当前行标记）与文件内容（SKILL.md/workflow.json 视图切换 + 文件清单）。选中技能进路由，刷新/分享可恢复；操作结果行内提示（成功绿/失败红，服务端 message 如实展示）。图标导航「我的技能」入口启用并跳该路由（此前为占位）。
- 验证：pytest 增 1 项（真实 MySQL，test_my_skills_manage_endpoints）——改名+启停一次到位与幂等、同名（同所有者）409、status 非法/空请求 422；复制缺省名「原名 副本」与显式名、复制结果 has_draft/修订 1/文件清单、同名复制 409；删除级联（技能与修订清空、他人技能不受影响、再读 404）；他人 403 与不存在 404 覆盖三个写端点。前端 vue-tsc 全 workspace 通过、两应用 build 通过。全套 pytest 384 passed。

### P07-06（2026-11-03 通过）

- 保存端点（api/user/skills.py）：POST /skills/{id}/revisions 与对话 save_revision 工具同一 crud.save_revision_from_draft 服务——必过统一校验（真实工具契约全图校验），通过即保存新个人修订、清空草稿并移动当前指针，本人即可使用（无需上传或管理员发布）；校验未通过 400 app_error（问题清单内嵌 message，节点/配置路径随文），草稿保留回对话修正；无草稿 404。display_version 可选（字符串、去空白、空串归 None），非字符串 422 进入服务前拒绝。
- 前端（RightPanel footer）：保存修订按钮（主操作，仅未保存草稿存在时可用，无草稿时禁用并提示在对话中修改产生草稿后可保存；试运行降为描边次操作）。保存成功后全量刷新技能——头部徽标从"未保存草稿"回落"个人修订 N"、定义来源回落当前修订、修订历史与差异对照随之重算，并提示"已保存为个人修订 N，本人即可使用"；失败在 footer 如实展示服务端校验信息并提示回对话继续修正。草稿与已保存两态持续由徽标/来源切换/差异缺省对照区分。
- 验证：pytest 增 1 项（真实 MySQL，test_save_revision_endpoint_and_guards）——无草稿 404；坏草稿（entry 指向不存在节点）保存 400 app_error 且 message 含"未通过程序校验"、草稿保留、修订数不变；display_version 非字符串 422；合法草稿保存 → 修订 2、指针移动、草稿清空、display_version 去空白；摘要 has_draft=False/revision_no=2 与修订历史 [2,1] 如实反映已保存状态；他人 403、不存在技能 404。前端 vue-tsc 全 workspace 通过、两应用 build 通过。全套 pytest 383 passed。

### P07-05（2026-11-03 通过）

- 页面发起运行 API（api/user/skills.py）：POST /skills/{id}/runs（202）与对话 run_workflow 工具同一 runner.create_skill_run 服务——同输入校验、同快照锁定（trial 有草稿固定草稿快照、不改已保存修订）、同 Worker 执行队列；body 校验 inputs 必为对象、mode 缺省 trial。页面路径无对话上下文：流程含 ask_user 节点在事务内拒绝（等待回答无提交通道，提示在对话中运行——P07-08 运行详情页再补答案通道），回滚连带清除已建的运行与任务行，不产生孤儿。GET /skills/{id}/runs/{run_id} 返回运行详情：摘要行 + inputs/output/error + 快照元数据（skill_id/skill_name/source/revision_no/display_version）+ 步骤明细（RunStep 按 order_index 排序，含 input_summary/output_summary/error）；归属校验在服务层（非本人或不属于该技能统一 404）。
- 前端（RightPanel 流程标签试运行卡片）：按 inputs_schema 渲染输入表单（boolean 复选框、integer/number 数字输入、string 文本），提交前类型收敛（布尔取复选值、整数 Math.trunc、数字 Number、字符串 trim；必填空值就地报错不发起）；发起后乐观展示受理结果，1500ms 轮询运行详情（上限 200 次，终态 succeeded/failed/cancelled 停止），终态到达刷新运行列表并把执行对照自动切到新运行；结果区含模式/状态/来源徽标、步骤序列（节点类型标签 + 输入输出摘要 + 错误）、输出 JSON 与等待提示（注明含排队与运行时间，长时间无进展需确认 Worker 在运行）。来源徽标如实区分"草稿快照（不改变已保存修订）"与修订号；含 ask_user 节点的流程禁用试运行入口；切换技能/来源重置表单与轮询，卸载清理定时器。
- 验证：pytest 增 1 项（真实 MySQL，test_page_run_create_detail_and_guards）——trial 受理 202（source=draft、revision_no=None，当前修订与修订计数不变）；模拟完成后详情返回输入回显、步骤顺序与 output；formal 快照 source=current_revision；ask_user 流程 POST 422（错误信息含"用户交互"）且不落运行行；他人 403、不存在 404。前端 vue-tsc 全 workspace 通过、两应用 build 通过。全套 pytest 382 passed。

### P07-04（2026-11-03 通过）

- 检查视图服务（backend/app/modules/skills/inspection.py，只读、与 storage/crud 同层归属语义）：list_skill_runs 按技能聚合本人运行（新在前，上限 50）——修订运行经 skill_revision_id ∈ 本技能修订关联，试运行（草稿快照）经快照内 skill_id 以 MySQL JSON 路径查询关联；行含 status/mode/source/revision_no/executed_path/error_code/时间。revision_diff 计算两个内容版本（draft 或任一修订 ID）的差异：业务摘要（workflow 结构变化——节点增删改/入口变更/输入字段增删改与必填转换/工具依赖增删）+ 文件差异（unified diff 文本与行数统计，单文件 400 行、全包 50 文件、单行 2000 字符封顶，截断如实标记）；缺省对照为制作中视角（有草稿：当前修订→草稿；无草稿：前一修订→当前修订，首个修订对自身对比差异为空）。draft_files_of/read_draft_file/read_draft_workflow 供草稿来源视图（无草稿 404，路径白名单外与不存在统一 404）。
- API 增补（api/user/skills.py）：GET /skills/{id}/runs?limit=、GET /skills/{id}/diff?from=&to=（from 为关键字经 Query alias）；既有 workflow/files 端点增 source=draft 参数（与 revision_id 互斥，草稿内容直读）。
- 前端（RightPanel 三标签增强）：流程页定义来源切换（有草稿默认草稿=制作中视角，说明/原始配置随源切换）；执行对照——该来源匹配的运行下拉（草稿配 draft 快照试运行、修订配同修订号正式运行，新在前），选中后命中节点绿底、未执行节点淡化、分支按执行路径标"走过"（目标=路径上出发节点的下一跳），无运行保持纯定义视图；修改标签改为业务摘要（增/删/改/信息行分色）+ 文件差异（变更徽标、行数计数、展开着色 unified diff），对照双方可选 草稿/任一修订；校验问题"定位节点"按钮跳流程预览并滚动闪烁高亮该节点（data-node-id 定位，2.4s 后回落）。修正初始化时序：selectedRunId 声明前移，避免 immediate watch 触达 TDZ。
- 验证：pytest 增 2 项（真实 MySQL）——运行列表（正式+试运行双关联、新在前、执行路径与 error_code；created_at 秒级精度下显式错开时间戳使排序可确定断言；草稿来源 workflow/files 与当前修订区分；弃草稿后 source=draft 404；他人 403/不存在 404）与内容差异（无草稿单修订空差异、草稿缺省对照的业务摘要字段与文件差异、存修订后显式 rev1→rev2 与缺省视角、draft 引用失效 404/未知修订 404/他人 403）。运行行清理入 fixture（jobs/task_notifications/run_events/run_steps/runs 先于用户删除）。前端 vue-tsc 全 workspace 通过、两应用 build 通过。全套 pytest 381 passed。

### P07-03（2026-11-03 通过）

- 技能成果入口（前端）：对话正文在该运行的过程组后展示技能成果卡片（SkillArtifactCard——名称、草稿/个人修订状态、查看技能入口），数据来自 skill_updated 事件；每技能取该运行最新事件视图。首次实时生成自动展开右侧工作区（每会话仅一次，用户关闭后不自动重开；刷新回灌只在面板已开且无选中时跟随最新，不强制打开）。
- 事件通道（后端）：manage_workflows 在 create/save_draft/save_revision 成功后发 skill_updated、validate_workflow 每次返回校验结果发 skill_validated（含 valid/issues/truncated）——均发往所在运行的事件流（task_id=run_id），执行器事务 commit 后经 records.emit_event 独立短事务发送，发送失败不影响工具结果；负载过滤 None 键。事件随既有 SSE 推送与事件页游标回灌，前端刷新后成果与校验结果可恢复，无需第二通道。
- 用户技能只读 API（backend/app/api/user/skills.py，5 端点）：列表（crud.list_skills）、摘要（storage.skill_summary，含 has_draft 草稿标记）、修订列表、解析后 workflow（read_workflow）、单文件内容（read_file）——全部会话鉴权 + 本人归属（他人 403、不存在 404、路径白名单外 404 不给可探测边界信息）。
- 右侧工作区三标签（RightPanel 重写，选中 chat.activeSkillId 驱动）：流程（子视图切换：预览=输入规范摘要 + 四类节点定义序列，含入口标记、类型标签与分支目标；说明=SKILL.md；原始配置=workflow.json 原文）、修改（当前状态=草稿或个人修订 N + 修订历史列表含当前标记；文件差异在 P07-04 接入）、校验（最新一次 skill_validated：通过横幅或 issue 列表——code/节点/原因/fix_hint，供继续对话修正）。头部名称 + 保存状态徽标，320–640px 拖拽调宽保留；空态/加载/错误占位齐全。
- 验证：pytest 增 4 项（真实 MySQL）——test_user_skills_api.py 3 项（读取形状与白名单外路径 404、has_draft 反映草稿、隔离：他人 403/空清单/不存在 404/未登录 401）；test_agent_skill_tools.py 1 项（对话路径事件顺序 skill_validated×2 → skill_updated×3 与负载内容、无 emit_run_id 时零事件、合成 run_id 适配 task_id String(36) 长度）。前端 vue-tsc 全 workspace 通过、两应用 vite build 通过。全套 pytest 379 passed。

### P07-02（2026-11-03 通过）

- 制作循环落地（组合 P07-01 工具）：描述需求 → 模型起草文件集 → validate_workflow 程序校验（结构化 issue 含 fix_hint）→ 按提示修正 → 重校验 → 通过后 create 新建 / save_draft+save_revision 修改。系统提示新增制作段（skills.prompt.authoring_prompt，P07-02 起 agent_runner._initial_state 与可用技能列表一同注入）：循环纪律（不足需求先 ask_user 追问）、文件规范（路径白名单/必选文件/单文件与全包上限——数值运行时取自 storage 与 skill_tools 常量插值，单一事实来源不复制字面量）、workflow.json 要点（四类节点/引用语法/仅 query_database 真实契约/有限图）与上限行为说明。
- 次数上限（SkillAuthoringGuard，_build_app 创建、validate 与 manage 执行器共用）：校验=validate_workflow 调用（各 5 次）、模型修正=create/save_draft 文件集提交（含被服务拒绝的尝试，各 5 次）；超限不是异常——作为该调用的结果回填（validation_limit_reached / correction_limit_reached）并指示停止修改、如实汇报，与提示配套；参数错误不占额度；读操作（list/summary/read_*）不受限。作用域=一次图执行段（与 P05-07 预算按段重置同一决策：每次重置需用户交互驱动，模型无法自行刷新预算）；全局兜底仍是 AgentLimits.max_tool_calls（5+5 留余量给 query/ask_user）。
- 验证：pytest test_agent_skill_tools.py 增 5 项（真实 MySQL + 脚本化 agent 图）——守卫额度（校验第 6 次/提交第 6 次结构化拒绝、参数错误不占额度、读操作不占额度）、制作闭环（坏图校验出 issue → 修正 → valid → create 落库 revision 1，逐轮 ToolMessage 断言）、校验上限收尾（模型收到 limit 错误后自行总结 STOP_COMPLETED 非 tool_limit 强停、零落库）、修正上限收尾（绕过校验硬 create 5 次全拒后 correction_limit_reached 如实收尾、零落库）、提示段内容（上限数值/文件规范/真实工具契约来自常量插值）。全套 pytest 375 passed。

### P07-01（2026-11-03 通过）

- 工具接入（app/modules/agent/skill_tools.py）：manage_workflows / validate_workflow 两工具 Schema 与执行器接入 Agent——build_tool_schemas 汇总为 5 工具（query_database/ask_user/run_workflow/manage_workflows/validate_workflow；run_workflow 系 P06-10/11 已接入，本项补齐技能管理面），延迟导入 skill_tools 避免循环依赖（skills 契约注册表导入 tools）。agent_runner._build_app 的 tool_executors 同步接线（VALIDATE_TOOL/MANAGE_TOOL）。
- validate_workflow：纯校验、零状态变更（实测执行后无技能/修订行产生）。把保存路径的文件集检查改为非快速失败逐项收集（validate_files_structured），与统一校验器（validate_workflow，真实工具契约）的结果合并为同构 issue 列表（code/node_id/config_path/reason/fix_hint，结构同 ValidationIssue.as_dict）——模型据此可定位修正；单次返回上限 20 条，超出标记 truncated。
- manage_workflows：本人技能全生命周期 12 个 action（list/summary/read_file/read_workflow/create/save_draft/discard_draft/save_revision/list_revisions/rename/set_status/delete），与页面共用 skills 服务（storage/crud）——修改流程即 save_draft（草稿只做文件限制，坏图可存）→ validate_workflow → save_revision（必过全图校验，坏图被拒且不产生修订）；AppError（归属/不存在/冲突/校验拒绝）统一转结构化错误结果回填循环继续，不中断对话。每调用独立短事务（成功 commit / AppError rollback），无 interrupt；技能循环次数由 AgentLimits.max_tool_calls 兜底。
- 验证：pytest test_agent_skill_tools.py 5 项（真实 MySQL）——Schema 汇总与 action 枚举完整、validate 结构化 issue（合法通过/entry_missing 定位修正提示/缺必选文件/参数错误）且零状态、manage 经执行器完整生命周期（新建必过校验→查看读件→坏图草稿可存但存修订被拒→修正后存修订 2 且修订 1 不变→历史/改名/启停幂等/删除）、归属（他人读写删一律 permission_denied、清单不可见）、循环级回填（validate 结果以 ToolMessage 进第 2 轮模型输入，脚本化 agent 图实测）；test_agent_tools.py Schema 断言同步 5 工具。全套 pytest 370 passed。

### Worker 执行异常路径健壮性修复（2026-11-04 通过，提交 4274b96）

- 缺陷来源：上一会话遗留的演示 Worker 与测试清库碰撞（model_calls 外键失效）后，任务行被外部删除；run_worker_once 的 except 分支访问回滚后已过期的 Job 实例属性（job.id/job.ownership），ObjectDeletedError 逃逸出错误处理杀死 Worker 循环。修复：领取后立即固化 job_id/ownership/kind/run_id 标量，错误路径不再依赖过期实例刷新；_converge_orphaned_run 改收 run_id 标量。scheduler.release_or_fail 本就对已删行返回 lost（session.get None 分支），无需改动。
- 回归：pytest test_worker.py 2 项（真实 MySQL）——执行器异常且任务行仍在 → attempt 1 重排队 requeued（last_error 落库、claimed_by 清空）；执行器异常且任务行被外部会话删除提交 → 处置 lost，不抛出。队列现状核对：无 running 残留任务，无遗留 Worker 进程。

### P06 阶段验收（2026-11-03 通过）

对照计划 §3 P06 验收清单逐项核验。分支/校验类由 363 项 pytest 覆盖（真实 MySQL + 真实 DB2Rest 网关），父子链路另做在线验证（真实 DeepSeek 兼容网关 + 真实 DB2Rest + Worker，HTTP API 驱动，非脚本化模型）：

- 分支执行：存在/不存在（test_skills_runner 全量断言输出/步骤/路径，在线另见下）；摘要/明细（明细 test_selection_ask_resume_details_branch 经 order_details 引用绑定；摘要 test_skills_parent_child 两级等待收敛）；拒绝（确认节点 on_reject 分支）；取消（等待取消幂等 + 会话停止传播父子 + 直接取消子运行唤醒父任务）。
- 拒绝非法配置（校验器套件 57 项）：跨分支无效引用（test_branch_join_requires_reference_to_dominate_every_incoming_path 及 invalid_reference 组）、循环（test_cycle）、非法工具（test_forbidden_tools_cannot_be_workflow_business_nodes——run_workflow/manage_workflows/upload_skill/ask_user/execute_sql 均拒绝，业务节点仅允许注册的 query_database）。递归为结构性不可能：run_workflow 本身是流程业务节点禁用工具，子运行无法再派生技能运行或对话任务。
- 重复工具调用不重复创建子运行：同调用键查回原子运行/异键异子运行（直接断言）+ 全流程唤醒重放后仅一个子运行（图内重放路径）。
- 改技能不影响已启动运行：存新修订不影响等待中运行（按启动快照恢复）；删除技能（级联修订/文件）后等待中运行仍恢复完成。
- 在线验证（真实模型调用 run_workflow，P06-10/11 全链路）：验收用户 + 技能「订单存在性查询」（查订单存在性，输出客户/日期/运费或不存在）——① 存在分支：模型按系统提示的技能列表正确发起 run_workflow（参数 skill_id/inputs 全对），父任务事件序列 run_started → tool_started(run_workflow, call_id+child_run_id) → run_finished，子运行步骤 lookup→check→found 全 succeeded，输出 {mode: found, id 30, 2006-01-15, customer 27, shipping_fee 200.0} 与 P05 验收真值一致（Company AA），父任务原样引用子运行输出收尾，waiting_on_run_id 清空；② 不存在分支：强制经技能查订单 999999，子运行路径 [lookup, check, missing]、输出 {mode: not_found}，父任务如实转述；③ 诚实失败传播（意外收获）：首版技能误写目录外字段 freight，子运行终态 failed（query_invalid，节点 lookup），错误信封回填后模型如实报告技能失败原因并改用直查补全真值，未编造数据——运行失败与对话失败的分层收尾符合设计；静态校验不查目录字段名、运行时契约复验兜底为既定行为（P06-03/04）。附注：其中一轮模型自主改用直查回答（未调技能）并如实说明，属模型自主性非缺陷；验收中途一处会话停止实测即时取消（cancelled、无子运行）。
- 全套 pytest 363 passed（P06-05 起 36 项新增：技能存储/CRUD 17 + 运行器 12 + 父子链路 7；校验器 57 项为 codex 预集成套件）。

### P06-10 / P06-11（2026-11-03 通过）

- 父子关联与调用幂等键：迁移 d9f1a3c5b2e4（已 upgrade）给 runs 加 parent_call_key，与 parent_task_id 组成唯一约束 uq_runs_parent_call——同一父任务内同一工具调用只对应一个子运行；agent 工具协议升级为三参执行器（工具名、参数、调用 ID，agent.loop.ToolExecutor），run_workflow 执行器（agent.tools.make_run_workflow_executor）以 (父任务, 调用 ID) 经 skills.runner.find_or_create_child_run 查回或创建子运行（并发重放由唯一约束兜底查回），同一调用重放不创建第二个子运行；创建被拒（技能停用/不存在/输入不合法/他人技能）返回结构化错误作为该调用的结果，循环继续不中断。
- 停泊与唤醒（不占执行槽）：run_workflow 以 interrupt 暂停父任务（载荷带 child_run_id，无 question 键，与 ask_user 等待区分）；agent_runner._park_or_inline_child 在父行锁下判定——子运行未终态则父任务置 waiting_user + waiting_on_run_id（停泊，发布 tool_started 关联事件），已终态则父任务抢占恢复权内联 Command(resume=终态信封) 继续收敛（竞态：唤醒任务到场发现 interrupt 已消费让位 parent_active）；子运行终态（_finalize/_fail/_finalize_cancelled）经 wake_parent 幂等入队 conversation_resume（幂等键 child-wake:{child_run_id}），_execute_child_wake_job 在父行锁下消费恢复；崩溃窗口由 start_conversation_run 对账关闭（停在子运行 interrupt 的父任务重走停泊判定，子运行已终态即内联恢复）；恢复时段预算照常按段重置（不含子运行等待时间）。
- 终态信封回填（P06-11）：child_result_envelope 按子运行终态构造 {child_run_id, status, output|error}——成功带最终输出、失败带错误信封、取消只有状态；原样回填 run_workflow 工具调用的 ToolMessage，运行 ID 与调度成功不解释为业务执行成功；子运行失败/取消是工具结果不是对话失败，父任务收到信封后如实收尾。
- 取消语义：技能运行器节点边界发现 cancel_requested_at 即抛 SkillRunCancelled 收敛 cancelled（不是失败；终态幂等、开放问题作废、唤醒父任务），start/resume 任务入口先对账取消请求（崩溃窗口补偿）；会话停止传播复用 conversations._cancel_child_runs（父任务与未终态子运行一并取消，waiting_user/queued 直接终态、running 落请求待节点边界收敛），终态取消同时清空 waiting_on_run_id；直接取消等待中的子运行（answers.cancel_run 路径）提交后幂等唤醒父任务（函数级导入避免环依赖）。
- 会话串行修正：submit_message 与 _active_run 的活动任务查询加 kind=conversation_task 过滤——子运行虽带 conversation_id 血缘但由父任务管辖，不构成会话级串行约束（否则同秒创建的子运行会被误认作会话当前任务）。
- Agent 侧技能暴露：skills/prompt.skills_prompt 生成系统提示的可用技能段（enabled 且有当前修订；id/名称/SKILL.md 首个非空行，上限防膨胀，无技能不注入）；agent_runner._build_app 接入 run_workflow 执行器，_initial_state 系统说明拼接技能段。
- 验证：pytest test_skills_parent_child.py 7 项（真实 MySQL + 真实 DB2Rest 网关 + 脚本化 agent 模型）——全流程成功（父停泊 waiting_user+waiting_on_run_id+tool_started 事件、系统提示含技能列表、子运行成功后唤醒回填成功信封、全程仅一个子运行、等待指针清空）、调用键重放查回原子运行（同键同子运行、异键异子运行）、创建被拒结构化错误回填且不产生子运行、子运行诚实失败（网关不可用错误码信封回填、无 output 键、父对话如实完成）、子运行 ask 两级同时等待（孙问题经 accept_skill_answer 生效后逐级收敛完成）、会话停止传播（父子均 cancelled、run_finished=cancelled 双事件、孙问题失效、残留唤醒空转不复活）、直接取消子运行唤醒父任务（cancelled 信封回填、对话收尾）；相关既有测试同步更新（三参执行器签名、工具 Schema 集合含 run_workflow）；全套 pytest 363 passed。

### P06-08 / P06-09（2026-11-03 通过）

- 编译执行（app/modules/skills/runner.py）：workflow.json 的 tool/condition/ask_user/output 节点编译为 LangGraph 图（build_app：节点工厂闭包持运行上下文；条件路由复用 evaluate_condition，选择按选项值路由，确认按 on_accept/on_reject）；参数绑定复用校验器 resolve_value（绑定失败是运行错误 binding_failed，不产生空结果）；工具执行复用 P01-04 唯一入口 run_query_database——每次执行前按当前契约复验参数（contract_mismatch）+ get_actor_scope 授权复查（actor_unavailable），网关类错误按稳定错误码回传（query_gateway_unavailable 等），终态失败不伪造输出。
- 运行锁定（P06-08）：迁移 c8e6f2a4b1d9（已 upgrade）给 runs 加 skill_snapshot/executed_path——快照含文件集、流程定义、协议版本、执行器版本（skill-executor/1）、声明的工具契约版本与内容哈希；加载时与当前注册表对账（contract_incompatible/executor_incompatible fail-closed）。实测改技能（存新修订）与删除技能（级联修订/文件）均不影响已启动运行——等待中运行按启动快照恢复完成。
- 正式与试运行（P06-09）：create_skill_run 统一入口（页面 API 与 Agent 工具共用服务）；formal 锁定当前修订（快照哈希与修订哈希一致性校验），trial 优先草稿快照（skill_revision_id 为空、source=draft，不改已保存修订）；新运行（含试运行）要求技能 enabled；输入按流程 inputs_schema 校验拒绝创建；两种模式同一执行逻辑与权限。Worker 分发新增 skill_run/skill_resume（worker.execute_job）。
- 步骤/路径/输入/输出/错误落库：复用 P02 record_step（扩展 input_summary，插入与原地更新都支持）与 set_run/fail_run_with_error/emit_event/event_exists；节点守卫统一把 SkillRunError 收敛为 failed 步骤行（错误码随行）；executed_path 按执行顺序落 runs（等待/终态/失败时持久化）。
- 问题与恢复（复用 P02 组件）：ask_user 先幂等落问题行（run+node+序号，question_id 为 run_id+节点/序号哈希，≤64 列宽）再 interrupt；选择/确认/信息三类答案规范（选项值/布尔/受限 response_schema）；accept_skill_answer 同事务置 answered + 入队 skill_resume（幂等键 skill-resume:{question_id}，并发双提交按幂等键兜底收敛 duplicate/冲突）；确认动作先绑定成快照存问题行（确认什么就执行什么），同意后经同一工具通道执行（契约复验 + 授权复查），动作名不在注册表即 unknown_action fail-closed（确认元数据不是任意动作派发通道）；未定义 on_reject 却被拒绝 → reject_unhandled 诚实失败；取消复用 answers.cancel_run。恢复对账同 P02-05 语义（已停 interrupt 收敛 waiting_user、图已完成收敛 succeeded、答案已消费不重复推进、无效 interrupt fail-closed、running 崩溃窗口按 checkpoint 收敛）。
- 验证：pytest test_skills_runner.py 12 项（真实 MySQL + 真实 DB2Rest 网关，订单 30 锚点真值对照）——存在/不存在分支（输出/步骤/路径/输入/哈希/快照全量断言）、创建门禁（输入校验/他人拒绝/停用拒绝含试运行）、试运行草稿快照且不改修订、启动任务重放幂等（不重复记步骤）、改修订不影响已启动运行、删除技能后等待中运行仍恢复完成、选择问答全链路（非法答案拒/同答案幂等/异答案冲突/他人拒答/事件序列）、等待取消（问题失效/不可再答/重复取消幂等/run_finished=cancelled）、确认同意执行注册动作且拒绝走 on_reject、网关不可用诚实失败（错误码回传、无伪造输出、失败步骤行）、unknown_action fail-closed、information 答案结构校验与回填；全套 pytest 356 passed。

### P06-07（2026-11-03 通过）

- 草稿（迁移 b7d2e4f1a9c3 已 upgrade）：技能行可变 JSON 列 draft_files/draft_updated_at——草稿允许不完整文件集与未过图校验的 workflow（仍受路径白名单/类型/数量/大小限制），不产生修订行、不动当前指针；save_revision_from_draft 把草稿正式保存（完整文件集 + 真实契约全图校验），成功后清空草稿（草稿与已保存修订是两种状态）；无草稿保存报错，discard 幂等。
- CRUD：list_skills（本人清单：名称/状态/草稿标记/当前修订摘要，更新时间倒序，归属过滤）、list_revisions（修订历史不含内容、当前标记）、rename_skill（同所有者唯一、跨所有者不冲突）、set_skill_status（enabled/disabled 幂等，只影响新运行）、delete_skill（技能行锁 + 级联修订/文件/草稿；历史运行自 P06-09 起用运行自带快照，不依赖技能表；P08 共享版本为独立表不受影响）。所有写操作经 ensure_owned 归属校验。
- "已安装版本修改时复制为个人技能"：存储层已预留 source_repository_version_id 通路（create_skill 参数），仓库安装记录在 P08 落地后接线，本项不预先实现仓库表。
- 验证：pytest test_skills_crud.py 3 项（真实 MySQL）——草稿生命周期（不完整草稿可存、限制仍生效、缺 workflow 的草稿正式保存被拒、成功保存清草稿移指针、无草稿报错、discard 幂等）、清单与历史（归属过滤、草稿标记、他人拒读）、改名/启停/删除（重名冲突、幂等、他人拒绝、级联清理且他人技能不受影响、再删 404）；全套 pytest 344 passed。

### P06-01 ~ P06-04 接入审查（2026-11-03 通过，代码为 codex 预集成）

按 codex-handoff 接入步骤审查已合入主线的校验器（workflow_validation，8a9a21a/b45e8c5 合并），替代再次合并：模块纯离线（无数据库/执行/联网导入）、无 eval/exec/脚本执行；workflow.schema.json 版本化（schema_version 1.0）覆盖 tool/condition/ask_user/output、输入规范、依赖、入口、路由与输出；受限引用仅 inputs#/steps.<id># + JSON Pointer（~0/~1），literal 包装，缺失路径绑定错误不隐式转空；条件运算符（eq/ne/gt/gte/lt/lte/in/exists/all/any）带类型与空值规则，大小比较仅数值不隐式转换；图检查含节点唯一、入口/边目标、无环（拓扑）、可达、每条可行路径能结束、工具依赖白名单与路径引用有效性（全路径先完成判定）；错误带错误码/节点 ID/配置路径/原因/修正提示；用户 Schema 限白名单关键字（无 $ref/远程引用）、诊断不含实际值。主线全套测试含校验器 115 项（P04-08 起 260 passed → P05 后 314 passed）。接入步骤 1 的"正式 query_database 输入/输出 Schema、版本"由本次 contracts.py 落地（见 P06-05）。

### P06-05 / P06-06（2026-11-03 通过）

- 表与迁移（a1f5c8d3e2b7 已 upgrade）：skills（归属唯一用户、展示名同所有者唯一、status 启停、current_revision_id 指针、source_repository_version_id 来源列）、skill_revisions（不可变：只插入；同技能 revision_no 递增、协议版本/workflow_id/展示版本/content_hash/文件数与字节数）、skill_files（修订+路径唯一，MEDIUMTEXT 文本）。指针外键建表后 ALTER 添加（与修订表外键循环）。
- 正式工具契约（app/modules/skills/contracts.py，接入审查步骤 1/2）：query_database 契约与 P01-04 适配层一致——datasource 固定 demo-business（const）、资源名限目录可用项（enum）、limit/offset 上限一致、输出信封 status/data/page（required + additionalProperties=false）；ask_user 无统一参数 Schema（答案规范在各节点 response_schema）；contract_version "1"。完全替换校验器默认演示目录。
- 存储服务（storage.py）：文件集校验（必选 SKILL.md/workflow.json、单文件 64KiB/1MiB/256KiB、references ≤8、总数 ≤11、总字节 ≤2MiB、NUL 拒绝、examples/workflow JSON 结构与 schema_version/id 规则）+ 保存时统一校验器全图校验（真实契约，错误码@配置路径随异常返回，模型与页面同源；run_graph_checks=False 供草稿场景）；修订不可变（create_skill/save_revision 只插入新修订与文件行，技能行锁内 revision_no 递增 + 指针移动原子完成）；内容哈希 = 路径排序 + 内容 sha256 链。
- 路径边界（P06-06）：白名单即边界——仅 SKILL.md/workflow.json/examples.json/references/<名>.md|txt（名首字符字母数字、≤64 字符、无深嵌套）；绝对路径、Windows 盘符、反斜杠、./.. 段、控制字符、白名单外扩展在规范化时拒绝；库内存储无真实符号链接，路径文本规则覆盖绝对/穿越/链接形态。
- 受限读取：归属校验（ensure_owned 语义）；skill_summary 先摘要（元数据 + 文件清单路径/大小，不含内容）；read_file 按需读单文件，白名单外与不存在同样返回"不存在"（不提供路径探测通道）；read_workflow 直接返回解析后的流程对象；未注册任何通用文件工具。
- 验证：pytest test_skills_storage.py 27 项（真实 MySQL）——不可变修订与指针、同名冲突/跨所有者、路径拒绝矩阵 16 例、读取探测 404、必选/空白/大小/数量/总字节限制、workflow 结构 4 例、统一校验接线（断头路 target_missing、坏资源 schema_invalid、坏数据源、草稿态跳过图校验）、归属与摘要/历史修订读取；全套 pytest 341 passed。

### P05 阶段验收（2026-11-03 通过）

对照计划 §3 P05 验收清单逐项核验，全部在正式 UI（user-web 5173）+ 真实 DeepSeek 兼容网关 + 真实 DB2Rest/MySQL 链路执行，回答内容与数据库侧 probe 真值逐项对照：

- 正式 UI 查询 30 号订单：新建会话提问 → 过程行实时推进（SSE）→ 回答与真值一致（客户 Company AA/客户 ID 27、下单日期 2006-01-15、明细 34:100×14=1,400 与 80:30×3.5=105、商品小计 1,505.00、含运费合计 1,705.00 全对）；执行中整页刷新后过程组与回答完整重现、消息不重复。
- 缺参时回答 + 选择明细或摘要：无订单号提问 → ask_user 文本追问（表单无预选）→ 回答订单号 → choice 选项问题"明细或摘要"（不预选）→ 选"明细" → 回复与真值一致（订单 36：NWTSO-41 Clam Chowder 200×9.65=1,930、Company C、运费 7、合计 1,937）；问题卡片已答高亮、输入区表单收起，全程无需刷新。
- 刷新及 API/Worker 重启后继续：等待态——重启 API 与 Worker 后整页刷新，操作表单唯一重现，提交答案后执行恢复完成（等待期零模型调用，P05-03 语义）；执行中——真实强杀 Worker（任务树终止，运行仅 run_started）→ 新 Worker 租约接管 → LangGraph checkpoint 续跑 → succeeded，回答与真值一致（Company C 三单 1,930/620/0、合计 2,550，并如实提示订单 81 明细数量为 0 的数据异常）。
- 数据库不可用如实展示失败：停止 DB2Rest 容器后提问 57 号订单 → 两次工具调用均收到 query_gateway_unavailable 结构化错误回填 → 回答如实说明"查询失败/网关不可用/并非无数据或超出授权"，未编造任何数据；恢复 DB2Rest 后同会话重查 → 表头（Company AA、2006-04-22、运费 200.00、税费 0.00、状态 0）与真值一致，明细 0 行如实说明"商品金额小计无法计算、总金额无法给出"，不虚构数值；界面经 SSE 实时呈现两轮结果。
- 验收过程中发现并修复一项真实缺陷（提交 cee4897）：对话任务成功收尾时终态落库与 run_finished 事件发布是两个事务，强杀落在中间会永久丢失该事件（客户端从事件推导终态，刷新后过程组停"已提交"）——新增 Worker 空闲对账 reconcile_run_finished_events 补写 succeeded/cancelled 运行缺失的 run_finished（NOT EXISTS 反连接、status 以运行行为准、幂等），补回归测试后全套 pytest 314 passed；在线实测强杀产生的缺口运行经对账自愈（"已提交"→"已完成"）。

### P05-08（2026-11-03 通过）

- 会话列表与待回答标记（既有能力核验）：列表载荷含 active_run 状态与 open 问题数（P05-03），左侧列表实时呈现——SSE 关键事件（run_started/user_question/run_finished/error）后 refreshAfterEvent 重取快照并刷新列表，待回答标记（待回答徽标 + "等待你回答"状态）在提问落库后无需刷新即出现，回答后随快照消失。
- 阅读时暂停自动滚动与"回到最新"入口（本次新增，ChatPanel）：底部跟随改为 stickyBottom/hasNewContent 两态——用户在底部（距底 <80px）时新内容自动跟随；向上阅读暂停跟随（滚动位置保持不强拉），新内容到达点亮底部居中浮动入口（"新内容"高亮态，aria-label="有新内容，回到最新"；无新内容时为"回到最新"常态），点击回底并恢复跟随、入口消失；切换会话从底部开始并重置跟随（旧会话阅读位置不带入新会话）。
- 输入法 Enter（既有能力核验，Composer）：keydown 判定 event.isComposing——输入法组合中的 Enter 仅确认候选不发送（草稿保留、消息数不变），组合结束后的普通 Enter 正常发送（Shift+Enter 换行不变）。
- 刷新不重复（既有能力核验）：等待回答会话整页刷新后消息条数与发送数一致（无重复）、操作表单唯一重现、无误报断连；切换会话往返后历史完整恢复。
- 验证：npm typecheck（user-web + api-client）0 错误；本项无后端变更，后端套件沿用 313 passed 基线；真实 UI 在线验证——IME 组合 Enter 不发送/普通 Enter 发送对照、缺参任务提问后列表待回答标记实时出现、等待态刷新表单唯一且消息 11 条无重复、答案提交恢复执行、顶部阅读时新内容到达位置保持且入口点亮"新内容"、点击入口回底且按钮消失、底部时新内容自动跟随（scrollTop 全程贴底）、会话切换完整加载且从底部开始、切回原会话历史完整。顺带实测：Worker 持有的 MySQL 池化连接超时失效后任务失败如实"执行失败"（错误信封 worker_job_failed），重启 Worker 恢复。

### P05-07（2026-11-02/03 通过）

- 停止端点与停止语义（POST /api/user/conversations/{id}/stop）：queued/waiting_user 立即终态取消（问题行 cancelled、串行窗口释放）；running 受理为 stopping（cancel_requested_at 一次性闩锁），Worker 在节点边界（模型轮/工具轮后、下一轮前）复查收敛；停止传播至非终态子运行（parent_task_id）；终态运行或无活动运行 400 stop_rejected；同一窗口重复停止幂等。锁序与答案接受一致（问题行 FOR UPDATE → 运行行 FOR UPDATE），答案与取消竞态先到者唯一有效：已答问题阻止停止（StopRejected）、已取消问题阻止回答（AnswerRejected）。
- Worker 取消窗口与收敛：任务入口复查 + _after_invoke 等待前复查 + 节点边界 cancel_check；恢复点复查（答案已接受但停止先到时不调度新节点直接收敛取消）；排队任务被取消后领取即收敛不执行。空结果失败语义：final_answer 空白 → failed/empty_result 错误信封 + error 事件，不产生 assistant 消息（不以成功携带空结果表示失败）。
- 前端输入区与状态（Composer/ChatPanel/QuestionCard）：composerState 增 stopping（停止已受理、节点边界收敛窗口），停止按钮 busy/waiting 可见、stopping 期间替换为"停止中…"禁重复；未答问题在运行终态（取消/失败）后标"已失效"置灰；断连提示条（草稿保留、自动重连中、以服务端结果为准）；发送/停止失败 role=alert 如实提示，不吞错不自行推进流程。
- 在线验证发现并修复三项：① 停止闩锁绑定运行（stoppingRunId）——即时取消成功后 stopping 残留会让下一轮运行误显"停止中"且无法停止，闩锁生命周期改为跟随目标运行（active_run 更换/消失即自动解除）；② 等待收线重发问题事件——重连或游标补发（Last-Event-ID 越过 user_question）时客户端无从识别收线而误报断连，服务端 waiting 收线前重发最近的问题事件作收线标记（客户端按 sequence 去重不重复入列）；③ 恢复执行预算按执行时段重置——started_monotonic 随状态跨 waiting_user 持久化，等待用户的时钟时间计入总预算（实测等待 20+ 分钟后恢复必 time_limit_exceeded），恢复/续跑前 update_state 重置预算起点。
- 事件流自建重连（EventStreamHandle）：经代理时后端不可达返回非 200/非 event-stream（如 502 错误页），按 EventSource 规范连接永久放弃（readyState=CLOSED 不再重试）、断连提示永不解除——streamRunEvents 改为返回句柄（close）+ CLOSED 时 3s 自建重连，游标取已收到的最大 sequence。
- 验证：pytest 全套 313 passed（新增停止矩阵与竞态、流收线标记重发、重连进等待重发、预算不含等待回归）；npm typecheck（user-web + api-client）0 错误；真实 UI 在线验证——busy 态停止（节点边界收敛、cancel_requested_at 落库）、等待态停止（即时取消、表单消失、卡片"已失效"、串行释放）、排队态停止（即时取消、输入区回空闲）、错误状态（time_limit/未配置 Key 如实"执行失败"）、空结果（不存在的订单号 → 模型如实回报无数据）、刷新恢复（等待会话重进表单/流/停止按钮完整重现且无误报断连）、长等待后回答恢复成功（等待约 20 分钟提交答案，执行预算不计等待、结果正确）。环境注记：vite 开发代理在后端被硬杀时不向浏览器既有 SSE 连接下发断开（连接悬死无 onerror），该拓扑下断连不可见——生产直连/网关拓扑会传播连接断开；代理后的应用重换实例时首个请求可能撞代理陈旧连接产生一次性 500（草稿保留+提示，重发即恢复）。

### P05-06（2026-11-02 通过）

- 唯一操作表单（QuestionForm，输入区上方）：信息补充（text/information）文本输入 + 提交；选项选择（choice/selection）单选列表，须用户真实选择后提交按钮才可用（不预选）；动作确认（confirmation）渲染分支预留（当前后端不产生该类型，同样不预选同意）。提交后表单切换"答案已提交，正在继续"并禁用重复操作；提交失败（问题已被回答/取消/失效）按服务端裁决如实提示，前端不自行推进流程。
- 问题正文历史（QuestionCard 只读呈现）：等待回答/已回答两态徽标 + 问题类型（选项选择/信息补充）；choice 类已答时高亮已选选项（question__choice--picked），text 类已答时展示答案文本；与输入区上方表单指向同一问题，不产生第二份可提交表单。问题行从运行事件推导（questionHistoryOf：user_question 建行、user_question_resolved 按 question_id 回填 answer.value），事件补拉（刷新恢复）与 SSE 实时同源。
- 答案提交与运行恢复跟随（chat store）：submitAnswer 经答案端点（POST /api/user/conversations/{id}/questions/{qid}/answers，P05-03 幂等/冲突语义）；等待期服务端收线后 1s 短轮询跟随快照（上限约 20s 防泄漏），检测到运行离开 waiting_user 即 reopenStream 强制重开该运行事件流——openStream 按 runId 去重会跳过旧流导致漏收 resolved/run_finished；重开以快照 last_sequence 为游标，旧事件按 sequence 去重不重复入列。提交后表单即随快照消失（运行恢复入队）。
- contracts：AskUserKind 扩为 information/selection/confirmation/choice/text——契约文档值（docs/contracts/runtime.md §4）与后端实际写入值（choice/text）两种拼写前端都识别。
- 验证：npm typecheck（user-web + api-client）0 错误；pytest 全套 299 passed；真实 UI 在线验证两条路径——① 实时闭环：发送"统计订单数"任务 → 选项问题表单（无预选）→ 选择"按客户公司名"提交 → 表单消失进入"答案已提交"窗口 → waitingPoll 检测状态翻转 → 事件流实时收到 user_question_resolved + run_finished → 过程组收起"已完成"、问题卡片转"已回答"、助手追问到达（无需刷新）；② 刷新恢复：整页加载后经快照 + 事件补拉重现同一会话——过程组"已完成"、已答 choice 卡片"按客户公司名"高亮（question__choice--picked 实测存在）、助手回复在位、输入区恢复空闲，无重复消息或问题。上一会话遗留的"刷新后 choice 高亮缺失"疑点经 DOM 实测排除（当时为旧构建状态）。

### P05-05（2026-11-02 通过）

- 用户端工作区（apps/user-web，按 docs/ui-design.md 四区布局）：56px 深色图标导航（对话/技能/仓库/运行记录 + 账户弹出层：改密入口、退出登录）；240px 深色分类列表（新建对话、标题回退、待回答徽标、状态文案 执行中/等待你回答/等待执行、时间 同日 HH:MM、健康位 /api/health/live）；居中对话（≤760px，用户气泡右对齐约 80% 宽，助手全文左排带头像，空会话 Hero 与三条示例点击回填）；输入区三态（空闲 Enter 发送/Shift+Enter 换行且 IME 合成中 Enter 仅确认候选、执行中保留草稿禁发送、等待回答给提示）；可开合右侧工作区（默认 400px，320–640 拖宽与方向键调整，流程/修改/校验页签技能阶段占位；<1280px 视口自动收起分类列表）。路由 /chat/:conversationId 双向同步，替换原 HomeView。
- 轻量过程行（ProcessGroup）：一次运行一组，运行中脉冲点 + 展开逐事件行（开始执行/工具业务名/提出问题等待回答/问题已回答/错误码:详情），终态自动收起为一行摘要（N 次工具调用 · 已完成/已取消/执行失败），用户手动展开优先于自动收起；不展示模型内部思维（无此事件类型）。
- api-client 对齐 P05-03/04 真实线协议：快照（messages/active_run+last_sequence/open_questions）、SSE 具名事件监听（收线事件后主动 close 防 churn 重连）、会话列表（active_run 状态/待答数）、运行事件分页读取；删除全部 P00 草案类型。
- 刷新恢复（快照为基线 + 事件补拉）：终态运行 active_run 为 null，按消息 run_id 补拉历史运行事件（sequence 去重）——整页刷新后过程组、失败态、助手消息完整重现且不重复；组件挂载即终态时过程组初始即收起。
- 真实链路暴露并修复两处生产缺陷（提交 769080a）：① agent_runner 默认 chat 工厂把会话实例传给 make_metered_chat（契约是每轮 session_factory() 开短会话），首轮即 TypeError，任务三次重试全部失败——测试注入路径未覆盖，改传工厂本身并补回归；② Worker 执行器异常耗尽 max_attempts 后只终态化 job、Run 停留 running 永不收敛（会话串行窗口永久占用 409）——release_or_fail 返回 failed 时把 queued/running 的 Run 收敛为 failed（幂等 error 事件；waiting_user 例外：其恢复路径是答案重放）。存量孤儿运行经一次性脚本按 fail_run_with_error 语义收敛（.tmp 脚本，不入库）。
- 验证：npm typecheck 全部 0 错误；pytest 全套 299 passed（新增 2 项回归：默认工厂首轮调用不再 TypeError、chat 抛错场景经真实 run_worker_once 循环耗尽后 Run=failed + 恰一条 error 事件且会话解锁）；真实 UI 在线验证（p505-demo 会话）：发送查询订单明细 → 列表/过程组/输入区状态随 SSE 实时推进（执行中→已完成），DeepSeek 真实模型回复与数据库 probe 一致（明细两行、金额与订单 30 锚点数据一致）；任务耗尽失败的过程组如实渲染错误行；整页刷新三轮历史完整恢复无重复；截图 docs/screenshots/p05-05-chat-layout.png、p05-05-workspace-open.png。

### P05-04（2026-11-02 通过）

- 读取端点（backend/app/api/user/conversations.py + service 读取函数）：GET /api/user/conversations 列表（标题/活动运行状态/待答问题数，更新时间倒序）；GET /conversations/{id} 快照 = 消息 + 活动运行 + 待答问题 + last_sequence 事件游标（刷新/重连不重复的基线：先取快照再以游标接续事件流）；GET /runs/{run_id} 运行详情；GET /runs/{run_id}/events?after=N 游标补发（sequence > after 单调不重复）。他人会话/运行一律 404，不泄露存在性。
- SSE 事件流（backend/app/modules/conversations/events.py）：GET /runs/{run_id}/events/stream，text/event-stream；Last-Event-ID（或 after）为游标先补发再 0.5s 轮询跟随，15s 心跳注释与 retry 提示；信封与契约 runtime.md §3 一致（event_id/sequence/task_id/run_id/type/occurred_at/payload——顺序、任务、运行、类型、时间齐备）；流只发布已落库事件行（重要状态先持久化再通知）。
- 收线规则按落库顺序推导（测试先复现后修复的竞态）：waiting_user 的问题事件先于状态落库，排空即收线；终态的状态提交与收尾事件（run_finished/error）是两个事务、存在窗口——必须等收尾事件已下发才收线，否则轮询落在窗口内会漏发最后一个事件。
- 验证：pytest test_conversations_read_api.py 6 项（真实 HTTP + 真实 MySQL + 真实 Worker 领取路径）：列表归属与待答标记（他人 404 矩阵）、快照游标闭环（接受答案后经同一游标补发 resolved+run_finished）、信封字段与游标不重复、SSE 在线跟随至终态收线（流在线时驱动 Worker）、waiting_user 问题先落库再收线（快照问题行与事件一致）、Last-Event-ID=2 重连只补缺失不重复；全套 pytest 297 passed（88s）。

### P05-03（2026-11-02 通过）

- 新表与迁移：`conversations`、`conversation_messages`（迁移 ee1cbce3eba1 已 `alembic upgrade head` 应用）；消息只存 user/assistant 两类，工具明细留在 run_events；Run 扩 kind=conversation_task + conversation_id 关联（索引齐备）。
- 服务层 `backend/app/modules/conversations/service.py`：提交消息在会话行锁内同一事务原子完成（user 消息 + queued 运行 + convrun:{run_id} 幂等任务 + 首条消息命名会话）；存在非终态运行（queued/running/waiting_user）即 409 conversation_busy——等待回答时在输入框提交是"下一轮对话"而非答案；答案只经 accept_conversation_answer：问题行锁内校验（归属/choices/状态/运行 waiting_user）→ 问题置 answered + convresume:{question_id} 恢复任务同事务提交，同答案幂等、异答案冲突；P03-05 复查点接入（停用/授权收回即拒）。
- 对话执行器 `agent_runner.py`：conversation_run/conversation_resume 两类任务进 Worker 分发；ask 中断在 invoke 之后从 checkpoint 幂等落 UserQuestion + user_question 事件再置 waiting_user（工具执行器零数据库副作用；崩溃重放先对账后执行——open 同题问题行复用、已消费答案补 user_question_resolved、图已完成补终态）；恢复目标与待恢复 interrupt 不一致 fail-closed invalid_interrupt；恢复 Command(resume) 后答案以 ToolMessage 回填模型，终态落 assistant 消息 + run_finished 事件；`worker_entry.py` 从最小循环改为真实领取执行（租约=max(60, Agent 总预算+60)）。
- 共享落库辅助抽取 `backend/app/modules/runtime/records.py`（emit_event/event_exists/set_run/fail_run_with_error），minimal_flow 改为引用再导出，P02 调用方零改动。
- HTTP 写入口：POST /api/user/conversations、/conversations/{id}/messages、/conversations/{id}/questions/{qid}/answers（均 require_user_session）。
- 两处行锁自阻塞修复（实测复现：独立会话 INSERT 子表 FK 需父行共享锁，与另一会话 FOR UPDATE 排他锁互斥，等待 50s=innodb_lock_wait_timeout 超时）：① start_conversation_run 崩溃重放分支原持运行行锁期间落问题行——先提交释放锁再落库；② accept 拒绝/重复路径原持问题+运行行锁直接返回，恢复任务的运行行 UPDATE 被阻塞至超时——非接受路径统一回滚释放（ask 闭环用例 152s→2.2s）。
- 验证：pytest test_conversations.py 13 项（提交原子性与幂等键、串行拒绝、空消息拒绝、完成落库与事件、历史喂下一轮、任务重放幂等、模型错误终态、ask 落库-恢复-串行解除闭环、答案校验与归属、fail-closed、崩溃重放问题行复用、默认计量工厂 model_calls 落库、链式两问两段恢复）；全套 pytest 291 passed（71s）。

### P05-02（2026-11-02 通过）

- 工具接入 `backend/app/modules/agent/tools.py`：query_database/ask_user OpenAI function Schema（资源枚举来自服务端目录、additionalProperties=false、不暴露表名/连接串）；build_system_prompt/build_resource_prompt 按 ActorScope 裁剪——受限用户明示 orders/customers/tickets 仅限授权客户、order_details 仅限名下订单、范围外为空结果属正常；字段清单带类型与可筛选运算符。
- query 执行器：datasource 服务端固定 demo-business；QueryDatabaseInput 强校验（extra=forbid）；QueryValidationError/AppError 转结构化 JSON 回填（错误也是该调用结果，模型据此如实告知，不臆造数据）。
- ask_user 执行器：langgraph interrupt 暂停图等待回答，Command(resume) 后答案以 ToolMessage 回填；on_question 钩子在暂停前同步调用（重要状态先持久化再等待，P05-03 接入）；重放路径钩子必须幂等（文档明示）。
- 计量 chat 适配器 make_metered_chat：把 execute_metered_call 包成同步 chat 闭包；首轮 pinned=None 从当前指针固定并记住，后续轮复用同一 pinned（子运行继承，不受指针切换影响）；每轮独立会话、step_ref=agent-round-N，全部 attempt 落 model_calls。
- 缺陷修复（P05-01 引入）：loop.py 工具节点 except Exception 会吞掉 langgraph GraphInterrupt（同为 Exception 子类）——ask_user 中断被误记为工具失败且图不暂停；现 GraphInterrupt 穿透 re-raise。测试先行复现（中断后图完整跑完）后修复。
- 验证：pytest test_agent_tools.py 7 项（Schema/裁剪提示/结构化错误不触网/未登记身份 403 前置拦截/中断-恢复往返含 interrupt 载荷核对/参数校验/计量适配器两轮真实 MySQL 落库 step_ref 与 pinned 复用）；在线验收（真实 DB2Rest + 真实受限用户客户 1/3）7/7：不受限 ok、受限结果集 ⊆ 白名单、越权过滤压空、参数非法结构化、裁剪提示生成、Schema 就绪；全套 pytest 278 passed。

### P05-01（2026-11-02 通过）

- `backend/app/modules/agent/loop.py`：单个 StateGraph 的 agent→tools→agent 循环——agent 节点经注入 chat 闭包调用模型，有 tool_calls 路由 tools 节点逐条按 tool_call_id 回填 ToolMessage（未知/失败工具成为该调用结果、循环继续），无工具调用即结束本轮；空 id 规范化保证 assistant/tool 消息配对一致；节点边界检查取消、模型轮数（默认 8）、工具次数（默认 16）、总耗时（默认 300s）预算，触达限制带 stop_reason 结束。
- 节点同步（与 P02 Worker 线程模型一致），模型边界可注入（生产侧经 P05-02 make_metered_chat 接统一执行入口）；节点返回全量 messages，输入不被原地修改。
- 验证：pytest test_agent_loop.py 11 项（单轮结束/工具往返配对/并行多工具逐条配对/空 id 规范化/工具异常与未知工具续跑/模型错误停环不追加消息/轮数与工具预算拦截且预算耗尽仍回填配对错误 ToolMessage/节点边界取消/输入不可变）；全套 271 passed。

### P05 之前：P04 阶段验收（2026-11-02 通过）

对照计划 §3 P04 验收清单逐项核验：真实模型流式内容与可执行工具调用（P04-04/P04-05/P04-08 在线验证，工具阶梯 required_string 成功发起 get_weather）；A/B 用户调用分别归属（P04-07 真实用户在线验证）；切换只影响新任务（P04-03 测试 + P04-08 页面：保存不自动切换、显式切换即时生效、运行固定修订）；修改价格不改历史（价格修订不可变 + 调用时逐列快照，P04-01/P04-03 测试）；重复落库去重与实际重试分别计费（model_calls 主键去重 + attempt_no 递增，P04-05 测试）；usage 缺失不补零（P04-07 在线验证 + 内核 11 项测试 + 页面「待确定」行实测）。§7.1 阶段总表已勾选 P04。

### P04-08（2026-11-02 通过）

- 管理台页面 `apps/admin-web/src/views/ProvidersView.vue`：Provider 列表与当前指针卡片、新建 Provider、保存配置修订（含 Key，服务端加密，页面仅指纹）、保存价格修订（保存均不自动切换）、显式切换（同 Provider 同模型校验）、连接测试按钮（真实网络，展示结果与 recorded_calls）、用量与费用视图（近 50 条计量：多币种分开汇总、未知币种单列、final NULL 一律「待确定」绝不显示确定的 0、不完整用量带问题清单）；路由 /providers 与 AdminHomeView 导航接入。
- 用量接口 `backend/app/api/admin/usage.py`：GET /api/admin/model-calls?limit=50，字段裁剪（不含 content/tool_calls/usage_raw，无任何 Key 材料）；DECIMAL 金额 _decimal_string 精确转换（不经过 float）；汇总按币种分组，无价格币种归「未知币种」组。
- 显示缺陷修复：DECIMAL 序列化尾随零（0.006000000000 → 0.006），ProvidersView 增加 trimPrice（仅展示层，不改精度语义）；vue-tsc 0 错误、vite build 通过（ProvidersView chunk 19.53 kB）。
- 页面真实验证（zcode 测试配置，Key 运行时注入不回显，完整记录见 docs/provider-verification-record.md）：临时管理员页面登录后全流程操作——新建 Provider/保存配置与价格修订/连接测试（整体 ok，3 条系统归属计量：basic 3060ms、tool:required_string get_weather 成功、tool:forced_object 网关拒绝按阶梯回退记录 failed）/显式切换/临时用户真实流式调用（0.0000237 USD 确定金额行）；页面 DOM 无 sk- 形式 Key 串，仅指纹 1a9b576f…。
- 测试与回归：test_provider_admin_api.py 增 test_model_calls_usage_view（文件共 5 项）；后端全套 pytest 260 passed（含 usage_billing 内核 11 项）。
- 测试数据清理实测：model_calls_left=0、providers_left=1（仅模板）、指针恢复模板三 ID、模板原始修订（配置 #1/价格 #1 USD）原样保留——页面期间误存到模板 Provider 上的测试修订按 created_by 识别删除，未动模板原始数据。
- 已知限制：内置浏览器截图表面栅格化故障（重影/超时，多策略重试无效），未能产出可入库截图；以验证时点页面 DOM 文本作为证据存档于验证记录。

### P04-07（2026-11-02 通过）

- 统一执行入口 `backend/app/modules/models/chat_runner.py`：execute_metered_call 一站式接线 pin_current_config → build_entry → chat（流式/取消/超时/有限重试）→ call_log.record_call_result，返回 (pinned, result, rows)——业务侧聊天/流程运行的唯一落库路径；不传 pinned 时取当前指针（新任务固定修订语义由调用方在任务启动时传入 pinned 实现）。attempts_from_connection_test 把连接测试逐请求材料映射为 AttemptRecord（含 step_ref），与管理台端点复用同一计量规则。
- 连接测试逐请求计量 `backend/app/modules/models/connection_test.py`：基础 1 条 + 工具阶梯 1~3 条（attempt_no 全程递增），状态取传输真相——HTTP 400 的降档请求记 failed（usage None → 不完整），语义性失败但 HTTP 200 成功响应的请求仍记 succeeded（真实计费对象是实际请求）；工具档位 step_ref=tool:forced_object / tool:required_string 等。`AttemptRecord` 增加 step_ref，build_call_row 优先尝试级、回退 context.step_ref。
- 管理台端点 `backend/app/api/admin/providers.py`：连接测试按系统归属落 model_calls（is_system=1、user_id NULL、purpose=connection_test，不混入普通用户），price_snapshot 未知 → final NULL + amount_issues=price_snapshot_missing（待确定，非确定零），响应新增 recorded_calls；测试真实网络在事务外执行，落库独立会话。
- 金额规则落地证据（复用 P04-05 列与合入内核）：usage 缺失/取消/超时 → usage_complete=False、final NULL、known 保留可计部分；完整且计价 → 精确 Fraction 定数；无价快照但 usage 完整 → final NULL + issue——三类状态互不伪装。
- 回归：test_chat_runner.py 3 passed（真实 MySQL：A/B 两用户分别归属各自 user_id、取消行不完整且非确定零、指针切换后 pinned 继承旧修订与旧价格快照而新调用用新指针）；test_connection_test.py 增 2 例（双项通过 2 请求 usage 合计与 attempt_no、阶梯 400 降档 failed + 语义失败请求仍 succeeded 计量）；test_provider_admin_api.py 端点断言系统归属/待确定金额/step_ref/usage_raw。后端全套 pytest 144 passed；alembic check 无新迁移操作（无 schema 变更）。
- 在线验收 `.tmp/p04_07_verify_attribution.py` 全部通过（真实 DeepSeek 兼容端点 deepseek-v4.1-flash + 真实 MySQL，Key 运行时注入临时修订、验收后删除，不回显）：A/B 两真实用户流式聊天分别归属且各有精确定数（final=9/1000000）；首增量后取消 → cancelled、usage_missing,usage_not_final 等不完整、final NULL；完整 API 路径（真实网络）连接测试：网关实测拒绝对象 tool_choice（HTTP 400）→ 阶梯降档 required_string 成功，3 请求全部系统归属（is_system=1/user_id NULL）、不混普通用户、final NULL+price_snapshot_missing；全量 6 行核对"不完整/无价 → final 全 NULL、完整且计价 → final 全有值"；USD 汇总 count=3/incomplete=1/final=NULL/known=9/500000；清理后 model_calls=0 残留、providers 仅模板。

### P04-05（2026-11-02 通过）

- 迁移 `backend/migrations/versions/7c2f1a90e4d3_p04_model_calls_metering.py`（真实 work1 库已 upgrade，alembic_version=7c2f1a90e4d3）：model_calls 每次实际模型请求一行，id=唯一调用 ID（主键唯一约束即"重复保存同一次请求"去重的最终机制，不用纯函数重复计算代替数据库幂等）；列含尝试序号（CHECK>=1）、用途、归属（普通用户 user_id / 系统 is_system，CHECK 互斥——系统调用不带普通用户）、任务与逻辑步骤标识、Provider 修订（id+修订号）、价格修订来源、实际/响应模型、状态（枚举 CHECK）、错误码、起止时间、首块延迟、usage 归一化五列+完整标志+问题清单+原始 JSON、价格快照逐列（币种/单位/模式/四价 DECIMAL(24,12)）、金额分子/分母整数字符串（内核 Amount 的 Fraction 持久化）、计费问题清单；索引（user_id,created_at）/修订/任务。
- 服务 `backend/app/modules/models/call_log.py`：build_call_row 经合入内核 normalize_usage（协议 deepseek_chat；attempt 未成功即使带部分 usage 也记 usage_not_final → 不完整）与 calculate_cost；final_amount 仅在用量与价格完整可计时非 NULL，known_amount 恒保留可计部分，价格快照缺失记 price_snapshot_missing——不完整/中断/取消绝不落确定的零（P04-07 展示规则的基础）。record_call_result 逐 attempt 落库（重试是真实新请求，分别计量、独立 call_id）；同 call_id 重复保存复用既有行，并发重复由保存点内主键冲突兜底。附 row_final/known_amount 取值与按币种精确 Fraction 汇总（任一不完整该币种 final 即待确定 NULL）。
- `model_entry.CallContext` 增加 step_ref（逻辑步骤追踪；不参与计量唯一键，多次实际请求不共用计量键）。
- 回归 `backend/tests/test_call_log.py` 7 passed（真实 MySQL，临时用户/Provider 用后即删）：完整调用金额与测试内独立 Fraction 重算一致；重试两行独立计量、失败行 final/known 均 NULL；取消行不完整且 known>0（非零）；重复保存单行 + 绕过服务的原始重复插入被主键约束直接拒绝（IntegrityError）；价格缺失待确定；混合归属被 CHECK 拒绝（用真实用户专测 CHECK 而非外键）；USD/CNY 分币种汇总正确（不完整币种 final=NULL）。后端全套 pytest 139 passed；alembic check 无新迁移操作。
- 在线验收 `.tmp/p04_05_verify_call_log.py` 全部通过（真实 DeepSeek 兼容端点流式调用 → 真实 MySQL 落库，Key 运行时注入临时修订、验收后删除，不回显）：成功行 usage 归一化 in=12/out=17/hit=0/miss=12 完整无 issue、价格快照 USD cache_split 0.30/1.20/0.006、final=known=3/125000 与独立重算一致；真实取消行（首增量后取消）记 usage_missing,usage_not_final 等不完整、final NULL 且 amount_issues 保留待确定原因；重复保存两次后库内仍 2 行；USD 汇总 count=2/incomplete=1/final=NULL/known=3/125000；清理后 model_calls=0、providers 仅模板。

### P04-04（2026-11-02 通过）

- 统一模型调用入口 `backend/app/modules/models/model_entry.py`：所有业务模型请求经此入口。
  - 配置修订固定：`pin_current_config` 在任务启动瞬间取当前指针生成 PinnedModelConfig（含 revision_id + price_revision_id，随任务持久化）；子运行继承与旧任务恢复用 `build_entry` 按固定修订重建——修订不存在、修订内容与快照不一致、未保存 Key 均抛 ModelEntryError 明确失败，绝不回落当前指针（切换只影响之后启动的新任务）。
  - 每次实际 HTTP 请求一个 attempt（独立 uuid call_id + 尝试序号 1 起），重试是真实新请求并在 ModelCallResult.attempts 分别记录（P04-05 逐条落库的依据）；有限重试上限 1+max_retries，线性退避；可重试=连接失败/超时/限流/5xx，鉴权与配额错误不重试。
  - 流式 SSE 逐块解析：content/tool_calls 增量经同步 on_chunk 即时外发（异步消费方用队列桥接），入口完整聚合（覆盖中转站实测形态：首片 id+name、后续仅 arguments 片段，按 index 归并）；usage 从流中块捕获（以最后携带者为准），缺失保持 None 不补零；非流式路径复用同一 attempt 循环。
  - timeout_ms 是单次 attempt 总时限：响应头到达后与每个流块前检查截止（含响应头迟迟不到后到达、空流挂起场景），另设 httpx 传输超时兜底；取消事件块间生效；已向消费者外发增量后中断/取消不重试并保留部分内容（yielded_to_consumer 标记，P04-07 判不完整）。Key 只进 Authorization 头，不进任何记录、事件与错误文本。
- 回归：test_model_entry.py 14 passed（MockTransport：聚合与事件序、usage 缺失为 None、重试是新请求且 call_id 独立、上限有界、鉴权不重试、5xx 重试、外发后中断不重试且保留部分内容、取消、deadline 逐块强制、传输前超时、非流式、非法 JSON 块、记录无 Key）；test_model_entry_pinning.py 7 passed（真实 MySQL：指针快照、切换指针后固定入口仍用原修订且经 MockTransport 真实发起请求验证解密链路（合成 Key）、修订缺失/无 Key/快照不一致明确失败、价格修订未知=price_snapshot None 待确定）；后端全套 pytest 132 passed；alembic check 无新迁移操作（本任务无 schema 变更）。
- 在线验收 `.tmp/p04_04_verify_model_entry.py` 全部通过（真实 DeepSeek 兼容端点 deepseek-v4.1-flash，Key 从 zcode Provider 配置运行时读取注入临时修订、验收后删除，全程不回显）：A 流式文本 ok（30 个 content 增量块外发且与聚合一致、usage total_tokens=41、responded_model 与请求模型一致、首块延迟 4468ms）；B 流式工具调用 ok（get_weather / {"city": "Paris"}，8 个 tool_call 增量块，finish_reason=tool_calls）；C 首个增量后取消 ok（status=cancelled、单 attempt、取消前部分内容保留）；清理后库内仅剩模板。
- 备注：zcode Provider 配置 modelOrder 首位并非 DeepSeek 模型（glm-5.3），验收脚本固定选用 deepseek-v4.1-flash——后续从该配置取模型时不能盲取首位。

### P04-03（2026-11-02 通过）

- 连接测试 `backend/app/modules/models/connection_test.py`：双项验证（基础响应：非流式小请求 200 且非空 content；结构化工具调用：声明 get_weather，期望 tool_calls 且 arguments 可解析 JSON 对象）。tool_choice 兼容阶梯 forced_object → required → auto：实测中继后端（Go）对对象形式报 400 cannot unmarshal object，字符串形式通过——首档保持官方协议规范形态，400 才降级，三档均以真实 tool_calls 为通过判据并记录 tool_choice_mode。兼容网关不回传 function.name：按“唯一声明工具无歧义”规则接受空名，指名未声明函数判 tool_target_mismatch。错误分类：invalid_api_key（401/403）/insufficient_quota（402）/rate_limited（429）/timeout/connect_error/unexpected_response/tool_call_missing/tool_arguments_invalid。Key 只进 Authorization 头，不进结果、异常与日志；单请求超时封顶 30s。
- 管理端 API `backend/app/api/admin/providers.py`（require_admin_session + 变更操作来源检查随管理台路由）：POST /api/admin/providers、GET /api/admin/providers（修订链 + 当前指针，视图永不含密文）、POST /{id}/config-revisions（api_key 服务端加密、switched=false——保存不自动切换）、POST /{id}/price-revisions（同样不切换）、POST /api/admin/providers/switch（明确切换：同 Provider 且同 model 才允许，原地更新单行指针）、POST /{id}/connection-test（对已保存修订真实测试；无 Key 快速失败；归属 system_admin + actor_user_id）。
- 回归：test_connection_test.py 8 passed（MockTransport：双项/鉴权/超时连接失败/缺 tool_calls/坏 arguments/空响应非 JSON/阶梯降级与全 400/空名接受错名拒绝/缺 Key 快败）；test_provider_admin_api.py 4 passed（真实 MySQL：建与重名、保存不切换且响应无凭据、显式切换与不变量、连接测试端点接线与 401/404/422）；后端全套 pytest 111 passed。
- 在线验收 `.tmp/p04_03_verify_connection.py` 全部通过（Key 从 zcode Provider 配置运行时读取，不回显不落盘）：真实端点（OpenAI 兼容中继，deepseek-v4.1-flash）基础响应 ok（latency 约 3.2s，responded_model=deepseek-v4.1-flash，usage 上报）+ 工具调用 ok（function=get_weather，arguments={"city":"Paris"}，tool_choice_mode=required_string）；保存带 Key 修订后指针仍指模板（不自动切换）；价格修订 + 显式切换生效；列表响应无密文无明文；清理后库内仅剩 deepseek 模板。含密钥-free 测试记录（P04-08 页面展示的基础）。
- 环境实测备注：zcode Provider 配置中可用的 DeepSeek 模型经中继 `new-provider` 提供（model=deepseek-v4.1-flash），模板预设的官方 `deepseek-flash` 名称与中继不同——模板仍锚定官方端点，开发测试用自建修订（模型名可编辑），最终模板取舍在 P04-08 以真实记录定。

### P04-02（2026-11-02 通过）

- 加密原语 `backend/app/modules/models/keycrypto.py`：主密钥取部署环境 MASTER_KEY（既有 .env 43 字符无 '=' 填充的 32 字节 urlsafe base64，加载时归一化补齐，未改动 .env；.env.example 补占位生成说明）；Fernet（AES-128-CBC + HMAC-SHA256）加密，密文带 `v1:` 版本前缀（算法轮换预留）；指纹 = sha256(明文) 十六进制（同 Key 稳定、异 Key 可分、不含明文）。主密钥缺失/格式错误 → MasterKeyError（保存与读取双 fail-closed，绝不降级明文）；密文损坏或换主密钥 → DecryptError。
- 服务层接线 `provider_service.py`：add_config_revision 接受 api_key 明文参数，服务端加密落 api_key_ciphertext + key_fingerprint（明文只存在于调用栈内）；resolve_api_key 受控读取（无 Key 返回 None，调用方按无凭据失败，不发空 Key 请求）；revision_public_fields 输出管理台可见字段（has_api_key/指纹/配置），结构上不含密文与明文字段。
- 回归 `backend/tests/test_provider_keys.py` 7 passed（真实 MySQL + 真实部署主密钥，全部合成 Key sk-synthetic-*）：跨会话往返（密文 v1: 前缀、行内无明文、指纹正确、受控读取还原）；主密钥缺失双路径 fail-closed；换主密钥解密被拒；带 Key 保存产生新修订且旧修订保持无 Key；指纹稳定性/可区分性；公开视图无凭据；DEBUG 级日志全部记录无明文无密文。
- 在线验收 `.tmp/p04_02_verify_keycrypto.py` 全部通过：部署主密钥加载与加密往返（内容不回显）；真实服务路径密文/指纹/受控读取/公开视图；清理后库内仅剩 deepseek 模板（providers=1、revisions=1、prices=1、selection=1）。
- 回归：后端全套 pytest 98 passed。密文不进 checkpoint/事件/模型上下文的最终闸门在 P04-04/05 调用入口与落库层（本任务已保证服务层与日志路径无明文）。

### P04-01（2026-11-02 通过）

- 迁移 `backend/migrations/versions/43d764fdc208_p04_provider_and_price_tables.py`（真实 work1 库 alembic upgrade head 已应用，alembic_version=43d764fdc208）：
  - `providers`（name 唯一 + kind CHECK 首版仅 deepseek）、`provider_revisions`（base_url/model/timeout_ms/max_retries/api_key_ciphertext/key_fingerprint/note/created_by；唯一键 provider_id+revision_no；CHECK 正超时/非负重试）、`price_revisions`（currency/unit_tokens/input_mode/四价 DECIMAL(24,12)；唯一键同前；CHECK 单位为正、模式枚举）、`provider_selection`（单行指针，CHECK id=1 由 MySQL 8.4 强制，created_by/updated_by 外键指 users）。
  - 预置 DeepSeek 模板（固定 ID 种子，downgrade 后 re-upgrade 确定性重建）：deepseek / https://api.deepseek.com / deepseek-flash / 超时 120000ms / 重试 2；价格修订 cache_split、USD、每百万 token，命中 0.006 / 未命中 0.30 / 输出 1.20（2026-11 官方价格页高峰价；错峰半价可在管理台新建修订调整——模板是可编辑起点，真实兼容性由 P04-03 连接测试验证）。Key 列为 NULL（P04-02 起加密保存）。
- 服务层 `backend/app/modules/models/provider_service.py`：create_provider / add_config_revision / add_price_revision / set_selection / get_current；修订表只有 INSERT 路径（不可变纪律，无任何 UPDATE/DELETE API）；价格入库前经 usage_billing.PriceSnapshot 校验（复用 Codex 内核的币种/单位/模式/非负 Decimal 规则；uniform 必给输入价、cache_split 必给命中与未命中价，校验失败零落库）；set_selection 强制配置修订与价格修订同 Provider 且同 model，原地更新单行指针；get_current 返回 CurrentSelection（provider/revision/price_revision/内核 PriceSnapshot），供 P04-04 调用入口与 P04-05 快照落库。
- 回归 `backend/tests/test_providers.py` 5 passed（真实 MySQL）：模板种子+指针+内核快照一致；新增修订后旧行逐列不变；指针单行原地更新、跨 Provider/跨模型切换被拒；价格校验复用内核规则（非法币种/模式/单位/负价/缺分项价全部拒绝且库内零残留）；数据库级约束实测（重复修订号 IntegrityError；第二行指针触发 CHECK 3819——注意 MySQL 将 CHECK 违反包装为 OperationalError 而非 IntegrityError）。
- 在线验收 `.tmp/p04_01_verify_providers.py` 全部通过：SHOW CREATE TABLE 逐一核对四表关键约束（唯一键/CHECK/外键/DECIMAL 精度）；修订不可变逐列比对（新增修订前后旧行全列相等）；alembic downgrade -1 四表删除 → upgrade head 模板与指针确定性还原、users/auth_sessions 行数不变（0→0，P03 清理后无残留账号）；测试残留 0（库内仅模板：providers=1、provider_revisions=1、price_revisions=1、provider_selection=1）。
- 回归与一致性：后端全套 pytest 91 passed（含 Codex 内核 11 项）；alembic check 无新迁移操作；`migrations/env.py` 导入 provider_models（autogenerate 可发现四表）。
- 关联：`codex/usage-billing` 内核已按第 1.6 节在 P03 阶段提交后的安全窗口合入 main（merge da17671）；本任务的数据库校验即经合入的 PriceSnapshot 完成，主线与内核首次真实集成。

### P03 阶段验收（2026-11-02 通过）

计划验收条款逐条对应（当日复跑全部相关在线验收 + 浏览器 e2e，均真实 MySQL / 真实 HTTP / 真实浏览器）：

- A/B 用户数据隔离：p01_05 复跑 PASS 15/15（真实身份 A={1,3,4,27}/B={6,7,8}：A 12 单全在范围、B 查 30 双路径空、明细白名单同受范围约束、跨范围 in 只返范围内）；p03_04 复跑 PASS 13/13（B 不能回答/取消 A 的运行——AnswerRejected/CancelRejected；范围替换即时生效）。
- 未登录或普通用户不能调用管理接口：p03_03 复跑 PASS 22/22 + 正式环境子进程 9/9（无凭据 401、用户端 Cookie 直达管理台 401、X-Debug-User 死、来源白名单）；p03_04（用户端令牌访问 /api/admin/users 401 session_purpose_mismatch）；浏览器 e2e（普通用户在管理台 5174 登录被服务端 403 admin_role_required 拒绝且前端呈现）。
- 其他用户不能读取或回答问题：p03_04 归属校验（ensure_owned 单点，answers.accept_answer/cancel_run 接入）——B 对 A 的运行回答/取消均拒；p02_05/p02_06 既有验收继续覆盖"同一答案并发只接受一次/取消回答竞态唯一有效结果"（本轮 p03 回归套件内含）。
- 停用、退出、凭据重置后的会话规则可验证：p03_05 复跑 PASS 21/21（停用级联撤销 reason=account_disabled、旧令牌 401、登录 403、执行上下文复查点 fail-closed、冻结→启用→同运行完成、恢复不借 checkpoint）；p03_02 复跑 PASS 32/32（退出 revoked_reason=logout、改密保留当前撤销其余 credential_reset、管理员重置撤销全部+一次性口令+必须首登重置、过期/篡改会话 401）；浏览器 e2e 实测退出与改密的库中撤销痕迹。
- 阶段收尾状态：后端全套 pytest 75 passed；身份三表残留 0（users=0、auth_sessions=0、user_customer_scopes=0）；两端 vue-tsc + vite build 全绿。

### P03-06（2026-11-02 通过）

- 管理台自识别端点 `GET /api/admin/me`（`backend/app/api/admin/main.py`，require_admin_session）：与 /api/user/me 对称、仅接受管理台用途会话。必要性质疑与结论：/api/auth/me 是用途无关端点，而 request_token 对 Cookie 按用途优先级取值（用户端 Cookie 在两端并存时遮挡管理台 Cookie），管理台前端刷新恢复必须走用途正确端点。
- API 客户端 `packages/api-client/src/endpoints.ts`：AuthApi（login(username,password,purpose)/logout/me/userMe/adminMe/changePassword），新增 SessionPurpose、LoginResult、MeView 契约类型；ApiClient credentials:'same-origin' 既有行为承载 HttpOnly Cookie 会话。
- 用户端 user-web：`src/lib/api.ts`（共享 ApiClient/AuthApi 实例）、`src/stores/session.ts`（pinia：user/restored/restore/userMe/login/refreshMe/logout）、LoginView（错误信封原样呈现）、ChangePasswordView（首登/主动改密，两次输入校验）、HomeView（身份 + 退出登录 + API 健康）、路由守卫（requiresAuth 跳登录带 next、must_reset 强制停留改密页、已登录访问 /login 回跳）。
- 管理台 admin-web：同构的 api/session/Login/ChangePassword（purpose='admin'，恢复走 adminMe）+ AdminHomeView（身份 + 退出 + GET /api/admin/users 用户列表表格：角色/状态标签/客户范围）+ 路由守卫。
- 组件修复 `packages/ui/src/components/AppButton.vue`：新增 nativeType 属性（默认 button），四处表单按钮（两端登录/改密）改 native-type="submit"——原实现把原生 type 写死为 button，@submit.prevent 永不触发。
- 浏览器端到端验收（内置浏览器 + 真实后端 uvicorn:8000 + 两 Vite dev server 5173/5174，一次性 p306-* 账号，口令只存 .tmp 用后即删）：
  - 未登录访问 / → 重定向 /login?next=/（守卫生效）；
  - 错误口令 → 服务端 401 信封消息"用户名或口令不正确"显示在表单；
  - 用户端首登（must_reset）→ 强制 /change-password，改密成功 → /；改密撤销其他会话（库中 revoked_reason=credential_reset）；
  - 已改密用户再次登录 → 直接 /，Home 显示"已登录：p306-user（user）"与 API 健康；
  - 刷新恢复：user-web 经 /api/user/me、admin-web 经 /api/admin/me 均恢复会话与路由（must_reset 用户刷新停在改密页、已改密用户回首页、管理员回管理台首页并重载用户列表）；
  - 退出登录 → /login，库中该会话 revoked_reason=logout；
  - 管理台拒绝普通用户：p306-user 登录 5174 → 服务端 403 admin_role_required，表单显示"仅管理员可登录管理台"；
  - 管理员首登 → 改密 → 管理台首页身份 + 用户列表（p306-admin/p306-user 行、状态 active、客户范围 1,3,4,27）；
  - 全程经 Vite 同源代理（Origin 在白名单内，CSRF 来源检查放行）。
- 构建与回归：两端 vue-tsc typecheck 0 错误、vite build 产出 dist（AppButton 修复后复验）；后端全套 pytest 75 passed；p03_02 验收复跑 32/32（会话语义回归）；残留检查 users=0、auth_sessions=0、user_customer_scopes=0（p306 账号已清理）。
- 首跑发现与修正（重要）：① AppButton 原生 type=button 使表单提交失效——登录/改密点击无任何网络请求（fetch 拦截探针为空、后端零日志），接口层测试全部无法覆盖此类纯交互缺陷，必须浏览器 e2e；② 排障插曲：8000 端口被昨日遗留的孤儿 uvicorn（父子两进程，加载 P00 代次代码、无 auth 路由）占用，浏览器登录 404；以 openapi 路由表比对定位后清进程重启即恢复——e2e 前应先核 对在线进程实际加载的路由代次。

### P03-05（2026-11-01 通过）

- 账号启停服务 `identity.service.set_user_status`：仅管理员；停用即撤销目标全部会话（reason=account_disabled，同一事务原子提交）并失效授权层缓存；启用只翻状态、不复活已撤销会话（须重新登录）；重复设置同一状态幂等（撤销数 0）；不允许停用自己（409 self_disable_forbidden——管理台会话随停用被撤销，自停即自锁）。锁定读带 populate_existing（见首跑教训②）。
- 管理端 API `PUT /api/admin/users/{user_id}/status`（require_admin_session）：返回 UserView + 本次撤销会话数；404/401/409 语义与既有维护 API 一致。
- 执行上下文复查点（get_actor_scope 每次现查身份表，停用/范围清空都解析为 None=fail-closed）：
  - 新请求：`minimal_flow.create_run` 入口 require_actor_scope——停用/无授权不能建运行（403 actor_unresolvable）；
  - 任务执行：`start_run` 对账后在执行图之前复查——停用/授权收回即终态失败（failed + error=actor_unavailable + error 事件恰一次），不执行图、不伪造结果；
  - 回答/取消：`accept_answer`/`cancel_run` 在归属校验后复查——停用期间拒绝（AnswerRejected），等待中的运行与 open 问题冻结而非销毁，重新启用后同一运行仍可回答并恢复完成；
  - 恢复：`execute_resume_job` 在终态对账后、读 checkpoint 前复查——已回答的恢复任务在停用后不借 checkpoint 继续（运行 failed + actor_unavailable，重放 failed_noop 幂等）。
- 共享失败助手 `minimal_flow.fail_run_with_error`（持锁事务内终态失败 + 按 payload 关键字段幂等发布 error 事件，不提交）；P02-05 的 invalid_interrupt 分支重构为同一助手。
- `authorization.require_actor_scope`：解析执行上下文或 403 fail-closed，管理台代理查询端点改用（语义与 P03-04 一致）。
- 回归与验收（真实 MySQL + 真实 HTTP + 真实 checkpoint）：新增 `tests/test_account_status.py` 5 passed（启停会话级联与代理查询、守卫矩阵、建/启运行复查、冻结→重新启用→同运行完成、已回答后停用不借 checkpoint）；在线验收 `tests/p03_05_verify_account_status.py` RESULT: PASS（21/21）；全套 pytest 75 passed；受影响回归 p02_03 13/13、p02_04 5/5、p02_05 11/11、p02_06 10/10、p02_07 7/7、p02_08 17/17、p02_acceptance 4/4、p01_05 15/15、p03_02 32/32、p03_04 13/13；残留 users=0、auth_sessions=0、user_customer_scopes=0。
- 首跑发现与修正（重要）：① 停用后重新启用走 HTTP 仍 403——set_user_status 的 with_for_update 读返回身份映射旧对象（expire_on_commit=False 不刷新属性），旧 active 值把状态翻转误判成幂等无操作；锁定读加 execution_options(populate_existing=True) 强制按锁行刷新（读侧与 P02/P03-02 写侧同一纪律）；② 测试断言运行终态必须用列查询：运行推进由 flow 自己的会话落库，测试会话身份映射里的 Run 对象是旧值。

### P03-04（2026-11-01 通过）

- 正式执行上下文 `backend/app/modules/tools/authorization.py`：ActorScope 改由身份表按 user_id 解析（users 状态/角色 + user_customer_scopes 范围）——admin → unrestricted；status 非 active 或范围为空 → None（fail-closed）；order_id 白名单缓存按 user_id 键控，范围整体替换时经 `invalidate_actor_cache` 即时失效；授权条件仍收敛在 `run_query_database` 唯一入口编译。静态 `_USER_CUSTOMER_MAP`/`USER_SCOPE_DESCRIPTIONS`/`resolve_request_actor` 全部删除，X-Debug-User 与开发环境调试回退整体移除（任何环境无凭据访问管理台一律 401 session_invalid）。
- 管理台代理查询身份：`POST /api/admin/tools/query-database` 请求体可选 `actor_user_id` 替代调试头——给出则解析正式执行上下文（不可解析 403 permission_denied，detail=actor_unresolvable），缺省为管理台不受限上下文；身份进 OpenAPI 契约、可审计可校验。
- 统一对象归属 `backend/app/modules/ownership.py`：`ensure_owned(owner_user_id, actor_user_id, what, exc_factory)` 异常类型注入以保留服务层错误契约；`answers.accept_answer`（问题行锁后校验）与 `cancel_run`（问题级 + 运行级）接入——非本人回答 AnswerRejected、非本人取消 CancelRejected，B 不能回答或取消 A 的运行。
- 管理端用户维护 API `backend/app/api/admin/users.py`（全部 require_admin_session）：POST /api/admin/users（201，一次性口令仅本次响应返回、必须首登重置）、GET 列表、GET /{user_id}、PUT /{user_id}/scopes（整体替换并即时失效 ActorScope 缓存）、POST /{user_id}/reset-password（撤销目标全部会话）；UserView 不含任何口令字段。`identity.service.replace_customer_scope` 接缓存失效钩子。
- 测试身份基座 `backend/tests/actor_harness.py`：ensure_actor_pair（真实 users+user_customer_scopes：A=客户 {1,3,4,27}、B={6,7,8}，前缀幂等清理）、ensure_admin（sessions.login purpose=admin → Bearer 头）；12 个 P01/P02 验收脚本全部迁移到真实身份（p01_04~p01_08、p02_03~p02_08、p02_acceptance、p02_08_worker_proc `--owner` 显式必填），越权场景从字符串对照升级为真实行级所有权。
- 回归与验收（全部真实 MySQL）：后端全套 pytest 70 passed——test_authorization 重写 9 用例（身份表范围解析、解析规则 admin/空范围/停用、范围替换+缓存失效、按资源条件、工单与库存、注入拉取仅查一次库、fail-closed、授权与用户筛选 AND、缺 actor 拒绝），新增 test_admin_users 4 用例（创建/列表/查询+生成口令可登录、范围替换后代理查询即时翻转、重置口令撤销会话、权限拒绝矩阵）。
- 在线验收 `backend/tests/p03_04_verify_context.py` RESULT: PASS（13/13）：HTTP 建用户 → actor_user_id 代理查询受范围约束（30 号订单可见）；范围替换即时生效（30 → 空）；X-Debug-User 头死；未知/空范围/停用 actor 403 actor_unresolvable；B 不能回答或取消 A 的运行（A 接受成功）；用户端令牌访问 /api/admin/users 401 session_purpose_mismatch。
- 迁移后验收全绿：p01_04 14/14、p01_05 15/15、p01_06 9/9、p01_07 12/12、p01_08 13/13、p02_03 13/13、p02_04 5/5、p02_05 11/11、p02_06 9/9、p02_07 7/7、p02_08 17/17、p02_acceptance 4/4；P03 回归 p03_01 27/27、p03_02 32/32、p03_03 22/22（正式环境子进程 9/9）。
- 残留检查：users=0、auth_sessions=0、user_customer_scopes=0（全部测试前缀清理干净）。
- 首跑发现与修正（重要）：① TestClient 登录后 Cookie 罐自动回放用户端 Cookie 到管理台 POST（无 Origin）触发 CSRF 403、且 Cookie 优先级覆盖显式 Bearer——纯 Bearer 用例登录后必须 `client.cookies.clear()`；② p03_01「无匿名 POST 用户端点」原以路径形态判别，P03-04 新增 /api/admin/users 后改为行为判别（该类路径匿名 POST 必须 401/403）；③ order_details 白名单缓存首版未覆盖注入拉取路径、actor.order_ids 为 None 时不查缓存——收敛为「缓存查 → 注入拉取（写缓存）→ ensure_order_ids」。

### P03-03（2026-11-01 通过）

- 会话安全基础设施 `backend/app/infrastructure/security.py`：
  - 用途专属 Cookie：用户端/管理台各一枚（`work1_user_session`/`work1_admin_session`，默认名可经 USER/ADMIN_COOKIE_NAME 配置），HttpOnly + SameSite=lax + Path=/，Max-Age=会话 TTL；COOKIE_SECURE=true（正式环境）加 Secure，USER/ADMIN_COOKIE_DOMAIN 可分别限定各端主机域（空=host-only）。两端不同名的依据：浏览器 Cookie 不区分端口（RFC 6265 host-only 语义），开发环境 5173/5174 同主机的两枚会话必须靠名称隔离。
  - 变更操作来源检查 `enforce_mutation_origin`：非 GET/HEAD/OPTIONS 且请求携带任一会话 Cookie 时，Origin（缺省回退 Referer 的 scheme://host:port）必须在 ALLOWED_ORIGINS 白名单内，否则 403 permission_denied/detail=csrf_origin_rejected；纯 API 客户端（Bearer、无 Cookie）无可伪造凭据，不做来源检查。
  - 路由守卫：require_user_session / require_admin_session（purpose 域 + 管理端再校验 role=admin，普通账号的管理台会话 403 admin_role_required）；Cookie 优先、Bearer 兼容（用途由 authenticate 强制，跨域令牌 401 session_purpose_mismatch）。
  - 管理台路由级 `require_admin_access`：有管理台凭据→双重校验；仅持用户端 Cookie→直接 401（已登录的非管理上下文不得借开发回退进管理台）；完全无凭据→开发环境保留 X-Debug-User 调试回退（P02 既有测试依赖，P03-04 移除），非开发环境一律 401。管理台全路由（含 tools）挂载，变更操作同时做来源检查。
- HTTP 层：`/api/auth/login` 响应体保留令牌（Bearer 兼容）并按用途下发 Cookie；`/api/auth/logout` 撤销会话并清理两端 Cookie（Bearer 退出无用途信息，两端一并清空）；`/api/auth/me`、`/api/auth/password` 改凭据解析 Cookie 优先/Bearer 回退，登录/退出/改密均过来源检查；新增 `GET /api/user/me`（require_user_session）。`sessions.login` 入口即拒绝普通账号开管理台会话（403 admin_role_required，失败登录不下发 Cookie），资源侧角色校验双保险。
- 配置 `infrastructure/config.py`：USER/ADMIN_COOKIE_NAME、USER/ADMIN_COOKIE_DOMAIN、COOKIE_SECURE、ALLOWED_ORIGINS（默认白名单 localhost/127.0.0.1 × 5173/5174/8000）。
- 开发环境本地代理：user-web(5173)/admin-web(5174) 的 Vite `server.proxy /api → http://127.0.0.1:8000` 既有配置即为两端代理方案（浏览器同源发起 /api，代理转发到 API，Origin 为前端自身地址、在白名单内），无需新代码。
- 回归测试 `backend/tests/test_security.py` 12 passed（Cookie 属性/两端隔离/普通账号拒管理台会话/CSRF 放行与拒绝/登出清理/Bearer 兼容）；后端全套 pytest 65 passed。
- 在线验收 `backend/tests/p03_03_verify_split.py` RESULT: PASS（22/22，真实 MySQL）：开发进程内 13 项（Cookie 属性与 Max-Age=TTL、两枚 Cookie 名称互不混用、普通账号 403 且失败不下发 Cookie、/api/user/me 三态、管理台四种访问路径、evil Origin 403/白名单 Referer 放行、登出双清理+库中 revoked_reason=logout）+ 正式环境子进程 `p03_03_prod_child.py` 9/9（APP_ENV=production + COOKIE_SECURE=true：开发回退关闭 401、X-Debug-User 不可进管理台、登录 Cookie 带 Secure、用户端会话访问管理台 401、来源白名单仍生效、管理员会话 200）。
- 首跑发现与修正（重要）：① Secure Cookie 依规范不经明文回放——正式环境子进程的 TestClient 必须用 https 基址，否则会话“消失”（表象：登录 200 但后续全 401）；② p03_02 验收脚本共用一个 TestClient，登录下发 Cookie 后续 POST 自动携带且无 Origin 会被来源检查 403、且 Cookie 优先级覆盖显式 Bearer 会颠倒“当前会话保留/其他撤销”的语义——该脚本改为 `_post_login` 登录后清空客户端 Cookie 保持纯 Bearer 形态回归（重跑 32/32），Cookie 形态验收由 p03_03 脚本承担。
- 残留检查：p303-vfy/t-sec 等测试前缀用户清零（users=0、auth_sessions=0）。

### P03-02（2026-11-01 通过）

- 会话生命周期 `backend/app/modules/identity/sessions.py`：login（令牌 secrets.token_urlsafe(32) 一次性下发，库中只存 sha256；未知用户做哑 argon2 验证等长耗时；停用账号 403）、authenticate（存在→未撤销→未过期→purpose 匹配→账号 active，时间用 MySQL NOW()；purpose=None 供 /me 自识别，具体端点必须传用途实现两会话域隔离）、logout（幂等撤销 reason=logout）、revoke_user_sessions（级联撤销，支持排除当前会话）。
- 凭据重置（`service.py`）：change_own_password（校验原口令→新哈希→清除 must_reset→撤销其他会话保留当前）；admin_reset_password（仅管理员；一次性生成口令或代设；目标全部会话撤销；必须首登重置）。
- HTTP 端点 `backend/app/api/auth.py`（挂载 /api/auth，Bearer 令牌形态，P03-03 改安全 Cookie）：POST /login（响应不含任何口令字段）、POST /logout、GET /me、POST /password；错误统一走 {"error":{code,message,detail}} 信封。
- 在线验收 `backend/tests/p03_02_verify_auth.py` RESULT: PASS（32/32，TestClient 真实 HTTP + 真实 MySQL）：登录成功/令牌只存哈希/last_login_at 更新；错误口令与未知用户统一 401 login_failed；非法 purpose 422；停用 403 account_disabled；篡改令牌/缺头 401；用户端与管理台令牌互不能过对方校验（purpose mismatch）；退出后 401 session_revoked 且库中 revoked_at+reason；重复 logout 幂等；ttl=0 会话 401 session_expired；本人改密当前会话保留/其他会话撤销/旧口令失效/must_reset 清除；管理员重置目标全部会话失效+一次性口令+必须首登重置；非管理员重置被拒；错误信封统一。
- 回归 `backend/tests/test_auth.py` 7 passed（含跨会话改密后重置 must_reset 真实落库的回归用例）；后端全套 pytest 53 passed。
- 首跑发现并修复（重要）：admin_reset/change_own_password 原用 ORM 属性赋值写 must_reset_password——当调用方会话身份映射里的旧对象恰为同值时赋值不产生脏标记，UPDATE 漏写该列（表象：HTTP 改密后由旧会话重置，登录返回 must_reset=False）。改为显式列 UPDATE（与 P02「读回用列查询」同源的写侧教训），并以跨会话回归用例锁死。
- 附带修复：`select(text("NOW()"))` 渲染非法 SQL（1064），改为完整语句 `text("SELECT NOW()")`。

### P03-01（2026-11-01 通过）

- Alembic 迁移 `backend/migrations/versions/5f7632725ca7_p03_identity_tables.py`（`alembic upgrade head` 已应用，alembic_version=5f7632725ca7）：
  - `users`：username 唯一、role（admin/user）、status（active/disabled）、argon2 哈希列、must_reset_password、last_login_at 等 11 列；无任何明文口令列。
  - `user_customer_scopes`：(user_id, customer_id) 唯一 —— P01 A/B 客户授权范围的正式载体，P03-04 起替代 X-Debug-User 测试映射。
  - `auth_sessions`：token_hash（sha256）唯一、purpose（user/admin 两套会话）、expires_at、last_seen_at、revoked_at/revoked_reason。
- identity 模块 `backend/app/modules/identity/`：models（三表 ORM）、passwords（argon2id 哈希/验证/强度校验、secrets 一次性口令生成）、service（bootstrap_default_admin 幂等初始化；create_user 强制管理员 actor、初始口令必须首登重置；客户范围整体替换）、bootstrap（`python -m app.modules.identity.bootstrap` CLI）。
- 默认管理员口令来源：BOOTSTRAP_ADMIN_PASSWORD（显式设置）或一次性随机生成（secrets，仅打印一次，标记必须首登重置）；不存在写死的公开默认口令；重复执行跳过且不重置已有口令。
- 在线验收 `backend/tests/p03_01_verify_identity.py` RESULT: PASS（27/27，真实 MySQL）：迁移结构（列/唯一键/外键逐一核对）；downgrade -1 只删身份三表、既有运行表不受影响、upgrade head 恢复；bootstrap 子进程实测三条路径（生成/重复/显式密码）且库中哈希可验证、必须重置标记正确；非管理员 actor 建用户被服务层拒绝；OpenAPI 无 register/signup 与匿名建用户端点（不开放公开注册）；auth_sessions token_hash 唯一与 user_id 外键强制实测。
- 回归 `backend/tests/test_identity.py` 10 passed（口令原语离线 5 + 服务语义在线 5）；后端全套 pytest 46 passed。
- 首跑发现并修复两处：MySQL 8 禁止删除外键依赖的索引（错误 1553），downgrade 改为直接 DROP TABLE（索引随表删除）；`db.session_scope` 缺 `@contextmanager` 装饰器（此前无人调用），bootstrap CLI 首次使用即暴露。验证脚本需在子进程 DDL 前后结束父会话事务快照（MySQL 1412），与 P02 的 REPEATABLE READ 读回教训同源。

### P02 阶段验收（2026-11-01 通过）

- 汇总验收 `backend/tests/p02_acceptance.py` RESULT: PASS（4/4），四条验收条款逐项实证：
  - 同一运行重启后由原用户回答并继续，重复答案只接受一次：执行 Worker（子进程 A）→ waiting_user → 原用户（user-a）回答 → 恢复 Worker（子进程 B）→ succeeded（Company AA + Beer×100/Plums×30）；同答案重复提交 → duplicate 且恢复任务仍恰 1 个；不同答案 → AnswerConflict。
  - 等待期间无模型请求：waiting 窗口 5 次空转轮询零工具查询、零持有任务；最小流程本身不含模型调用。
  - 取消和回答竞态只形成一个有效结果：双线程 barrier 真实行锁竞态，恰一个有效结果（本轮取消获胜：运行/问题齐 cancelled、回答被拒）。
  - 租约失效后恢复：持有人消失 → 租约到期接管（attempt 2）→ 回答 → 恢复 → succeeded。
- 阶段内回归：p02_03 13/13、p02_04 5/5、p02_05 11/11、p02_06 10/10（竞态改判取消侧后 9/9 条件分支收敛，accept 获胜分支由 B1 确定性用例覆盖）、p02_07 7/7、p02_08 17/17。
- 交付物对齐计划：最小运行器 `minimal_flow.py`、任务表与队列 `scheduler.py` + `jobs_models.py`、问题恢复机制 `answers.py` + `worker.py`、故障集成用例 `p02_06/p02_07/p02_08_*`、实测记录 `docs/technical-validation.md`。
- MySQL checkpoint 满足要求（P02-01 子进程重启恢复 + P02-08 三窗口强杀扫描均通过），无需替代方案。

### P02-08（2026-11-01 通过）

- 强杀/重启扫描 `backend/tests/p02_08_verify_kill_windows.py` RESULT: PASS（17/17；执行子进程 `backend/tests/p02_08_worker_proc.py`，父进程按 MARK 行同步后 TerminateProcess 强杀、新进程接管）：
  - 窗口一 start 执行中强杀（0.2~2.4s 七档，覆盖查询完成前后/问题创建前后/checkpoint 提交前后/waiting 落库前后）：接管后一律 waiting_user、问题恰 1 行 open、user_question 恰 1 条、无未终态任务；随后回答→恢复→succeeded 且 run_finished 恰一次。0.2~1.5s 由接管进程幂等重放完成，1.9s 起原进程杀死前已完成（接管空转）。
  - 窗口二 答案接受事务中强杀（20~250ms 五档）：原子性成立——要么问题 open 且零恢复任务（父进程重新接受成功），要么问题 answered 且恰 1 个恢复任务，无半提交；两种状态均收敛 succeeded。
  - 窗口三 resume 执行中强杀（100~900ms 五档，覆盖 interrupt 消费前后/load-details 中途/final 落库前后）：接管对账后一律 succeeded、输出正确、run_finished 与 user_question_resolved 各恰一次。
- 为支撑窗口扫描加固运行器（全部回归通过）：start_run/resume_run/execute_resume_job 对账化——终态直接回放、interrupt 已挂起则收敛 waiting 不重复执行图、final 已存在则收敛 succeeded、问题已回答则 run_workflow 任务不介入图执行；事件发布幂等守卫（user_question/user_question_resolved/run_finished/error 按 payload 关键字段查重，重放不重复发布）。

### P02-07（2026-11-01 通过）

- Worker 执行循环 `backend/app/modules/worker.py`（enqueue_run / execute_job / run_worker_once）：领取→执行→完成；run_workflow 执行到 interrupt 即任务完成，等待完全持久化在问题行 + checkpoint，Worker 不持租约轮询；resume_run 按 P02-05 语义执行（含 running 崩溃窗口对账：interrupt 未消费→幂等重放、图已完成未落库→收敛 succeeded、图停中途→continue_run 从 checkpoint 续跑）；异常经 release_or_fail 按 attempt 重排队。
- 在线验收 `backend/tests/p02_07_verify_worker_slot.py` RESULT: PASS（7/7）：任务在 waiting_user 即完成（job succeeded、租约 NULL）；等待窗口 5 次空转轮询工具查询计数 0 且运行保持 waiting_user；持有人消失→租约失效→新 Worker 接管（attempt 2）幂等重放（问题恰 1 行、user_question 恰 1 条）→回答→恢复→succeeded 全链路；确定性构造两个崩溃窗口（running+interrupt 未消费→重放 resume；running+图已完成未落库→收敛 succeeded）均通过。

### P02-06（2026-11-01 通过）

- 取消语义 `cancel_run`（`backend/app/modules/answers.py`）：与 accept_answer 同序加锁（先问题行后运行行）串行化竞态；取消 → open 问题齐 cancelled、Run cancelled+finished_at、queued 恢复任务作废、run_finished{cancelled} 一次；已领取的恢复任务由 Worker 侧状态校验拒绝（execute 返回 cancelled 无事可做）；重复取消幂等 duplicate；终态不可取消/不可 resume；已回答问题阻断取消（答案已形成有效结果）。
- 在线验收 `backend/tests/p02_06_verify_cancel_race.py` RESULT: PASS（10/10）：取消基础语义 4 项 + 已回答阻断取消 + 双线程 barrier 竞态恰一个有效结果（本轮回答获胜全链路：恢复任务执行至 succeeded）+ 回答已被接受且任务已领取后取消被拒且恢复照常执行 + 已取消运行上的恢复任务 noop。
- 首跑失败与修复：取消后问题状态为 cancelled，重复取消被"全部非 open 即拒绝"误判为"问题已回答"——改为仅 answered 状态拒绝、cancelled+运行已取消幂等返回 duplicate；同时修复脚本在预期异常路径未回滚会话导致 FOR UPDATE 锁泄漏（表象为清理 DELETE 1205 锁等待超时，隔离探针证明锁模式本身无争用后定位到锁泄漏）。

### P02-05（2026-11-01 通过）

- 答案接受与恢复执行 `backend/app/modules/answers.py`：accept_answer 行锁问题行 → 归属/状态/答案规范校验 → 问题置 answered + resume_run 任务（幂等键 `resume:{question_id}`）同一事务一次提交；同答案重复=duplicate（不产生第二个任务）、不同答案=AnswerConflict；非本人/非 waiting_user 拒绝。
- execute_resume_job：Run succeeded→already_done（窗口重试不重复推进，run_finished 恰一次）；cancelled→cancelled noop；仅"有效 interrupt"（checkpoint 存在、停在 ask 节点、待恢复项与目标任务一致）才恢复；interrupt 失效 → fail-closed：Run failed + error.invalid_interrupt + error 事件，任务终态失败，不伪造成功。
- 在线验收 `backend/tests/p02_05_verify_answers.py` RESULT: PASS（11/11，真实 MySQL checkpoint + DB2Rest）：接受+任务同事务；重复/冲突/越权/非等待态拒绝；Worker 领取执行 succeeded（Company AA + Beer×100/Plums×30）；执行后任务重排队再领 → already_done；accept 后 delete_thread 模拟 checkpoint 丢失 → invalid_interrupt fail-closed。
- 测试要点修正：REPEATABLE READ 下读回断言前必须先结束当前事务快照（session.commit()），仅 expire_all 不足；ORM 实体断言改用列查询避免身份映射旧值。

### P02-04（2026-11-01 通过）

- 问题持久化与幂等（`minimal_flow.ensure_question`）：question_id = `run_id:node_id:sequence_no` 唯一约束；列齐备（node/seq/owner/kind/text/options/response_schema `{"type":"string","enum":["details","summary"]}`/snapshot_hash/interrupt_id `ask-detail:1`/status）；interrupt 载荷与问题行 question_id 对账。
- 在线验收 `backend/tests/p02_04_verify_questions.py` RESULT: PASS（5/5）：重放（delete_thread 后重跑 start_run，模拟 checkpoint 在 interrupt 提交前丢失）→ 问题行仍恰一条、同 id、状态 open，user_question 事件不重复（run_started 可重复），interrupt_count=1；随后作答 → succeeded、问题 answered 恰一次。

### P02-03（2026-11-01 通过）

- 最小运行器 `backend/app/modules/minimal_flow.py`（minimal-order-flow/v1）：
  - 图：load-order（orders+customers 真实查询，经 run_query_database 唯一入口，actor 授权在内编译）→ ask-user（ask-detail 节点，interrupt 提问"需要订单明细还是摘要？"）→ 条件路由（details→load-details：order_details+products；summary→直接 build-output）→ build-output。
  - 状态机与事件名对齐契约：queued→running→waiting_user→running→succeeded；run_started / run_step_updated（步骤行即步骤更新）/ user_question / user_question_resolved / run_finished；run_events 按 task 单调 sequence（唯一约束兜底并发，冲突重算）。
  - 运行内容快照与步骤结果：Run.inputs（flow 版本+order_id+actor）+ content_hash（sha256 流程版本）；每节点一行 run_steps（同 run+node 的 running 行原地更新——interrupt 后节点重放是同一次执行的延续，不新增行），output_summary/error/起止时间齐全。
  - 工具调用经 asyncio.run 走异步适配层（Worker 线程模型 + 同步图 + 同步 saver；P05 若转 async Agent 再评估）。
- 在线验收 `backend/tests/p02_03_verify_flow.py` RESULT: PASS（13/13，真实 MySQL checkpoint + 真实 DB2Rest）：A 查 30 号订单 → waiting_user（interrupt 载荷与问题行 question_id 对账一致，checkpoint 落库）；回答 details → succeeded，输出 Company AA + Beer×100/Dried Plums×30，步骤恰 4 行、事件恰 4 条、问题 answered；回答 summary → 不执行 load-details 直接输出；B 查 30 → 不提问直接 not_found 完成（授权在工具入口强制）、零问题行；无效回答在 resume 入口被拒且运行保持 waiting_user 可重新回答。验收后清理全部运行行与 checkpoint。
- 首跑发现并修复：步骤记录原按 (run,node,index) 唯一+冲突更新，但 running→succeeded 两次调用各自取新 index 导致重复行、resume 重放 ask 节点又多一行；改为绑定同 (run,node) 的 running 行原地更新后步骤恰每节点一行。

### P02-02（2026-11-01 通过）

- 任务队列实现 `backend/app/modules/scheduler.py`（真实 MySQL，双连接验收）：
  - 原子领取：`SELECT ... FOR UPDATE SKIP LOCKED` 选行（`status=queued` 或 `running 且 lease_expires_at<=NOW()`，FIFO by created_at）后按领取条件 UPDATE 翻转持有权；时间基准一律 MySQL 服务器时间，避免应用时钟偏差。
  - 所有权保护：每次领取 `ownership+1`；续租/完成/失败/重排队全部带 `claimed_by+ownership+running` 条件，被接管后旧 Worker 写入 rowcount=0。
  - 幂等入队：同 idempotency_key 返回既有任务；非重复键冲突（如外键）原样抛出，不误吞。
  - 失败处置 `release_or_fail`：attempt < max_attempts 回 queued 可重领，否则终态 failed 并记录 last_error。
- 在线验收 `backend/tests/p02_02_verify_scheduler.py` RESULT: PASS（13/13）：幂等入队单行；a 领取后新鲜租约内 b 领取不到；持有者续租推后租约、非持有者续租被拒；租约过期后 b 接管（ownership/attempt 各 +1）；接管后 a 的 complete/renew/fail 三种写入全被拒而 b 成功（旧 Worker 不能覆盖新 Worker 状态）；FIFO 顺序；双线程重叠事务并发领取 4 任务恰一次（2+2 unique=4）；max_attempts=3 内 requeued/requeued/failed 且 attempt 1/2/3。用后按幂等键前缀清理任务行。
- 回归 `backend/tests/test_scheduler.py` 4 passed（幂等入队/接管+旧写拒绝/重排队至终态/外键错误不误吞）；后端全套 pytest 36 passed。
- 附带修复：`jobs_models.py` 导入 `runtime_models` 注册 runs 外键目标表（此前单独使用 Job 模型会 NoReferencedTableError）。

### P02-01（2026-11-01 通过）

- 版本锁定核验：安装版本与 `backend/requirements.txt` 钉死版本逐一一致（langgraph 1.2.19 / langgraph-checkpoint 4.3.1 / langgraph-checkpoint-mysql 3.0.0 / pymysql 1.1.2 / langchain 1.4.7 / langchain-core 1.7.3）；`pip check` 无冲突。
- 在线验收 `backend/tests/p02_01_verify_checkpointer.py` RESULT: PASS（8/8，真实 MySQL）：
  - 初始化：`saver.setup()` 连调两次幂等，四张 checkpoint 表齐全（checkpoints/checkpoint_blobs/checkpoint_writes/checkpoint_migrations）。
  - 保存：真实 LangGraph 运行至 interrupt，checkpoints 表按 thread 落 3 行。
  - 读取：get_state 读回暂停点（next=('ask',) 且有 tasks）。
  - 重启恢复：独立子进程（新解释器、新连接、重新编译图）读回同一暂停点并 `Command(resume="summary")` 继续到完成——比 P00 预检（同进程新图实例）更强，模拟真实 Worker 重启。
  - 清理：`delete_thread` 后该 thread checkpoint 行归零。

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

- P05-06 问题表单与答案提交：`apps/user-web/src/components/workspace/QuestionForm.vue`（唯一操作表单）、`QuestionCard.vue`（正文历史只读卡片 + 已选高亮）、`ChatPanel.vue`（timeline 问题行 + 输入区上方挂表单）、`apps/user-web/src/stores/chat.ts`（submitAnswer/reopenStream/waitingPoll/questionHistoryOf/submittedQuestions）、`packages/api-client/src/contracts.ts`（AskUserKind 扩展）
- P05-05 用户端工作区：`apps/user-web/src/views/ChatView.vue`（四区组装与路由同步）、`apps/user-web/src/stores/chat.ts`（会话/快照/SSE/事件补拉）、`apps/user-web/src/components/workspace/`（IconNav/CategoryPanel/ChatPanel/Composer/ProcessGroup/QuestionCard/RightPanel）、`apps/user-web/src/router/index.ts`（/chat/:conversationId）、`packages/api-client/src/{contracts,endpoints}.ts`（P05-03/04 真实线协议视图与 SSE）；Worker 收敛修复 `backend/app/modules/worker.py`（_converge_orphaned_run）、chat 工厂修复 `backend/app/modules/conversations/agent_runner.py`、回归 `backend/tests/test_conversations.py`
- P04-05 model_calls 落库：`backend/app/modules/models/call_log.py`（build_call_row/record_call_result/币种汇总）、`backend/migrations/versions/7c2f1a90e4d3_p04_model_calls_metering.py`、回归 `backend/tests/test_call_log.py`
- P04-04 统一模型调用入口：`backend/app/modules/models/model_entry.py`（PinnedModelConfig/CallContext/ModelEntry.chat/AttemptRecord/build_entry/pin_current_config）、回归 `backend/tests/test_model_entry.py` / `test_model_entry_pinning.py`
- P04-03 连接测试与管理 API：`backend/app/modules/models/connection_test.py`、`backend/app/api/admin/providers.py`、回归 `backend/tests/test_connection_test.py` / `test_provider_admin_api.py`
- P04-02 Key 加密：`backend/app/modules/models/keycrypto.py`（Fernet v1 信封 + sha256 指纹 + fail-closed）、回归 `backend/tests/test_provider_keys.py`
- P04-01 Provider 配置：`backend/app/modules/models/provider_models.py`（四表 ORM）、`backend/app/modules/models/provider_service.py`（修订/指针/快照服务）、`backend/migrations/versions/43d764fdc208_p04_provider_and_price_tables.py`（含 DeepSeek 模板种子）、回归 `backend/tests/test_providers.py`、用量计费内核 `backend/app/modules/models/usage_billing/`（Codex 分支合入）
- P02 实测记录：`docs/technical-validation.md`
- P02 验证脚本：`backend/tests/p02_01_verify_checkpointer.py`、`p02_02_verify_scheduler.py`、`p02_03_verify_flow.py`、`p02_04_verify_questions.py`、`p02_05_verify_answers.py`、`p02_06_verify_cancel_race.py`、`p02_07_verify_worker_slot.py`、`p02_08_worker_proc.py`（子进程执行器）、`p02_08_verify_kill_windows.py`（强杀扫描）、`p02_acceptance.py`（阶段验收汇总）、`test_scheduler.py`（单元）
- P02 运行器与队列：`backend/app/modules/minimal_flow.py`（最小流程/运行器/对账）、`answers.py`（答案接受/取消/恢复执行）、`worker.py`（执行循环）、`scheduler.py`（领取/租约/所有权）、`jobs_models.py`
- P01 验证脚本：`backend/tests/p01_verify_baseline.py`（P01-01 账号隔离与订单 30 锚点）、`backend/tests/p01_02_verify_gateway.py`（网关鉴权与隔离）、`backend/tests/p01_03_verify_catalog.py`（目录与网关一致性）、`backend/tests/p01_04_verify_query_tool.py`（query_database 全链路）、`backend/tests/p01_05_verify_scopes.py`（A/B 授权隔离）、`backend/tests/p01_06_verify_cases.py`（订单 30 与四类异常案例）、`backend/tests/p01_07_verify_demo_data.py`（合成库存/工单）、`backend/tests/p01_08_verify_mapping.py`（O1001 映射可执行验收）、`backend/tests/p01_09_verify_grants_reset.py`（受限授权与重置）、`backend/tests/test_data_catalog.py`、`backend/tests/test_query_database.py`、`backend/tests/test_authorization.py`（单元）
- P01-08 映射说明：`docs/northwind.md`《O1001 演示映射与测试身份》章节
- P01-07/P01-09 演示数据：`scripts/demo/init_work1_demo.py`（幂等初始化 + `--reset` 仅重置自建样例，均只作用于 work1_demo）
- P03-06 两端登录与状态恢复：`backend/app/api/admin/main.py`（GET /api/admin/me）、`packages/api-client/src/endpoints.ts`（AuthApi）、`apps/user-web/src/{lib/api,stores/session,views/LoginView,views/ChangePasswordView,views/HomeView,router}.ts|vue`、`apps/admin-web/src/` 同构、`packages/ui/src/components/AppButton.vue`（nativeType）
- P03-05 账号启停：`backend/app/modules/identity/service.py` set_user_status、`backend/app/api/admin/users.py` PUT /{id}/status、复查点 `minimal_flow.py`（create_run/start_run/fail_run_with_error）与 `answers.py`（accept/cancel/execute_resume_job）、验收 `backend/tests/p03_05_verify_account_status.py`、回归 `backend/tests/test_account_status.py`
- P03-04 执行上下文：`backend/app/modules/tools/authorization.py`（身份表 ActorScope + 缓存失效）、`backend/app/modules/ownership.py`（统一归属校验）、`backend/app/api/admin/users.py`（用户维护 API）、测试基座 `backend/tests/actor_harness.py`、验收 `backend/tests/p03_04_verify_context.py`、回归 `backend/tests/test_authorization.py` / `test_admin_users.py`
- P03-02 会话与认证：`backend/app/modules/identity/sessions.py`、`backend/app/api/auth.py`、验收 `backend/tests/p03_02_verify_auth.py`、回归 `backend/tests/test_auth.py`
- P03-01 身份模块：`backend/app/modules/identity/`（models/passwords/service/bootstrap）、`backend/migrations/versions/5f7632725ca7_p03_identity_tables.py`、验收 `backend/tests/p03_01_verify_identity.py`、回归 `backend/tests/test_identity.py`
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

P04 已执行并通过（DeepSeek 兼容网关，模型 deepseek-v4.1-flash；Key 从 zcode Provider 配置运行时读取注入，不写入任何源码、文档、截图或版本库）：
- 流式输出与取消/超时：P04-04、P04-07 在线验证（首增量、增量序列、取消后 cancelled + usage 不完整 + final NULL）。
- 结构化工具调用：P04-03 与 P04-08 连接测试真实网络验证（网关实测拒绝 forced_object → 阶梯降档 required_string 成功发起 get_weather；basic 响应正常）。
- 逐次用量与金额：P04-05/P04-07 在线验证（A/B 用户精确定数 final=9/1000000 USD 级、系统归属 3 条待确定、汇总分组正确）；P04-08 页面视图复验（0.0000237 USD + 待确定 3 条 + 未知币种组）。
- 页面全流程与不含密钥的测试记录：docs/provider-verification-record.md。

P08 阶段验收在线验证已执行并通过（同一网关与注入方式）：真实模型对话自主走仓库三工具（browse_skill_repository 搜索→install_skill 安装，运行 4 条计费行；数据库核对副本哈希一致、事实行 installed、权限不增、upload 意图闸门零落库），详见「P08 阶段验收」小节。

P09 阶段验收在线验证已执行并通过（同一网关与注入方式）：管理台 GUI 真实连接测试（双项 succeeded，3 条系统计量）+ 新建用户真实对话计量（2 条 chat 行归属 p9acc-demo、USD 合计 0.00213726、价格快照取管理员当场所配修订），详见「P09 阶段验收」小节。

P10-01 真实模型复跑已执行并通过（同一网关与注入方式）：连接测试 GUI（tested_at 修复后时间正确显示）+ A01 订单 30 真值 + A03 制作全链（试运行双路径、两问、save_draft→save_revision 修订 2）+ A04 隔离 + A14 计量归属（27 行 chat USD 0.037599096 / 3 行系统待确定），详见「P10-01 验收矩阵执行」小节与 `docs/acceptance-report.md`。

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

- A22（UI 与响应式）**通过**：P10-05 修复视觉/布局（全局 CSS 重置、四区对齐效果图、浅深双主题、正文富文本、问题卡片与工作区头部），P10-06 补齐响应式——共享 `useViewport()` 四档断点 + 两端 `@media`，用户端 /chat 七档、管理台五页、用户端主从三页逐档实测通过（文档级横向溢出 0），列表/导航抽屉、详情覆盖视图、`.ui-table-scroll` 局部滚动、44px 触控目标与焦点恢复全部实测；P10-07 补齐长内容与异常态——长回答/长表格/190 字符无断点名/四处空列表/双路径失败态/输入法组合态/滚动保持/连点去重逐项实测，并修复五处真实缺陷。数据见 `docs/acceptance-report.md` A22 行与「长内容与异常态（P10-07）」节。
- 其余矩阵项均为通过（本轮实跑或引用既有验收）；A07/A16/A17/A18 的进程级 E2E 与 A08/A09/A13 的并发/权限复核分别归属 P10-02/P10-03 执行，见验收报告对应行。

## 下一项任务与执行入口

P10 阶段任务已全部完成（P10-01 ~ P10-09），下一步为阶段验收与技术决策登记：按计划第 6 节矩阵复核 A01~A24 的最终结论（本轮基线为 P10-09 提交），把各阶段增量证据与新产生的提交哈希汇总进 `docs/acceptance-report.md`；随后进入 P11 部署打包与交付。执行入口：先把 `docs/development-plan.md` 的 P10 交付物口径与验收报告逐条对照，确认没有「未运行/跳过/仅模拟」被写成通过（本次显式任务的跳过项已在报告中标注为不计入通过），再核对 `scripts/Ci.ps1` 的默认门禁能在干净环境复现（含 MySQL 前置失败时的 exit 2 行为）。

## 新增或修改的技术决策及原因

- P10-09 技术决策：门禁分「默认 / 快速 / 显式」三档而不是一个大脚本全跑——真实模型要花钱且要凭据、浏览器要起三个服务，把它们塞进默认门禁的结果是「本地跑不动 → 要么跳过要么关掉」，最终门禁名存实亡。默认门禁只保留「不通过就说明代码坏了」的项，而且**真实 MySQL 是硬前置**：库不通就 `exit 2` 而不是降级成单元测试——降级报绿是本项目最不能接受的失败模式（等于把「集成未验证」写成通过）。`-Quick` 存在的理由是让没有数据库的机器仍能验证纯逻辑，代价是明示「不含集成」。分组用源码扫描自动打标记而不是让 36 个模块各写一行 `pytestmark`：前者新增测试自动归类、不会漏；后者一旦有人忘写就会把连库用例混进快速门禁。判定取「只要提到会话工厂/应用工厂就按集成算」的保守方向——多标一个的代价只是快速门禁少跑一项，漏标的代价是快速门禁在无库环境下挂掉或（更糟）悄悄连了生产库。真实模型凭据只认环境变量、不读库里的 Provider 配置：库里的 Key 是**业务资源**，用它可以跑通测试却掩盖了「凭据配置本身可能有问题」，而且测试代码顺手读库会诱使人把密钥打印出来排查。脚本层专门处理「pytest 全 skip 也是退出码 0」这个坑：按输出里的 `skipped` 辨认并记成 `[SKIP] ... NOT a pass`，再加一行「跳过不等于通过」——计划原文要求「不能将未运行、跳过或仅模拟通过写成首版通过」，这条必须在工具层有牙，而不是靠人记得。浏览器层刻意不引入 Playwright：几百 MB 的浏览器下载会让 CI 从可用变成没人愿意跑，而 P10-05~07 已经用真实浏览器逐项验证过交互；这里只锁「页面确实被服务出来、受保护接口不 5xx」这类回归信号，属于低成本高收益的部分。

- P10-08 技术决策：上限用「单一声明处 + 逐项来源」而不是各模块各自 `getenv`——六类上限原本分散在五个模块，值相同但无处可查，配置项与执行常量还会各自漂移（`QUERY_MAX_LIMIT` 就是定义了却没人读的极端案例）。`load_limits()` 刻意不缓存：只有十几次 `getenv`，相对一次模型/查询请求可忽略，换来「改环境变量后下一次调用即生效」，也让测试能直接覆盖后断言而不必重载模块。非法值不静默生效而是回退默认并在来源上标 `default(invalid)`——一个拼错的 `QUERY_MAX_LIMIT=abc` 若悄悄按默认跑，运维会以为限额已生效；把它暴露在 `/api/limits` 里比在日志里打一行更有用。查询上限做成「资源目录值与全局值取更严者」而不是替换资源值：资源各自的 `max_limit` 是业务口径（订单 200、工单 100），全局闸门是兜底（防新资源误配超大），两者语义不同，不能互相覆盖；同理超时取三者最小，且错误提示里的预算数字必须与实际使用的 `budget_ms` 同源（原先提示写资源值、实际按更小值超时，日志会误导排查）。清理策略把「事件」与「修订」分成两段、各自干跑，而不是一个 `cleanup()` 全清：两者的风险等级完全不同（事件是可重放的派生数据，修订是历史锚点），运维需要能只对其中一类动手。事件清理只碰终态运行——进行中运行的事件是 SSE 补发的唯一来源，删了就无法续流；运行行/步骤/消息/计费一律不删，账目与结论不属于「可清理」范畴。修订清理用「最近 N 个 + 引用保护」双条件而不是单一时间窗：数量口径能防无限增长，引用保护保证不会删掉历史运行的锚点（`runs.skill_revision_id` 是回读快照与展示「当时用了哪版」的依据），代价是实际保留数可能大于 N——这是有意的取舍，报告里把这类计入 `protected` 而不是假装删干净了。`dry_run` 默认 True 是刻意的失败安全：误调用最多打印一份报告，不会因为参数写错就删数据。

- P10-07 技术决策：长名折行用 `overflow-wrap: anywhere` 而不是 `word-break: break-all`——`anywhere` 参与 min-content 宽度计算（flex/grid 项据此收缩），`break-all` 不参与，仍会把容器撑开；也不用 `break-word`，它同样不影响 min-content，在 flex 项里无效（这正是本轮三处 `h1` 撑到 2551px 的根因）。文本一律「一维省略号 + `title`、二维局部横滚」是既有约定的延续：单行列表标题截断后必须能看全名，表格保留全部列。错误呈现分工是「原因在前、技术码在 `title`」——`code` 给排查、`detail` 给用户，但后端 `detail` 是 `str(exc)`，因此前端剥一层异常包装（`humanReason()`），且只剥已知形态、不改写内容，避免前端自造业务语义。提交类幂等标记的规则是「任何 `await` 之前置位、单一 `finally` 释放」：本轮先修连点 409 时把置位提前，随即发现新建会话失败的两条 `return false` 会让标记永久占位、发送按钮永久禁用，于是把整个函数体收进同一个 `try/finally`——状态标记的作用域必须覆盖所有退出路径，而不是只覆盖「主流程」。工作区标题兜底放在 store 的会话级 `skillNames` 而不是组件里临时读接口：引用技能不产生成果事件，名称只在「用户选中那一刻」确定，组件拿不到这个信息；同时让预选即选中（`preselectSkill`），把「名称」和「选中」两件事在同一个动作里完成，避免标题有名字但正文仍空白的不一致。

- P10-06 技术决策：断点用共享 `useViewport()`（一个 window resize 监听 + computed 派生四档）而不是每组件各建 `matchMedia`——多个 matchMedia 在快速拖拽时可能在不同帧读到不同状态，共享一个 `width` ref 保证同一渲染周期内所有组件看到同一档；反过来也刻意不做 rAF 节流（resize 本身低频，Vue 已合并渲染，而 rAF 在后台/隐藏标签页会被暂停，实测导致断点永不更新）。列表/导航抽屉用 `v-show` 而非 `v-if`：抽屉里是会话列表与筛选条件，`v-if` 会重建组件并丢滚动位置与输入态；配套要求是「关闭」只能改可见性、不能卸载。自动收起记「意图」（`autoCollapsed`）而不是每次都按断点重算：用户手动收起的列表在空间恢复时不该被强行弹开，只有系统自己收起的那次才还原。焦点恢复必须 `nextTick` 后做——入口按钮挂在 `v-if` 上，同步调用时 ref 仍是 null（实测焦点落回 BODY）。表格不缩列而横向滚动：列是验收口径里的数据字段（状态/时间/金额），压成竖排或隐藏列都会让窄屏读不到完整信息，`.ui-table-scroll` 保留全部列并给出显式 `min-width`；描述性长文本列（审计的动作/对象/原因、运行摘要）保留折行，因为它本来就没有「单行」语义。窄屏把图标导航也收进抽屉：56px 在 390 宽下占 14% 且导致列表右缘越出视口（实测 x=56 + w=390 = 446 > 390），导航入口移到列表头后内容才能满宽。

- P10-05 技术决策：主题采用 CSS 自定义属性双套 token（`packages/ui/src/styles/theme.css`，`:root` 浅色 + `html[data-theme='dark']` 覆盖，62 个令牌名逐一对齐）而非组件内条件类名——四区结构在两套主题下完全相同，只有取值不同，条件类名会把「主题」泄漏进每个组件的模板；切换入口放在账户弹层而不是新增顶栏控件，因为两张效果图都没有主题开关位置，新增控件会改动已确认的布局。分类列表故意在两套主题下都保持深底：效果图的浅色主题本就是「深列表 + 浅主区」，深色主题才把主区也压深，若让列表在深色下跟着变浅就会丢掉「导航/列表更深一层」的视觉规范。过程事件按 `(run, call_id)` 查重而不是给事件加唯一索引——事件表已有 `(task_id, sequence)` 唯一约束管顺序，跨进程重放的去重条件是业务键，用现有 `event_exists` 承担可避免一次迁移。Markdown 用自写解析器渲染 VNode 而非引入 marked/DOMPurify：需求只覆盖模型回答的常见子集，`v-html` + 消毒会引入第二套信任边界，而按段插值渲染的文本节点天然不可注入；代价是未覆盖嵌套列表等边缘形态（按原文段落显示，不吞内容）。
- P06-05/06 技术决策：包文件存应用库（skill_files 文本列）而非磁盘目录——修订不可变与"文件按修订+路径唯一"用唯一主键即闭环，天然没有符号链接/磁盘路径攻击面（路径规则仍按 P06-06 语义全量校验：绝对/盘符/反斜杠/../白名单外一律拒绝）；读取侧白名单外与不存在统一返回"不存在"，不给出可探测的边界信息。内容哈希取"路径排序 + 每文件内容 sha256"的链式摘要而非整包原文 sha256——避免把大原文重复读入内存，且同内容不同顺序的文件集哈希一致（规范化语义）。统一校验在保存时以真实工具契约执行（contracts.py 完全替换校验器默认目录：datasource const、资源 enum、limit/offset 与适配层同限），错误码@配置路径随 SkillFileRejected 返回——模型生成（P07）与页面保存共用同一结果，即 codex-handoff 接入步骤 2"不建立第二套 DSL"；run_graph_checks=False 只供草稿（P06-07），正式保存必过全图校验。文件上限取值：workflow.json 1 MiB 与校验器 MAX_BYTES 对齐（同一配置两个上限会漂移），SKILL.md 64 KiB / examples 与单篇 references 256 KiB / 总 2 MiB 首版够用且远小于 MEDIUMTEXT 列容量。当前修订指针外键用 use_alter 建表后添加——skill_revisions.skill_id 与 skills.current_revision_id 互为循环依赖，建表期 MySQL 无法解析。

- P05 阶段验收技术决策（run_finished 事件缺口对账）：终态落库与收尾事件维持「重要状态先持久化、再通知」两事务设计（事件只发布已落库状态，通知路径失败不丢状态），两事务之间的强杀窗口不由执行路径弥补——执行路径自身同样可能被杀；改为 Worker 空闲对账补写：NOT EXISTS 反连接找出缺 run_finished 的 succeeded/cancelled 运行，payload 的 status 以运行行为准（不对账期间的状态变迁做推断），emit_event 幂等保证重复对账无害；failed 不补——失败收敛 fail_run_with_error 的 error 事件与终态同事务落库，不存在窗口。对账挂在空闲轮询分支（不占执行、不加新进程），limit=10 防单轮长尾。

- P05-08 技术决策：滚动跟随定为「距底阈值 + 阅读暂停 + 入口回底」三件套而非强制吸底——执行中过程行高频到达，强拉会打断阅读；stickyBottom 阈值 80px 兼容近似底部（最后一行部分可见）与精确贴底，hasNewContent 只在"暂停跟随期间有新内容"时点亮（回底/点击入口即清除），避免常态小红点疲劳。切换会话必须重置跟随状态：旧会话的向上阅读位置若带入新会话，新会话打开即停在非底部且无入口可回底（内容不足一屏时按钮不可见）。IME 判定用标准 KeyboardEvent.isComposing（Chromium 组合输入期间 keydown 为 true、组合确认 Enter 不触发发送），不依赖已废弃的 keyCode 229。

- P05-07 技术决策：停止语义按运行状态分档——queued/waiting_user 可即时终态取消（无执行在途），running 必须经"受理（cancel_requested_at 闩锁）→ Worker 节点边界收敛"两段，前端 stopping 态即这两段之间的窗口；闩锁前端绑定运行（stoppingRunId）而非布尔残留，因为即时取消成功后旧值会让下一轮运行误显"停止中"。SSE 收线识别定为服务端重发最近问题事件作收线标记：重连客户端游标已越过 user_question，服务端只关流的话客户端无从区分"收线"与"断连"，重发该事件（客户端按 sequence 去重）既是收线信号又是补发兜底。EventSource 封装层自建重连（CLOSED 时 3s 重试）：按规范非 200/非 event-stream 响应会让 EventSource 永久放弃，经开发代理重启后端必然触发，原生重试不可依赖。执行预算按执行时段计：LangGraph started_monotonic 随状态跨 waiting_user 持久化，恢复前必须重置，否则用户等待计入 total_budget_seconds。环境结论：vite 开发代理不传播上游 RST 到浏览器既有 SSE 连接（悬死），断连提示在该拓扑下无法在线演示，属代理拓扑限制而非前端缺陷（生产直连/网关会传播）；Windows venv 启动器（python.exe）会派生系统 Python 子进程，杀父不杀子会留下占用端口的孤儿进程，进程管理须按进程树终止（taskkill /T）。

- P05-06 技术决策：问题表单的唯一性收敛为「正文只读历史 + 输入区上方唯一操作表单」两件套，而非卡片内嵌表单——两处可提交会在重复响应/取消竞态时给出互相矛盾的操作结果；提交冲突一律以后端裁决为准（duplicate 幂等算成功、cancelled/answered 拒绝后重取快照如实呈现），前端 submittedQuestions 仅作"答案已提交，正在继续"的过渡窗口记忆。等待期事件流跟随定为「短轮询 + 状态翻转强制重开」：服务端在 waiting_user 排空后收线，答案接受到运行恢复之间无事件可订阅，1s 轮询快照检测离开 waiting_user 后必须用 reopenStream（closeStream + 重建）而非 openStream——后者按 runId 去重，旧流已收线、同 id 直接跳过，会漏收 user_question_resolved/run_finished 使界面停在等待态（实测踩中）。AskUserKind 双拼写并集：契约文档（runtime.md §4 information/selection/confirmation）与后端实际写入（choice/text）不一致是既有事实，前端按并集识别并在 contracts 注明，待后续阶段统一后再收敛。

- P05-05 技术决策：前端恢复模型定为「快照基线 + 事件补拉」——快照只携带活动运行游标（active_run.last_sequence），终态运行 active_run 为 null，故按消息 run_id 补拉历史运行事件并按 sequence 去重；过程组因此能整页刷新完整重现（含失败态）而不重复，事件流（SSE）只负责活动运行。用户消息不做本地乐观回显：提交事务里用户消息与运行同一事务落库，发送后直接重取快照（P05-03 服务层语义），避免双份消息。过程组组件「挂载即终态初始即收起」用 watch immediate——事件流实时路径（running→terminal 过渡）与刷新补拉路径（挂载即 terminal）行为一致。Worker 收敛只处理 queued/running：waiting_user 的恢复路径是答案幂等重放而非任务重试，任务耗尽时收敛它会把可恢复的等待误杀为失败。真实链路验证时必须停 dev Worker 再跑后端测试：测试的 chat 注入只在测试进程生效，外部 Worker 会领取测试任务并用真实 Provider 传输执行（Provider 已被测试清理→外键失败/不可达），把测试运行顶成非预期终态（实测踩中：同一断言单跑通过、连跑失败）。

- P05-03 技术决策：落库辅助（事件/状态/问题行）经独立短事务会话提交，调用方事务只做行锁判定——因此任何"持 FOR UPDATE 行锁期间触发子表 INSERT"的组合都会自锁等待（InnoDB FK 插入需父行共享锁，实测等待 50s=innodb_lock_wait_timeout）；两条规则固化：先结束持锁事务再经独立会话落子表行，服务层非提交路径（拒绝/重复/冲突）必须回滚释放行锁后再返回/抛出。问题持久化放在 invoke 之后从 checkpoint 读待恢复 interrupt（执行器零数据库副作用），而非执行器 on_question 钩子内写库——链式追问的恢复任务里新问与旧问同场，钩子内直接落库会误路由（已答问题复用导致校验循环），checkpoint 事后对账天然幂等。测试会话在 REPEATABLE READ 下 expire_all 只重读同一快照：跨会话（Worker）写入要先用 commit 结束本会话事务才能看到新快照。

- P06 校验器预集成状态（2026-11-02，非 P06 验收）：codex/integrate-workflow 会话把 codex/workflow-validation 的纯离线校验模块（backend/app/modules/runtime/workflow_validation：workflow.schema.json + validation.py，115 项测试，docs/contracts/workflow.md 与 docs/codex-handoff.md 交接说明）预集成上主线并把 jsonschema==4.25.1 纳入 backend/requirements.txt；该模块不改业务执行、数据库模型或迁移。P06 计划项仍未勾选：真实工具 Schema/账号权限/技能保存/LangGraph 执行/父子任务接入与整体验收在 P06 阶段按 codex-handoff.md 的 zcode 接入步骤执行，届时以审查该已合入代码替代再次合并。

- P04-01 技术决策：当前选中用单行指针表（CHECK id=1）而非“最新一条隐式决定”——与架构文档“推荐版本是单独指针”一致，切换/回退都是指针原地更新，修订表保持只插入；连接配置与价格分两条修订链（架构文档“连接配置和价格分别修订”），指针同时锚定两者，切换时强制同 Provider 同 model；价格校验复用 Codex 内核 PriceSnapshot（数据库中任何一行价格修订都能还原为内核快照，DB 与纯函数规则不漂移）；模板价格取官方价格页高峰价（错峰半价），宁可高估不可低估，且模板只是可编辑起点（P04-03 连接测试实测后再修）；MySQL 8.4 将 CHECK 违反包装为 OperationalError（errno 3819）而非 IntegrityError，约束断言需同时接受两类异常。
- P03-06 技术决策：两端路由状态恢复各用用途正确端点（/api/user/me、/api/admin/me）而非用途无关的 /api/auth/me——Cookie 凭据解析对两端 Cookie 按固定优先级取值，两端会话并存时用途无关恢复会拿到错误身份；会话状态不进 localStorage/pinia 持久化，每次刷新由 restore() 现查（服务端会话撤销/过期/停用即时生效，前端无陈旧登录态）；共享按钮组件 AppButton 补 nativeType 透传（样式 type 与原生 type 分离），表单内提交按钮必须显式 native-type="submit"。
- P03-05 技术决策：停用=会话级联撤销（reason=account_disabled）+ 授权缓存失效 + 复查点 fail-closed 三层叠加——旧会话被撤销、即使漏撤销 authenticate 仍按账号状态拒绝、执行上下文解析为 None；等待中（未回答）的运行冻结而非销毁（accept/cancel 拒绝、问题保持 open，重新启用后同一运行可继续），已回答待恢复的运行在恢复复查失败时终态 failed（error=actor_unavailable）——绝不伪造成功也不静默挂起，与 P02-05 invalid_interrupt 同一 fail-closed 语义；禁止自停（管理台唯一管理员自停即自锁，恢复需 CLI bootstrap 新管理员）；启停幂等语义=同状态重复设置返回当前状态、撤销数 0。
- P03-04 技术决策：执行上下文以 user_id 为主键解析（用户名可变、id 不变）；ActorScope 不做长生命周期缓存（每次解析现查身份表，仅 order_id 白名单做进程内缓存并在范围替换时失效）——授权变更的最长生效延迟=一次 HTTP 请求；管理台代理查询用请求体 actor_user_id 而非自定义头（可校验、可审计、进 OpenAPI 契约）；对象归属校验收敛 ensure_owned 单点、异常类型注入，服务层错误契约不因 HTTP 层引入而漂移；测试身份全部走真实用户与授权行（create_user + scopes），彻底删除静态映射，越权用例成为真实行级所有权验证。
- P03-02 技术决策：会话令牌 256 位 secrets 一次性下发、库中仅 sha256（失窃不可逆推）；登录失败统一 login_failed 且未知用户走哑 argon2（不泄露账号存在性、耗时一致）；本人改密保留当前会话、撤销其余，管理员重置撤销全部（对应"管理员已知凭据变化"更强的语义）；用户端/管理台会话以 purpose 域隔离，跨域令牌一律 401；关键列写更新用显式 UPDATE 而非 ORM 属性赋值（expire_on_commit=False 下身份映射旧对象同值赋值不产生脏标记，会漏写列——实测踩中并回归锁死）。
- P03-01 技术决策：口令用 argon2id（argon2-cffi 默认参数，自带随机盐）；会话令牌只存 sha256 哈希、原始令牌仅下发客户端（库泄露不可复用会话）；授权范围用独立表 user_customer_scopes 而非 JSON 列（P03-04 可按 user_id 直接 JOIN 出 ActorScope，且授权变更可审计）；bootstrap 幂等语义=「同名已存在即跳过、绝不重置口令」，生成口令仅控制台一次性展示并强制首登重置——满足"不写死可公开使用的默认密码"；MySQL 迁移 downgrade 不先删外键依赖索引（错误 1553），直接 DROP TABLE 由引擎连带清理。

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
- 关键文件补充：P02 队列 `backend/app/modules/scheduler.py`、P02 验证脚本 `backend/tests/p02_01_verify_checkpointer.py`、`backend/tests/p02_02_verify_scheduler.py`、回归 `backend/tests/test_scheduler.py`。
- P02-02 技术决策：租约判定用 MySQL `NOW()` 而非应用时钟（多进程时钟偏差不可控）；领取用 `FOR UPDATE SKIP LOCKED`（并发领取不互相等待也不重复发任务）；所有权=单调递增整数而非随机 token（接管次数可观测，条件更新可直接比较）；失败重试与终态判定收敛在 `release_or_fail` 一处（attempt 由领取动作递增，避免调用方自行计数）。
- P02-05 技术决策：答案接受与恢复任务入队同一应用事务（WAL 语义），窗口重试靠任务幂等键 + execute 侧 already_done 对账，而非分布式锁；interrupt 有效性三条件（checkpoint 存在/停在 ask/待恢复项匹配）不满足即 fail-closed 失败，不做"猜测恢复"。
- P02-06 技术决策：取消与回答同序加锁（先问题行后运行行）串行化竞态，"先到者形成唯一有效结果"由状态校验闭环（取消后问题 cancelled→回答被拒；回答后问题 answered→取消被拒），无需额外仲裁表。
- P02-07/08 技术决策：等待用户=任务终态完成（不持槽、不轮询、零请求），等待态完全持久化（问题行+checkpoint+Run 状态）；崩溃恢复一律"先对账后执行"（读 checkpoint 实际进度决定回放/收敛/续跑），事件发布按 payload 关键字段幂等去重——比"盲目从头重跑"少副作用，比"仅状态标记"能覆盖更多窗口。
- 验收脚本读取断言值用列查询（`select(Job.attempt)`）而非 ORM 属性：同会话身份映射在 expire_on_commit=False 下会返回过期对象属性，多次重领同一任务时引用是同一 Python 对象。
- Node 采用本地 `.tools\nodejs`（v22.23.4）而非系统安装：系统 PATH 无 Node，离线环境从 npmmirror 引导，避免污染系统环境；所有脚本优先使用该目录。
- pip 使用阿里云镜像、npm 使用 npmmirror：pypi.org 与 registry.npmjs.org 在当前网络不可达（TLS 拦截）。依赖版本全部锁定到 `backend/requirements.txt`。
- `pytest` 锁定 8.4.1（9.x 与 pytest-asyncio 1.2.0 冲突）；`structlog` 25.5.0（镜像最新）；`langchain` 采用 1.4.7（镜像可用版本）。
- LangGraph checkpoint 表不由 Alembic 管理：适配器 `setup()` 自建且随版本演进，迁移层显式排除（EXCLUDED_TABLES），避免双向管理冲突。
- MySQL checkpoint 排序规则修复放在应用层子类（`FixedCollationPyMySQLSaver`）而不是改数据库排序规则：后者需重建库并违反"保留现有数据"约束。
- API 路由前缀：用户端 `/api/user`，管理台 `/api/admin`，健康检查 `/api/health/*`，OpenAPI `/api/docs`。
- 前端 dev server 显式绑定 `127.0.0.1`：Vite 7 默认 localhost 仅绑 IPv6 回环，双域名模板（P11）主机名解析到 IPv4。
- P11 本地 Docker 部署切片（2026-11-08）：`deploy/` 独立部署栈（compose 项目 `skilltailor-deploy`）落地——API/Worker 共用后端镜像，用户端与管理台各自 nginx 镜像经 `/api` 反代同一 FastAPI（SSE 禁缓冲、3600s 读写超时），MySQL/DB2Rest/API/Worker 不发布宿主机端口；`db-init`/`app-init` 一次性幂等初始化（Northwind → 应用库迁移 → 默认管理员 → 合成演示库）；秘密由 `deploy/generate-env.sh` 生成于已忽略的 `deploy/.env`。演示初始化脚本支持环境变量覆盖连接地址（默认行为不变）。验收：八服务就绪、双入口 ready、管理登录、重启数据保留、初始化幂等重跑、开发环境零影响。详见 `docs/tasks/p11-local-docker-deploy.md`。
