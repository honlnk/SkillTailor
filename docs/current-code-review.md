# 当前代码审查与历史问题复核

审查日期：2026-11-06（America/Los_Angeles）。交付时代码基线：`main@648ff01`；审查起点为 `648ff01`。期间提交历史变化，但两者文件树均为 `0fa76417a4d7650b345a593355deb8c5363ceaeb`，`git diff 648ff01 HEAD` 为空，以下代码结论及验证结果适用于交付时基线。完整提交见 [验证摘要](review-evidence/2026-11-06/validation-summary.json)。

本轮对照当前代码逐项复核原自动任务的 20 项问题，并扩展审查认证与授权、对话和技能运行、仓库、计费、前端及 CI 链路。**历史问题 17 项仍存在，3 项已修复；另外确认 8 项问题，续编号为 21—28。** 本轮仅更新审查文档和复现材料，未修复业务代码，自动任务保持暂停。

“仍存在”表示当前代码保留对应缺陷，且有下列代码或定向复现支持。“已修复”针对原问题，不表示整个模块全部通过验收。P1 表示应优先处理的数据、权限或关键流程问题；P2 表示功能、契约或门禁问题。

> **修复进展（2026-11-07）**：本文档全部结论以 `main@648ff01` 交付基线为准，以下修复记录不改动上表与各问题描述本身。缺陷修复计划见 `docs/defect-remediation-plan.md`，进度见 `docs/development-progress.md`。F0「测试隔离与门禁可信」（问题 17、23、24、25）已完成：测试按 `unit` / `integration` / `online` / `real_model` 目录显式分类；快速门禁断网实测通过（196 项离线 + 前端）；集成执行强制显式独立测试库、缺前置判「未完成」；问题 17 的无过滤整表清理已改为按用例范围清理并加 AST 守卫防回潮。默认门禁已在真实 MySQL（`mysql-3306` 容器）实测五步全过 exit 0：全新库校验、`alembic upgrade head` 连续两次成功、478 passed / 0 skipped（结构化结果逐用例核对）、前端 typecheck + 双前端 build、默认应用库前后快照 CHECKSUM 一致；首轮快照并抓到测试向 work1 写入 checkpoint 表的真实泄漏（已修复）。问题 17/23/24/25 自此视为已修复。
>
> **F1「身份、权限与上传内容安全」（问题 18、21、26、27、28）已完成（2026-11-07）**。问题 18：[screening.py](../backend/app/modules/repository/screening.py) 新增 `scan_json_key_credentials` 结构化解析标准 JSON 嵌套对象/数组中的敏感键及值，赋值型正则补引号容忍兜底；凭据类发现门禁化——阻断发布（`set_version_status`）、新安装/升级（`install_version`/`upgrade_version`）与推荐（`set_recommended_version`），版本视图 `credential_blocked`、技能清单 `repository_credential_risk`（API 层组合，skills 模块保持与仓库解耦）；`scripts/rescan_repository_packages.py` 复扫既有包（无密文输出、预演/落库、拒测试模式、幂等重跑），对 work1 实跑为零命中（共享仓库当前为空）。问题 21：`users.authorization_version` 持久化授权版本（迁移 e8a2c4d9f1b6），客户范围/状态变化同事务递增；订单白名单缓存按（用户， 版本， 范围）隔离，两真实 OS 进程改权收敛测试通过。问题 26：待改密会话在 `_authenticate_request` 统一 403（password_reset_required），仅 /auth/me、/auth/password、/auth/logout 豁免，改密后恢复。问题 27：agent 图每轮模型请求前、模型返回进入工具前、每个工具调用前经 `identity_guard` 重解析身份（不可解析即 actor_unavailable 关闭式失败）；模型请求在途停用后：在途用量如实记录、返回后不执行工具不再发起下一轮请求、已提交动作保留记录。问题 28：用户业务路由统一接入 `enforce_mutation_origin`（Cookie 写请求来源白名单），Bearer 与安全读方法不受影响。后端 522 passed / 0 failed（含 24 个失败先行回归）；`scripts/ci.py` 默认门禁五步全过 exit 0。问题 1–16、19、20、22 尚未开始修复，上表结论不变。

> **F2「问题、草稿与取消一致性」（问题 2、9、10、11、12、R-03）已完成（2026-11-07）**。问题 9：[crud.py](../backend/app/modules/skills/crud.py) `save_revision_from_draft` 进入服务即锁定技能行，读草稿、全图校验、建修订、移指针、清草稿同一事务（与 `save_draft` 共用同一把行锁），双事务+屏障交错实测并发草稿不丢失。问题 2：[service.py](../backend/app/modules/conversations/service.py) 停止判定与 [answers.py](../backend/app/modules/answers.py) 取消判定只把仍开放的问题视为可取消对象——历史已答问题不再阻止停止；「答案已受理、恢复任务排队」窗口拒绝停止/取消，先提交者获胜，三屏障并发实测恰一方生效。问题 10/R-03：[runner.py](../backend/app/modules/skills/runner.py) 确认节点仅在存在 `on_reject` 时挂条件边，省略分支的合法工作流可编译运行，拒绝在节点内抛 `SkillRunCancelled` 走统一取消收敛。问题 11：技能问题序号由检查点 path 推导（`_ask_sequence`，重放稳定）；对话问题标识随 interrupt 载荷持久化（`{run_id}:agent-ask:{sha256(call_id)[:12]}`），恢复按标识精确匹配，崩溃接管/答案未消费重试不再产生幻影问题行，历史检查点无标识载荷时退回文本匹配（兼容口径）。问题 12：`_finalize_cancelled` 锁前读图、锁内同事务写执行路径与终态、事件幂等补发、父任务唤醒一次——「持运行行锁另开会话更新同一行」的 50 秒自锁消除，运行中取消与 Worker 启动发现取消均 <15 秒。后端 534 passed / 0 failed（522 基线 + 12 新增）；`scripts/ci.py` 默认门禁五步全过 exit 0。问题 1、3–8、13–16、19、20、22 尚未开始修复，上表结论不变。

