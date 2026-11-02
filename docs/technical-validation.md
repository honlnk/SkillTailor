# 技术验证实测记录

> 按阶段记录关键技术验证的实测环境、命令与结果。只收录真实执行通过的结论；失败项写明具体错误与修复入口。
> 本文件不含任何密钥、真实凭据或用户业务查询内容。

## P02 Worker 与中断恢复技术验证（2026-11-01）

环境：MySQL 8.4（docker `work1-mysql-1`，应用库 work1）；DB2Rest v1.6.8（127.0.0.1:8080）；后端 venv Python 3.11.9；langgraph 1.2.19 / langgraph-checkpoint 4.3.1 / langgraph-checkpoint-mysql 3.0.0 / pymysql 1.1.2（requirements.txt 钉死）。最小流程 minimal-order-flow/v1 不含模型调用，工具查询经 P01-04 唯一入口走真实 DB2Rest → MySQL。

### 1. checkpoint 适配器与重启恢复（P02-01）

- 命令：`backend\.venv\Scripts\python.exe backend\tests\p02_01_verify_checkpointer.py`
- 结果：RESULT: PASS（8/8）。
- 要点：安装版本与钉死版本逐一一致，pip check 无冲突；`setup()` 连调两次幂等；真实图运行至 interrupt 落 3 行 checkpoint；**独立子进程**（新解释器、新连接、重新编译图）读回暂停点并 `Command(resume="summary")` 继续到完成；`delete_thread` 后 checkpoint 归零。
- 结论：MySQL checkpoint 满足要求，无需替代方案。

### 2. 任务领取、租约与所有权（P02-02）

- 命令：`backend\.venv\Scripts\python.exe backend\tests\p02_02_verify_scheduler.py`；`pytest backend\tests\test_scheduler.py`
- 结果：PASS（13/13）+ 4 passed（真实 MySQL）。
- 要点：`FOR UPDATE SKIP LOCKED` 原子领取，FIFO；新鲜租约内第二 Worker 领不到；租约过期接管 ownership/attempt 各 +1；接管后旧 Worker 的 complete/renew/fail 全部 rowcount=0（不能覆盖新 Worker 状态）；双线程并发领取 4 任务恰一次；attempt 1/2/3 → requeued/requeued/failed。时间基准一律 MySQL `NOW()`。

### 3. 最小流程与稳定 question_id（P02-03 / P02-04）

- 命令：`backend\tests\p02_03_verify_flow.py`、`backend\tests\p02_04_verify_questions.py`
- 结果：PASS（13/13）、PASS（5/5）。
- 要点：A 查订单 30 → waiting_user（interrupt 载荷与问题行 question_id 对账一致）；回答 details → succeeded（Company AA + Beer×100/Plums×30），步骤恰 4 行、事件恰 4 条；summary 不执行 load-details；B 查 30 → 不提问直接 not_found；无效回答被拒且保持 waiting_user 可重答。问题幂等键 `run_id:node_id:sequence_no`；模拟 checkpoint 在 interrupt 提交前丢失（delete_thread 后重跑 start_run）→ 问题行仍恰一条、同 id、user_question 事件不重复、可正常作答。

### 4. 答案接受、恢复执行与 fail-closed（P02-05）

- 命令：`backend\tests\p02_05_verify_answers.py`
- 结果：PASS（11/11）。
- 要点：接受答案 = 问题置 answered + resume_run 任务（幂等键 `resume:{question_id}`）**同一事务一次提交**；同答案重复提交幂等（任务恰一个）；不同答案 AnswerConflict；执行成功后任务重排队再领 → already_done 不重复推进（1 个 run_finished）；accept 后 delete_thread 再执行 → fail-closed：Run failed + `error.invalid_interrupt` + error 事件，任务终态失败，不伪造成功。

### 5. 取消与回答竞态（P02-06）

- 命令：`backend\tests\p02_06_verify_cancel_race.py`
- 结果：PASS（10/10）。
- 要点：取消 → 运行/问题齐 cancelled、queued 恢复任务作废、run_finished{cancelled} 一次；重复取消幂等（duplicate）；取消后旧问题作答被拒；终态不可 resume/不可取消；已回答问题阻断取消（答案已形成有效结果）；双线程 barrier 同时 accept 与 cancel（真实行锁、同序加锁）→ 恰一个有效结果，任一方向全链路成立（回答获胜则恢复任务执行至 succeeded；取消获胜则运行 cancelled）；已取消运行上的已领取恢复任务 → execute 返回 cancelled 无事可做。
- 首跑失败与修复：取消后问题的状态是 cancelled 而非 answered，重复取消被误判"问题已回答"——改为仅 answered 状态拒绝、cancelled+运行 cancelled 幂等返回 duplicate；同时修复脚本在预期异常后未回滚会话导致 FOR UPDATE 锁泄漏（表现为清理 DELETE 1205 锁等待超时）。

