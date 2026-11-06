# 运行时契约（首版 v1.0）

> 状态：P00 固定草案。统一描述任务、运行、状态机、事件、问题响应与幂等键。
> TypeScript 侧对应 `packages/api-client/src/contracts.ts`。

## 1. 概念层级

- **Conversation（会话）**：用户与对话 Agent 的消息载体，含标题与待答标记。
- **Agent Task（对话任务）**：一轮用户消息触发的顶层执行单位，拥有事件流。
- **Run（运行）**：流程技能的一次执行（正式或试运行），由对话任务通过 `run_workflow` 发起并等待收尾。
- **Run Step（步骤）**：运行内节点的一次执行记录，按 `run_id + node_id + order_index` 唯一。
- **User Question（问题）**：`ask_user` 的产物，独立编址，前端凭 question_id 操作。

## 2. 运行状态机

六种状态，终态不可恢复：

```
queued → running → waiting_user → running → succeeded
                      ↘ cancelled              ↘ failed
```

| 状态 | 含义 | 允许的迁移 |
| --- | --- | --- |
| `queued` | 已入队未执行 | running, cancelled |
| `running` | 执行中（含恢复后继续） | waiting_user, succeeded, failed, cancelled |
| `waiting_user` | 等待用户回答，执行槽已释放 | running（恢复）, cancelled |
| `succeeded` | 终态：成功 | 无 |
| `failed` | 终态：失败（含超时、依赖不可用） | 无 |
| `cancelled` | 终态：用户或系统取消 | 无 |

- 试运行与正式运行共用同一状态机与执行逻辑，仅记录用途和计费口径不同。
- 取消传播：停止对话任务时其未终态子运行一并置为 cancelled。
- 失败必须携带错误信封；不允许以成功状态携带空结果来表示失败。

## 3. 事件信封（SSE）

所有事件使用统一信封，任务内 `sequence` 单调递增：

```json
{
  "event_id": "evt-...",
  "sequence": 12,
  "task_id": "task-...",
  "run_id": "run-...",
  "type": "tool_started",
  "occurred_at": "2026-11-01T12:00:00Z",
  "payload": { }
}
```

事件类型：`message_delta`、`message_completed`、`tool_started`、`tool_completed`、`run_started`、`run_step_updated`、`user_question`、`user_question_resolved`、`run_finished`、`task_finished`、`error`。

- 重连以 `Last-Event-ID`（即 sequence）为游标，服务端补发缺失事件，不重复。
- 重要状态先持久化再发事件；事件是持久化事实的通知，不是事实本身。

## 4. 问题与回答

```json
{
  "question_id": "q-...",
  "task_id": "task-...",
  "run_id": "run-...",
  "node_id": "ask-detail",
  "kind": "selection",
  "question": "需要订单明细还是摘要？",
  "options": [ { "value": "detail", "label": "明细" } ],
  "response_schema": { "type": "string", "enum": ["detail", "summary"] },
  "action": null,
  "status": "open"
}
```

- 问题状态：`open → answered | cancelled | invalidated`；answered 后同一 question_id 的重复提交返回幂等成功，不产生第二个效果。
- 问题幂等三元组：`run_id + node_id + sequence_no` 唯一；checkpoint 重放同一节点时查回已建问题。
- 取消与回答并发竞争时，只有一方生效；先提交者获胜，后到者得到明确拒绝原因。
- 回答接受与恢复任务在同一应用事务内写入；checkpoint 与应用状态分别提交的窗口必须有重试与对账。

## 5. 幂等键

| 键 | 生成方 | 唯一范围 | 作用 |
| --- | --- | --- | --- |
| `X-Idempotency-Key`（请求） | 客户端 | 路由 + 键 | 重复请求只处理一次 |
| `tool_call_key`（父任务+tool_call_id） | 服务端 | 全局 | 工具调用一次有效，run_workflow 查回同一运行 |
| `question_idempotent`（run+node+seq） | 服务端 | 全局 | 重放不生成重复问题 |
| `task_notification`（run+parent+outcome） | 服务端 | 全局 | 子运行收尾只通知父任务一次 |

## 6. 错误信封

```json
{
  "error": {
    "code": "resource_not_found",
    "message": "订单不存在",
    "detail": "order_id=31",
    "request_id": "req-..."
  }
}
```

- 所有非 2xx 响应使用同一结构；前端不解析第二种错误格式。
- 错误码首版集合：`validation_failed`、`unauthorized`、`permission_denied`、`resource_not_found`、`conflict`、`rate_limited`、`dependency_unavailable`、`timeout`、`internal_error`。
- 空结果（`status=empty`）不是错误；越权、超时、依赖不可用必须用对应错误码区分。