> **F3「完成事件与写工具幂等」（问题 6、13）已完成（2026-11-07）**。问题 6：[runtime_models.py](../backend/app/modules/runtime_models.py) `run_events` 增可空 `dedup_key` 与唯一约束 `(task_id, event_type, dedup_key)`，[records.py](../backend/app/modules/runtime/records.py) `emit_event` 冲突时复用已提交同键事件而非换序号重插；八个 run_finished 产生点（含空闲对账）全部赋键，正常完成与对账共用 run_finished=status；迁移 `ad83c2cc837b` 对既有重复组仅最早一条补键、历史行保留原序号不删除——「先查后写 + 序号冲突重试」双写窗双条重复消除，唯一约束成为最终防线。问题 13：[tool_idempotency.py](../backend/app/modules/agent/tool_idempotency.py) 以（run_id, call_id）唯一记录写工具调用结果（参数存规范化哈希不存原文），业务副作用与记录同事务提交；同批 interrupt 重放按记录复用首次结果，参数不一致关闭式 `ToolCallConflict` + 审计事件，并发同调用由唯一约束兜底；manage_workflows / install_skill / upload_skill 三个执行器接入，只读工具不入记录，run_workflow 子运行沿用既有父子幂等键。后端 545 passed / 0 failed（534 基线 + 11 新增）；`scripts/ci.py` 默认门禁五步全过 exit 0。问题 1、3–5、7、8、14–16、19、20、22 尚未开始修复，上表结论不变。

> **F4「用户回答、动作确认与共享意图」（问题 1、19、22、R-01、R-02）已完成（2026-11-07）**。问题 1/22/R-01：问题结构三面同构——快照 `question_summary`、运行详情 `inspection._open_question`、SSE `user_question` 事件统一携带 kind/options（items 值·文案对，旧 choices 回退）/response_schema/action（`question_action_summary` 对 {name,params} 做 sha256）；答案接口接受受限 JSON 值（`JsonAnswerValue`），服务端按 `response_schema` 重校验，问题行持久化、恢复载荷与 `steps.<id>#` 引用保持原始类型。问题 19/R-02：确认问题绑定动作快照与内容指纹，「确认执行」「拒绝」不预选，拒绝/取消/重复提交/失效问题服务端裁决，历史确认问题缺快照只读禁执行；[repository_tools.py](../backend/app/modules/agent/repository_tools.py) `upload_skill` 移除模型可填 `confirm_share` 布尔授权，改为生成绑定完整共享快照的用户确认问题（[tools.py](../backend/app/modules/agent/tools.py) `await_question_answer`：问题行为唯一事实源、interrupt 仅作暂停信号，解决 resume 值按序错位），同意后实际执行再次校验身份/归属/内容哈希；拒绝返回真实「用户未共享」、零版本写入；确认同意恰一个待验证版本；「我的技能」共享表单页面直传即用户真实意图，与工具共用归属与扫描规则。升级中止：迁移 `f4c6e8a2b1d9` 取消无法排水（无开放问题且无待执行恢复任务）的 waiting_user 旧运行并标记 `upgrade_aborted`，补发 run_finished(cancelled)。前端：共享组件 [QuestionAnswerForm.vue](../apps/user-web/src/components/workspace/QuestionAnswerForm.vue) 覆盖 8 类控件，对话区与运行记录页两入口统一；浏览器实测全类型两入口闭环、双击不重复执行、刷新恢复、移动端布局（截图存 `.tmp/f4_screens/`）。后端 560 passed / 0 failed（545 基线 + 15 新增）；`scripts/ci.py` 默认门禁五步全过 exit 0。问题 3–5、7、8、14–16、20 尚未开始修复，上表结论不变。