### 6. 执行槽释放与异常退出重领（P02-07）

- 命令：`backend\tests\p02_07_verify_worker_slot.py`
- 结果：PASS（7/7）。
- 要点：run_workflow 执行到 waiting_user 任务即完成（job succeeded、租约 NULL）——等待完全持久化在问题行 + checkpoint，Worker 不持槽轮询；等待窗口 5 次空转轮询期间工具查询计数 0（最小流程无模型调用，等待期间图不执行任何节点）；持有人消失（领取后不完成）→ 租约失效后新 Worker 接管（attempt 2）幂等重放（问题恰 1 行、user_question 恰 1 条）→ 回答 → 恢复 → succeeded 全链路；确定性构造两个崩溃窗口对账：running+interrupt 未消费 → 幂等重放 resume；running+图已完成未落库 → 收敛 succeeded。
- 附带加固：start_run/resume_run/execute_resume_job 全面对账化——终态回放、interrupt 已挂起则收敛 waiting、final 已存在则收敛 succeeded、问题已回答则本任务不介入图执行。

### 7. 强制终止与重启窗口扫描（P02-08）

- 命令：`backend\.venv\Scripts\python.exe backend\tests\p02_08_verify_kill_windows.py`（子进程执行器 `backend\tests\p02_08_worker_proc.py`）
- 结果：RESULT: PASS（17/17）。
- 方法：真实子进程执行 Worker/答案接受，父进程按 MARK 同步后在指定偏移 TerminateProcess 强杀，新进程接管；每窗口后断言最终一致。
- 窗口一 start 执行中强杀（偏移 0.2/0.5/0.8/1.1/1.5/1.9/2.4s，覆盖查询完成前后、问题创建前后、checkpoint 提交前后、waiting 落库前后）：接管后一律 waiting_user、问题恰 1 行 open、user_question 恰 1 条、无未终态任务；随后回答 → 恢复 → succeeded 且 run_finished 恰一次。0.2–1.5s 由接管进程重放完成；1.9s 起原进程在杀死前已完成（接管空转）。
- 窗口二 答案接受事务中强杀（20/50/80/150/250ms）：原子性成立——要么问题 open 且零恢复任务（父进程重新接受成功），要么问题 answered 且恰 1 个恢复任务，无半提交；两种状态均收敛到 succeeded。
- 窗口三 resume 执行中强杀（100/300/500/700/900ms，覆盖 interrupt 消费前后、load-details 中途、final 落库前后）：接管对账后一律 succeeded、输出正确（Company AA + Beer×100/Plums×30）、run_finished 恰一次、user_question_resolved 恰一次。

### 8. 阶段验收汇总（P02 验收条款）

- 命令：`backend\.venv\Scripts\python.exe backend\tests\p02_acceptance.py`
- 结果：RESULT: PASS（4/4）。
- 条款对应：
  - 同一运行重启后由原用户回答并继续，重复答案只接受一次 —— 执行 Worker（子进程 A）→ 原用户回答 → 恢复 Worker（子进程 B）→ succeeded；同答案重复 → duplicate（恢复任务仍恰 1 个）；不同答案 → AnswerConflict。
  - 等待期间无模型请求 —— waiting 窗口 5 次空转轮询零工具查询、无持有任务；最小流程本身零模型调用。
  - 取消和回答竞态只形成一个有效结果 —— 双线程真实行锁竞态，恰一个有效结果。
  - 租约失效后恢复 —— 持有人消失 → 租约到期接管（attempt 2）→ 回答 → 恢复 → succeeded。

### 遗留说明

- 阶段内不涉及模型调用（P02 设计即固定流程 + 测试身份）；"等待期间无模型请求"以零工具查询 + 图不执行节点 + 无任务持有实证，模型侧请求留待 P04/P05 接入后以同一口径复测。
- resume 执行中"图停在中途"的窗口由 continue_run（`invoke(None)` 从 checkpoint 续跑）覆盖，已在窗口三 kill 扫描中通过最终一致性验证；确定性单点构造需在图内加暂停点，留待 P06 流程协议的故障用例。
