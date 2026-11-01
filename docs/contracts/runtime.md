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