> **F5「计费、工具契约与用户反馈」（问题 4、5、7、8、14、16）已完成（2026-11-07）**。问题 4：[usage_billing](../backend/app/modules/models/usage_billing/__init__.py) 矛盾判定扩展——总数小于任一已知分项（输入/输出/命中/未命中/推理），或输入缺失但 hit+miss 超过总数，即整条 `total_mismatch`，已知金额与最终金额都未知；仅缺字段无矛盾仍按已观测部分计价。问题 5：[call_log.py](../backend/app/modules/models/call_log.py) `summarize_amounts` 组内 known 仅累加观测行已知金额（真实观测零按 `is not None` 保留，整组无已知时为 None 不落零），final 仅全部完整时形成；[UsageView.vue](../apps/admin-web/src/views/UsageView.vue) 统一文案——「待确定（已观测可计部分：X）」/「待确定（暂无可计金额）」/真实零显示零。问题 7：[contracts.py](../backend/app/modules/skills/contracts.py) 查询输出契约 `total_available` 允许 `["integer", "null"]`，四种实际结果（空/未截断/截断计数成功/截断计数失败）序列化后全部通过正式输出 Schema。问题 8：`SkillFileRejected` 携带与 `ValidationIssue.as_dict` 同构的 issues，[errors.py](../backend/app/infrastructure/errors.py) 透传 `error.issues`，页面保存（[RightPanel.vue](../apps/user-web/src/components/workspace/RightPanel.vue) 渲染问题清单）与模型工具保存复用同一结构，既有 `app_error` 错误码与草稿不变语义保留；同一非法草稿三方等价、失败后草稿完整。问题 14：[skill_tools.py](../backend/app/modules/agent/skill_tools.py) `save_draft` 结果带 `skill_id`，skill_updated 成果事件随之携带同一技能标识（仅保存/连续创建到修订/刷新回灌三场景）。问题 16：[validation.py](../backend/app/modules/runtime/workflow_validation/validation.py) `additionalProperties: False` 诊断与声明 properties 求差集只列真正未声明字段，子 Schema 值失败归因子 Schema 不产生字段名单。后端 578 passed / 0 failed（560 基线 + 18 新增）；`scripts/ci.py` 默认门禁五步全过 exit 0；用量页种子实测五态文案（截图 `.tmp/f5_usage_page.png`）。矛盾推导仅覆盖两类可确定矛盾（其余形式未穷举，issues 机制保留扩展位）；门禁③页面保存失败的浏览器全链路以集成测试覆盖、F6 重验补齐。原 20 项复核清单与新增 21–28 全部完成修复，上表结论以基线 `648ff01` 为准不变。

> **F6「全链路重新验收与首版门禁」（2026-11-08）已完成——25+3 项逐项转为「修复且验收通过」**。修复事实由 F0–F5 各阶段记录承载（不改动上表与各问题描述本身）；本条记录 F6 在全新独立测试库（默认门禁 exit 0：迁移 ×2、578 passed / 0 skipped、前端 typecheck+build、快照一致）、既有数据副本（升级/回退/升级中止 19/19）、双进程六腿（15/15，`.tmp/f6_process_drill_report.json`）、真实模型显式任务（3 passed，`scripts/ci.py --real-model`）与产品真实端到端（9 腿 + L6b 补验，`.tmp/f6_real_e2e_report.json`）、真实浏览器（截图 `.tmp/f6b_*.png` + DOM 快照 `.tmp/f6b_*_snapshot.txt`）上对每项的再验证。逐项结论：
>
> | 编号 | 阶段 | F6 再验证证据 |
> | --- | --- | --- |
> | 1 动作确认 | F4 | 确认卡片「确认执行/拒绝」独立不预选，浏览器截图与运行详情同构；①全量 test_f4 回归 |
> | 2 链式提问停止 | F2 | 双进程腿 D 停止/回答竞态恰一胜出；①全量服务层回归 |
> | 3 模型价格快照（原已修） | P10-04 | ①全量含 pinned 持久化回归；真实模型 L3/L4 运行全程单修订 |
> | 4 矛盾 Token 金额 | F5 | 用量页实测矛盾口径「待确定（暂无可计金额）」；①全量 usage_billing 守卫 |
> | 5 未知费用显示 | F5 | 管理台用量页真实渲染「待确定（已观测可计部分：0.000224519）」与「待确定（暂无可计金额）」双口径（`f6b_admin_usage_snapshot.txt`） |
> | 6 完成事件重复 | F3 | 双进程对账补发 dedup_key 唯一（腿 E `dedup_key=succeeded`）；①全量 test_event_dedup |
> | 7 查询输出契约 | F5 | ①全量四形态契约校验；真实查询 L2 输出符合契约 |
> | 8 保存丢失校验原因 | F5 | 浏览器保存失败页「校验问题清单」卡片（`entry_missing@entry` 原因+修正提示，`f6b_save_issues.png`）——F5 门禁③补齐 |
> | 9 并发草稿丢失 | F2 | ①全量 interleave 屏障回归 |
> | 10 可选拒绝分支 | F2 | ①全量无分支编译运行回归 |
> | 11 问题标识漂移 | F2 | ①全量接管重放单标识回归；L4 多轮问题一一对应 |
> | 12 取消自锁 | F2 | ①全量取消 <15s 回归；腿 D 取消即时收敛 |
> | 13 写工具重放 | F3 | 跨 Worker 重放 `records=1 skill_updated=1`（腿 F）；①全量逐类幂等回归 |
> | 14 草稿事件缺 ID | F5 | L3 制作保存后成果卡定位正确技能（浏览器实测） |
> | 15 技能答案分流（原已修） | P03 | ①全量回归；L4 技能问答经答案端点恢复 |
> | 16 多余字段误报 | F5 | ①全量 validation 诊断回归 |
> | 17 测试全表清理 | F0 | ①独立测试库强制 + AST 守卫；578 项在 `skilltailor_test` 通过且 work1 快照一致 |
> | 18 JSON 凭据漏检 | F1 | 复扫预演演练库 2 版本 0 命中；①全量 screening 回归 |
> | 19 模型布尔冒充共享 | F4 | L5 页面上传 + 工具共享确认双通道；拒绝零版本、确认恰一 pending |
> | 20 窄屏裁切（原已修） | P10-06 | F6 浏览器 390/900 档位实测（`f6b_chat_390.png`/`f6b_chat_900.png`） |
> | 21 改权旧白名单 | F1 | 双进程腿 B：改权后旧范围即时失效（缓存键=用户+版本+范围） |
> | 22 结构化答案 | F4 | L4 selection 按内部值作答；①全量 8 类型 HTTP 全链路 |
> | 23 快速门禁漏判 | F0 | ②快速门禁断网 exit 0，收集清单显式排除库/网/凭据 |
> | 24 门禁误跑显式任务 | F0 | ②默认门禁合成凭据下不调度 real_model/online；`--real-model` 显式运行恰一次 3 passed |
> | 25 浏览器门禁假绿 | F0 | 结构化结果区分通过/跳过；缺环境 exit 2「未完成」 |
> | 26 待改密会话 | F1 | ①全量 must_reset 门禁矩阵 |
> | 27 停用在途执行段 | F1 | 双进程腿 B3：`actor_unavailable` 无新模型轮；①全量 identity_recheck |
> | 28 用户端 CSRF | F1 | ①全量八类写接口来源检查矩阵 |
> | R-01 确认动作快照展示 | F4 | 确认卡片显示动作名/参数摘要/内容指纹（浏览器实测） |
> | R-02 选项文案展示 | F4 | L4 问题卡显示文案提交内部值（`f6b_question_card.png`） |
> | R-03 无分支拒绝收敛 | F2 | ①全量拒绝→cancelled 回归 |
>
> 遗留偏差如实登记：真实模型测试文件在 F6 前从未实际执行过（缺凭据环境只产生 skip），F6 修正其断言至 `ModelCallResult.final.*` 实际契约后首跑 3 passed——原报告「引用自动化测试」类证据的失效范围由此完全收敛。A21 双域名与 A23 备份恢复仍归 P11。