## 7. 认证与上下文

- 用户端与管理台会话分离（不同 Cookie 用途标记）；普通用户请求管理接口一律 403。
- 工具执行携带当前用户上下文：资源授权范围、问题归属、技能归属均按 user_id 校验。
- 终态检查在节点边界执行：取消、账号停用在恢复点重新校验。

## 8. 运行上限与保留（P10-08）

上限集中声明在 `backend/app/infrastructure/limits.py`，执行侧一律读同一来源；
`GET /api/limits` 返回实际生效值与来源（`default` / `env` / `default(invalid)`），
避免"配置存在但无人读取"。覆盖用同名环境变量，非法值回退默认并在来源上标出。

| 类别 | 键 | 默认 | 单位 | 说明 |
| --- | --- | --- | --- | --- |
| 包大小 | `package.max_total_bytes` | 2097152 | 字节 | 全包总字节（UTF-8） |
| 包大小 | `package.max_total_files` | 11 | 个 | 3 个固定文件 + references |
| 包大小 | `package.max_reference_files` | 8 | 个 | `references/` 文件数 |
| 包大小 | `package.workflow_json_max_bytes` | 1048576 | 字节 | 与校验器 `MAX_BYTES` 一致 |
| 包大小 | `package.skill_md_max_bytes` | 65536 | 字节 | SKILL.md 单文件 |
| 包大小 | `package.examples_json_max_bytes` / `package.reference_max_bytes` | 262144 | 字节 | 单文件 |
| 查询量 | `query.max_limit` | 200 | 行 | 与资源目录取更严者（`QUERY_MAX_LIMIT`） |
| 查询量 | `query.max_offset` / `query.default_limit` | 10000 / 20 | 行 | 偏移上限与缺省行数 |
| 超时 | `query.timeout_seconds` | 10 | 秒 | 与资源预算、适配层上限取更小值（`QUERY_TIMEOUT_SECONDS`） |
| 超时 | `query.request_timeout_cap_ms` | 8000 | 毫秒 | 单次网关请求硬上限 |
| 模型轮次 | `agent.max_model_rounds` | 8 | 轮 | 单次运行（`AGENT_MAX_MODEL_ROUNDS`） |
| 工具次数 | `agent.max_tool_calls` | 16 | 次 | 单次运行（`AGENT_MAX_TOOL_CALLS`） |
| 工具次数 | `agent.max_validations_per_run` / `agent.max_submissions_per_run` | 5 / 5 | 次 | 制作循环配额（每执行段重置） |
| 超时 | `agent.total_budget_seconds` | 300 | 秒 | 单次运行总预算，用户等待不计（`AGENT_TOTAL_BUDGET_SECONDS`） |
| 超时 | `timeout.model_request_default_ms` / `_min_ms` / `_max_ms` | 120000 / 1000 / 600000 | 毫秒 | Provider 超时缺省与允许区间 |
| 超时 | `timeout.worker_lease_seconds` | 60 | 秒 | 租约，实际取 `max(值, 预算+60)` |
| 事件窗口 | `event.batch_limit` | 200 | 条 | 单次读取/SSE 补发批量（`EVENT_BATCH_LIMIT`） |
| 事件窗口 | `event.retention_days` | 30 | 天 | 终态运行的事件保留天数（`EVENT_RETENTION_DAYS`） |
| 事件窗口 | `event.heartbeat_seconds` / `event.poll_interval_seconds` | 15 / 0.5 | 秒 | 心跳与轮询 |
| 保留 | `retention.keep_revisions` | 20 | 个 | 每技能保留的最近修订数（`RETENTION_KEEP_REVISIONS`） |

**清理策略**（`backend/app/modules/retention.py`，命令 `python -m app.retention_entry`，默认干跑、`--apply` 才删除）：

- 事件：只删**终态**（succeeded/failed/cancelled）且已结束超过窗口的运行所产生的事件；进行中、等待中的运行事件一律保留（流仍需补发）。运行行、步骤、问题、消息与 `model_calls` 不删——账目与历史结论必须留存。
- 修订：每个技能只保留最近 N 个，更旧的删除（文件行随外键级联）。**仍被运行（`runs.skill_revision_id`）、当前指针（`skills.current_revision_id`）或共享版本来源（`repository_versions.source_revision_id`）引用的修订永不删除**，因此实际保留数可能大于 N；报告把这类计入 `protected`。
- 两段都返回 `considered / deleted / protected` 计数，便于核对策略确实按预期取舍。