## 复核修复批（2026-11-08，已完成，P10 恢复「通过（重新验收）」）

上一轮 F6 的“25+3 项修复且验收通过”保留为历史登记，不再作为当前结论。复核新增的缺陷按用户给定编号 1—11 跟踪，逐项失败回归、修复和真实验收记录见 `docs/review-remediation-checklist.md` 与后续施工日志。已重读当前源码确认：在途身份守卫只检查身份可解析、没有比较启动时授权版本；新共享确认与预检先于已提交调用结果查回；并发调用方在结果提交前猜测是否首次执行；旧 F4 迁移未排除等待子运行的正常父任务。故 F6/P10 当前为待重新验收，不解除 P11 阻塞。

> **结项更新（2026-11-08）**：编号 1—11 全部修复并经 R4 独立真实证据验收（逐项证据见 `docs/review-remediation-checklist.md`，P10 恢复「通过（重新验收）」、P11 阻塞解除）。**走查期新增缺陷 2 项（均先回归后修复、浏览器 E2E 复验）**：
>
> - **问题 29 首登待改密会话在用户端登录死路**：会话店 `login()` 登录成功后无条件调用 `/user/me`，而待改密会话该端点按契约 403（仅允许改密与退出），异常进入 catch 后永远到不了 `router.push('/change-password')`——管理员创建的首登用户在用户端登录静默失败（登录 Cookie 实际已下发）。修复：登录结果 `must_reset_password=true` 时以登录结果直接入会话，由路由守卫把后续导航引到改密页（13f6637）。回归 `session.test.ts` 两项。
> - **问题 30 等待回答期间对话页误报连接中断**：问题挂子运行时父运行事件流里没有 `user_question` 收线标记，api-client 的 `settled` 判定失效，服务端在 waiting_user 排空后的正常收线被当成网络断线——断线横幅长亮、EventSource 原生重连循环空转（轮询与作答均正常，功能无损、纯状态误报）。修复：`onDisconnect` 按快照状态分流——`active_run` 处于 `waiting_user` 时视为服务端收线（关闭循环重连、转等待轮询跟随），其余仍置断线提示（d6aaf2e）。回归 `chat.test.ts` 两项。

### 逐项跟踪

| 编号 | 当前状态 | 复核与验收要求 |
| --- | --- | --- |
| 1 在途旧客户范围 | 已修复（d8cd300/df445db，R4 竞态与真实栈走查复验） | 授权版本变化即关闭式终止；覆盖模型在途、工具间、恢复前与账号停用 |
| 2 父等待子运行迁移 | 已修复（d4a8c2f6e1b9/e6c9b3d7f2a4，门禁迁移两次+副本演练归 R4.6 体系） | 正常父子排水、级联中止、迁移重跑、旧部署补偿与副本演练 |
| 3 新共享上传重放 | 已修复（e0eb4d5，真实模型 S1–S3 腿复验） | 已提交结果优先返回，执行期身份/归属/哈希复查，覆盖崩溃接管 |
| 4 并发写调用副作用 | 已修复（e0eb4d5，集成幂等断言同步 04bc5ce） | 同一幂等结果传递首次/复用；业务写、成果、额度各一次；屏障事件序 |
| 5 刷新与快照竞态 | 已修复（5bcfa78，R4.5 浏览器刷新恢复实测） | 活动运行事件补水；旧请求不得覆盖新状态；浏览器成果卡回归 |
| 6 问题结构与旧恢复 | 已修复（7f24943） | 事件答案结构同构；不兼容快照不重试，父子一致升级中止 |
| 7 组合用量矛盾 | 已修复（bc923ca） | 确定矛盾使已知及最终金额均未知，真实零与混合汇总保持正确 |
| 8 前置保存问题结构 | 已修复（a7d5e64） | 非法 JSON 等前置失败与图校验同构，草稿不变，四入口等价 |
| 9 查询总数边界 | 已修复（99c499b） | 客户端明确可空数字；布尔、负数、异常计数未知；真实响应路径回归 |
| 10 运维与审计尾巴 | 已修复（76d63c5 及相邻提交） | 建库脚本、无凭据说明、安全工具结果摘要、运行页独立取消 |
| 11 验收证据缺口 | 已修复（3f5741c、04bc5ce 及 R4 全部证据） | 发布聚合门禁、双方向竞态独立报告、真实修订与模型共享断言、浏览器与在线实跑 |

24 个历史在线验证脚本尚无本轮改造证据，明确保留为尾巴，不纳入有效门禁。P11 部署不开始。

## 本轮验证及范围

| 检查 | 结果与范围 |
| --- | --- |
| 后端既有离线测试 | 7 个明确选取的模块，共 188 passed；包括 Agent 循环、连接协议、数据目录、模型入口、查询转换、计费内核和流程校验 |
| Python 定向核验 | 24 项断言成立，涉及实际函数、真实 LangGraph 内存 checkpoint、事务边界模型、HTTP 请求模型及真实 FastAPI 路由；包含已修项和缺陷复现 |
| 前端定向核验 | 3 组：实际 QuestionForm 编译并进行 Vue 服务端渲染、实际费用格式化函数、实际断点函数的七档输入 |
| 前端类型检查 | `npm run typecheck`，4 个 workspace 通过 |
| 前端构建 | `npm run build`，user-web 和 admin-web 通过 |
| 业务代码变更 | 无；仅新增或更新文档与审查证据文件 |

复现进程拦截真实配置加载、环境凭据文件读取和业务网络连接，并替换数据库会话边界；最终记录的被拦截外部访问尝试为零。Windows asyncio 自身唤醒所需的标准库 socketpair 不属于业务网络访问。

本轮未运行现有 MySQL 集成套件、真实模型或 DB2Rest 请求、真实浏览器交互及部署验收。第 17 项全表清理机制仍在，因此未连接现有开发库运行全量 pytest。涉及并发锁和权限数据库的定向复现，其结论限于实际函数配合模拟事务边界，不冒充真实 MySQL 并发或实际越权数据读取。

## 历史 20 项复核结论

表内代码链接指向本轮基线附近位置，证据键对应 [Python 核验结果](review-evidence/2026-11-06/probe-results.json) 或 [前端核验结果](review-evidence/2026-11-06/ui-probe-results.json)。

| 编号 | 当前结论 | 级别 | 当前代码及验证依据 |
| --- | --- | --- | --- |
| 1 动作确认缺操作 | 仍存在 | P2 | [QuestionForm.vue](../apps/user-web/src/components/workspace/QuestionForm.vue#L31) 仅识别 choice/selection。实际编译渲染 confirmation 得到 textarea，没有确认或拒绝按钮。证据 `01_confirmation_render` |
| 2 链式提问无法停止 | 仍存在 | P1 | [service.py](../backend/app/modules/conversations/service.py#L387) 仍以任意历史 answered 问题阻止 waiting_user 取消。实际函数复现 `[open] → cancelled`，`[answered, open] → StopRejected`。证据 `02_chain_stop` |
| 3 模型和价格快照漂移 | 已修复 | — | [agent_runner.py](../backend/app/modules/conversations/agent_runner.py#L140) 持久保存 model_pinned，默认工厂从快照重建；JSON 往返后旧运行仍 A/price-A，新运行 B。证据 `03_model_pinned_fixed` |
| 4 矛盾 Token 仍生成金额 | 仍存在 | P2 | [usage_billing](../backend/app/modules/models/usage_billing/__init__.py#L92) 只在输入和输出都存在时校验总和。总数 50、单项 200、另一项缺失时，仍得到 known 0.2，而非整条金额无效。final 仍为空，不能描述成已生成最终账单。证据 `04_token_contradiction` |
| 5 未知费用显示下界或零 | 仍存在 | P2 | [UsageView.vue](../apps/admin-web/src/views/UsageView.vue#L55) 实际格式化输出“待确定（已知 ≥ 0.2）”；汇总 known=null 输出“待确定（已知 ≥ 0）”。证据 `05_unknown_cost_display` |
| 6 完成事件并发补写重复 | 仍存在 | P2 | [worker.py](../backend/app/modules/worker.py#L100) 查询缺失后释放会话，再发事件；[records.py](../backend/app/modules/runtime/records.py#L25) 仅保障序号。实际两 Worker 函数在内存事务边界下产生同运行 sequence 1、2 两条 run_finished。证据 `06_concurrent_terminal_reconcile` |
| 7 查询输出契约不一致 | 仍存在 | P2 | [contracts.py](../backend/app/modules/skills/contracts.py#L71) 仅接受整数，实际 `_build_result` 输出 total_available=null，对正式输出 Schema 校验失败。执行器当前未统一执行输出 Schema 校验，不能把此项扩称所有普通查询立即失败。证据 `07_output_contract` |
| 8 保存丢失校验原因和提示 | 仍存在 | P2 | [storage.py](../backend/app/modules/skills/storage.py#L173) 只拼接 code/path/node，异常 detail 为空。实际缺失边目标的原因和 fix_hint 未传给保存调用方。证据 `08_save_validation_detail` |
| 9 发布草稿清掉并发新草稿 | 仍存在 | P1 | [crud.py](../backend/app/modules/skills/crud.py#L86) 无锁读 A 后才获取写锁，并无条件清空草稿；实际 CRUD 函数和存储函数的确定性交错得到“B 已保存、发布 A、最终草稿为空”。证据 `09_concurrent_draft` |
| 10 可选拒绝分支导致编译失败 | 仍存在 | P1 | [runner.py](../backend/app/modules/skills/runner.py#L714) 无条件索引 on_reject；实际合法省略分支配置校验 issues=0，`build_app` 抛 KeyError。证据 `10_optional_reject_compile` |
| 11 问答恢复重复创建问题 | 仍存在 | P1 | [runner.py](../backend/app/modules/skills/runner.py#L630) 重放先计算 max+1；真实内存图暂停和恢复后问题数为 2，question(Q1)、question(Q2)、resolved(Q2)，Q1 无对应解决事件。证据 `11_ask_replay` |
| 12 取消路径跨事务自等待 | 仍存在 | P1 | [runner.py](../backend/app/modules/skills/runner.py#L785) 外层锁 Run 后，调用另建会话更新同一 Run 的 `_persist_path`。实际 SQL 语句和锁边界模型检测到外层未提交时内层写同一行；不是本轮真实 MySQL 超时实测。证据 `12_cancel_self_lock` |
| 13 写工具重放缺幂等保护 | 仍存在 | P1 | [skill_tools.py](../backend/app/modules/agent/skill_tools.py#L433) 忽略 call_id，[loop.py](../backend/app/modules/agent/loop.py#L169) 重放整批工具。真实内存图 delete→ask→resume 后把原成功删除报成 not_found。新增 `_with_tool_events` 只对事件查重，不复用原业务结果。证据 `13_tool_replay` |
| 14 草稿事件缺技能 ID | 仍存在 | P2 | [skill_tools.py](../backend/app/modules/agent/skill_tools.py#L390) 的 save_draft 结果仍缺 skill_id，事件生成过滤空值；[chat.ts](../apps/user-web/src/stores/chat.ts#L132) 跳过无 ID 事件。实际执行器保存提交一次，事件仍只有 action/name。证据 `14_draft_event_id` |
| 15 技能答案进入错误执行器 | 已修复 | — | [service.py](../backend/app/modules/conversations/service.py#L214) 按 kind 分流到技能入口；本轮执行真实分流和 accept_skill_answer，确认 true 文本转布尔，accepted、skill_resume、一次提交。证据 `15_skill_answer_dispatch_fixed` |
| 16 多余字段提示误报合法字段 | 仍存在 | P2 | [validation.py](../backend/app/modules/runtime/workflow_validation/validation.py#L260) 仍错误使用 validator_value=False 计算字段差集；实际 reason 为“不允许的字段：name, typo”。证据 `16_extra_fields` |
| 17 测试全表清理 | 仍存在 | P1 | [test_repository_storage.py](../backend/tests/test_repository_storage.py#L82) 和 [test_skills_storage.py](../backend/tests/test_skills_storage.py#L79) 实际夹具在内存 Session 下生成无 WHERE UPDATE/DELETE；数据库入口仍是应用 get_session_factory，没有独立测试库强校验。本轮未执行真实删除。证据 `17_unscoped_fixture_cleanup` |
| 18 JSON 凭据筛查漏检 | 仍存在 | P1 | [screening.py](../backend/app/modules/repository/screening.py#L36) 正则仍漏带引号键名。合成 password/api_key/aws_secret_access_key JSON 均被接受，无引号赋值对照均命中。未使用真实密钥或上传。证据 `18_json_credentials` |
| 19 模型布尔冒充共享确认 | 仍存在 | P1 | [repository_tools.py](../backend/app/modules/agent/repository_tools.py#L305) 和 [repository/service.py](../backend/app/modules/repository/service.py#L70) 只校验布尔，没有绑定运行及修订的用户确认凭据。实际执行器和服务在无用户确认记录输入下创建 pending 版本，一次提交。证据 `19_share_confirmation` |
| 20 窄屏裁切和溢出 | 已修复原实现缺口 | — | [viewport.ts](../packages/ui/src/viewport.ts#L39)、[ChatView.vue](../apps/user-web/src/views/ChatView.vue#L159) 和 [AdminShell.vue](../apps/admin-web/src/components/AdminShell.vue#L214) 已落地断点、抽屉、覆盖视图及表格局部滚动。本轮七档断点函数与双应用构建通过；真实页面尺寸和交互沿用 P10-06 开发验收记录，未本轮独立复跑。证据 `20_breakpoint_function` |

## 本轮新增问题

### 问题 21 改权后独立进程仍使用旧订单白名单

**P1，仍存在。** [authorization.py](../backend/app/modules/tools/authorization.py#L145) 按用户 ID 从进程内 `_ORDER_IDS_CACHE` 读取订单集合，不包含当前客户范围或授权版本。[identity/service.py](../backend/app/modules/identity/service.py#L140) 改权时只清当前 API 进程的字典；独立 Worker 或其他 API 进程没有失效通知，也没有 TTL。

触发场景：Worker 已为用户缓存旧客户的订单；管理员在 API 进程修改客户范围；Worker 恢复运行拿到新 ActorScope，但查询 order_details 时仍使用旧订单集合。新范围非空即可，不需要继续持有旧登录令牌。

定向复现向缓存写入旧订单 30，再传客户范围为 999 的新 ActorScope，实际 `actor_conditions` 仍返回 `order_id IN (30)`，且不重新推导白名单。`run_query_database` 会把这个结果当成强制授权条件。该机制可使撤销旧客户权限后仍查询其明细，也可能让新增权限迟迟不生效；本轮没有读取真实越权数据。

后续修复验收应覆盖 API 改权与独立 Worker 查询的跨进程场景，并保证缓存按当前范围或持久授权版本隔离，或在执行时重新推导。

证据：`NEW_stale_authorization_cache`。

### 问题 22 合法数值和对象答案无法经过 HTTP 提交

**P1，仍存在。** [SubmitAnswerBody](../backend/app/api/user/conversations.py#L38) 把 answer 限定为字符串，前端 [QuestionForm.vue](../apps/user-web/src/components/workspace/QuestionForm.vue#L45) 也只发送字符串。服务对 confirmation 特判 true/false，但 information 的 response_schema 可以是数值、对象或数组，未做对应解析。

定向复现：`_check_answer_value` 对 integer 问题接受数值 42；HTTP 请求模型拒绝 `answer=42`；改传字符串“42”时，技能答案校验又拒绝。用户无法通过公开答案通道完成这类合法流程。

后续修复验收应覆盖 integer、boolean information、object、array，以及 choice/confirmation 的端到端答案类型。仅修改输入框提示不能解决请求和服务类型不一致。

证据：`NEW_answer_json_boundary`。

### 问题 23 快速门禁漏判真实 MySQL 测试

**P2，仍存在。** [conftest.py](../backend/tests/conftest.py#L15) 只靠三个源码子串识别集成测试。[test_checkpointer_roundtrip.py](../backend/tests/test_checkpointer_roundtrip.py#L31) 不含这些子串，却直接读取项目 .env 并在第 47 行调用 `pymysql.connect`，之后写 checkpoint。

[Ci.ps1](../scripts/Ci.ps1#L79) 的 `-Quick` 仅使用 `not integration`，因此这个测试仍会被选中。“189 项不连库单元测试”的记录包含这一个真实 MySQL 用例。无库环境可能失败；有配置的环境可能连接并写现有应用库，违反快速模式边界。

本轮只确认选择逻辑，没有读取该测试的真实 .env 或执行其数据库路径。后续验收应证明 Quick 收集列表排除所有真实数据库连接入口，不能只依赖几个函数名子串。

证据：`NEW_ci_quick_classification`。

### 问题 24 默认及快速门禁会运行显式网络任务

**P1，仍存在。** [Ci.ps1](../scripts/Ci.ps1#L85) 默认使用无 marker 排除的 `pytest -q`，Quick 只排除 integration。`browser` 和 `real_model` marker 本身不阻止默认执行，也没有收集钩子按显式开关排除。

[真实模型测试](../backend/tests/test_real_model_task.py#L19) 只根据凭据是否存在决定 skip；`REAL_MODEL_ENABLED` 仅被最后一条断言读取，不是执行开关。因此，只要环境已有 REAL_MODEL_BASE_URL 和 REAL_MODEL_API_KEY，未传 `-RealModel` 也会发真实模型请求。`-RealModel` 路径又会额外跑一次该组。浏览器 HTTP 探测也会进入默认和快速执行。

后续验收应在配置合成凭据和 MockTransport 的条件下，证明默认及 Quick 不调度显式任务，带开关时各调度一次。本轮未读取实际模型凭据、未发真实请求。

证据：`NEW_ci_quick_classification` 对门禁选择器的检查，加 test_real_model_task.py 的 skipif 与 marker 源码。

### 问题 25 浏览器门禁把服务故障或跳过记为通过

**P2，仍存在。** [test_browser_gate.py](../backend/tests/test_browser_gate.py#L26) 在服务返回 500 时调用 pytest.skip，而 [Ci.ps1](../scripts/Ci.ps1#L111) 仅按退出码零把整组记为 PASS。全部测试被跳过时 pytest 仍返回零；浏览器分支没有像真实模型分支一样解析 skipped。

实际 `_require` 接收合成 HTTP 500 后产生 skip。服务未运行或返回故障时，`-WithBrowser` 可显示“browser gate (explicit)”通过，从而掩盖未执行与服务错误。

后续验收应区分可选环境缺失、已启动服务 5xx 和实际执行通过；整组跳过不得显示为成功验收。

证据：`NEW_browser_false_green`。现有 browser 任务本身是 HTTP 烟测，不能据名称当作真实浏览器点击测试。

### 问题 26 首登改密约束仅在前端执行

**P2，仍存在。** [identity/service.py](../backend/app/modules/identity/service.py#L89) 为新用户设置 must_reset_password，前端路由会跳改密页，但 [sessions.authenticate](../backend/app/modules/identity/sessions.py#L91) 和 [require_user_session](../backend/app/infrastructure/security.py#L140) 不限制未改密会话访问业务端点；管理台守卫同样只额外检查角色。

定向复现使用合成有效会话和 `must_reset_password=True` 用户执行真实 authenticate 与用户守卫，仍获接受。绕过前端直接调用 API 即可跳过首登改密约束。

后续验收应让待改密会话只能访问改密、退出和必要身份信息接口，改密后再放行业务访问，并覆盖管理员和普通用户。

证据：`NEW_password_reset_not_enforced`。

### 问题 27 停用账号后当前执行段仍可写技能和发下一轮模型请求

**P1，仍存在。** [agent_runner._build_app](../backend/app/modules/conversations/agent_runner.py#L309) 把开始时的 ActorScope 绑定到整个图；节点守卫只查询取消请求，没有复查账号状态。[make_query_executor](../backend/app/modules/agent/tools.py#L245) 和技能写工具沿用这个上下文。账号停用仅改用户状态、撤会话并清本进程缓存，不给在途 Run 写取消标记。

触发场景：用户已进入一个多轮 Agent 执行段，管理员在某轮模型请求期间停用该账号。模型返回后仍进入工具节点，技能 CRUD 只校验对象归属；下一次 Agent 节点仍可调用模型。该行为违反 [PRD](PRD.md#L509) 中停用后不得继续发起新模型请求、修改技能或上传共享包的要求。

本轮实际图加合成数据库边界复现：停用后的身份读取边界返回不可用，但执行段没有调用它，仍完成一次真实 CRUD 删除逻辑和一轮新的模型调用边界，最终 completed。这里的模型调用和删除落库均为模拟边界；未请求真实模型或删除业务技能。

后续验收应分别验证在模型返回前后、工具间及下一轮模型前的停用和改权，以执行时当前授权裁决，而不只覆盖等待后恢复。

证据：`NEW_disabled_account_continues_segment`。

### 问题 28 用户端写接口未接入 Cookie 来源校验

**P1，仍存在。** [security.enforce_mutation_origin](../backend/app/infrastructure/security.py#L93) 实现了 Cookie 写请求 Origin 白名单，但 [require_user_session](../backend/app/infrastructure/security.py#L140) 不调用它，用户端路由也未统一挂载该检查。管理台和认证变更接口有调用，用户业务写接口缺失。

本轮把真实 conversations 路由挂到隔离 FastAPI 应用，执行真实会话认证，使用合成有效用户 Cookie 和不在白名单内的 `https://untrusted.example.test` Origin；POST 新建会话返回 200，并进入业务处理边界。未连接实际应用服务或数据库。

这是用户端 Cookie 写请求的 CSRF 防护缺口；SameSite=Lax 不能替代同一站点不同来源之间的 Origin 检查。该复现不是无凭据绕过，成立前提是请求携带有效用户 Cookie。

后续验收应证明用户端所有 Cookie 写请求拒绝不可信或缺失来源，同时按既定契约保留不携 Cookie 的 Bearer API 兼容路径。

证据：`NEW_user_mutation_origin_guard`。

## 后续处理顺序

当前只记录，未启动修复。若后续安排处理，建议按影响分组：

1. 权限与数据保护：21、27、28、17、18、19；其中 17 在运行任何现有数据库测试前必须先解决环境隔离。
2. 运行与数据一致性：9、10、11、12、13、2、22。
3. 认证约束与 CI 可信度：26、23、24、25。
4. 计费表达、契约及界面反馈：1、4、5、6、7、8、14、16。

第 3、15 项保留已修结论；第 20 项保留原实现缺口已修结论，发布前仍可补一次当前环境浏览器尺寸及交互验收。

## 可复现材料

- [后端安全离线测试入口](review-evidence/2026-11-06/safe_unit_run.py)：明确选择七组测试，不调用项目全量 CI。
- [Python 定向核验脚本](review-evidence/2026-11-06/probes.py) 及 [结果](review-evidence/2026-11-06/probe-results.json)。
- [前端定向核验脚本](review-evidence/2026-11-06/ui_probes.cjs) 及 [结果](review-evidence/2026-11-06/ui-probe-results.json)。
- [验证摘要](review-evidence/2026-11-06/validation-summary.json)：基线、计数及未执行范围。

在项目根目录可使用以下命令重现离线检查：

```powershell
backend\.venv\Scripts\python.exe -X utf8 docs\review-evidence\2026-11-06\safe_unit_run.py
backend\.venv\Scripts\python.exe -X utf8 docs\review-evidence\2026-11-06\probes.py
.tools\nodejs\node.exe docs\review-evidence\2026-11-06\ui_probes.cjs
```

定向脚本是本轮审查证据：对已存在缺陷，它断言的是“缺陷行为能够复现”，因此脚本通过不表示代码无缺陷。修复后应把对应断言转换为预期正确行为的回归检查，不能将这些缺陷断言直接当作产品门禁。

此前发现背景和事故范围保留在 [开发监看历史记录](automation-review-history.md)。本报告为当前基线的最新复核结论，后续代码变化需按新提交更新。
