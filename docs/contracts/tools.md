# 工具契约（首版 v1.0）

> 状态：P00 固定草案，P01 起按实现修正。本文件与 `packages/api-client/src/contracts.ts` 保持一致；
> 后端 OpenAPI 导出后以程序校验代替人工比对。

## 1. 通用规则

1. 工具是 Agent 与流程节点可调用的唯一能力出口。首版仅提供下列 8 个工具，服务端以白名单校验。
2. 工具输入输出均为 JSON 可序列化结构，遵循统一错误信封（见 `runtime.md`）。
3. 工具调用携带幂等键：对话内以 `parent_task_id + tool_call_id` 派生；重复提交同一键只产生一次效果。
4. 对话 Agent 可使用全部 8 个工具；流程节点仅允许 `query_database` 与 `ask_user`（无递归执行流程的能力）。
5. 工具执行有超时上限；超时按失败处理并返回可读错误，不悬挂任务。

## 2. 工具清单

| 工具 | 场景 | 说明 |
| --- | --- | --- |
| `query_database` | 对话、流程 | 结构化只读查询演示业务库 |
| `ask_user` | 对话、流程 | 向用户提问并暂停等待回答 |
| `manage_workflows` | 仅对话 | 创建、修改、删除个人技能流程配置 |
| `validate_workflow` | 仅对话 | 校验 workflow.json 并返回结构化错误 |
| `run_workflow` | 仅对话 | 发起个人或已安装技能的运行（试运行/正式） |
| `browse_skill_repository` | 仅对话 | 检索共享技能仓库 |
| `install_skill` | 仅对话 | 安装或升级仓库技能到个人环境 |
| `upload_skill` | 仅对话 | 将个人技能发布到共享仓库 |

## 3. query_database

项目侧结构化输入（非 DB2Rest 原生格式），由服务端校验并翻译：

```json
{
  "datasource": "demo-business",
  "resource": "orders",
  "fields": ["id", "customer_id", "order_date"],
  "filters": [
    { "field": "id", "op": "eq", "value": 30 }
  ],
  "order_by": "order_date",
  "order_dir": "desc",
  "limit": 50,
  "offset": 0
}
```

- `datasource` 必须是服务端资源目录中注册的别名，禁止连接串、主机名或原始 SQL。首版唯一别名 `demo-business`（实现：`backend/app/modules/tools/data_catalog.py`）。
- `resource` 必须在目录中注册；`fields`、`filters[].field`、`order_by` 必须是目录声明过的字段。已开放资源：`orders`（20 字段）、`order_details`（10）、`customers`（17）、`products`（13）、`inventory_snapshot`（6，P01-07 合成快照）、`tickets`（8，P01-07 只读工单，授权范围同客户 Scope）。
- 二进制列（`attachments`）不进入目录；长文本列（如 `notes`、`description`、`address`）仅可选取，不可筛选、不可排序。
- `op` 取值：`eq | ne | gt | gte | lt | lte | in | like | is_null | is_not_null`。可用集合由字段类型与可空性决定（目录为唯一依据）：数值/整数支持全部比较与 `in`；datetime 支持 `eq/ne/gt/gte/lt/lte`；字符串支持 `eq/ne/in/like`；可空字段额外支持 `is_null/is_not_null`。
- 取值格式：datetime 值为 ISO 格式 `YYYY-MM-DDTHH:MM:SS`（服务端归一化补全 `T00:00:00`，网关拒绝仅日期值）；`like` 为子串匹配，服务端负责包裹 `%` 并转义用户值中的 `%`/`_`；`in` 的值不允许包含 `,`、`(`、`)`。
- 排序：`order_by` 限目录可排序字段；`order_dir` 缺省随资源默认排序（默认主键升序）。
- 分页与超时上限：`limit` 缺省 20、上限 200（与网关 DEFAULT_FETCH_LIMIT 对齐），超出由服务端裁剪并标记 `truncated`；`offset` 上限 10000；单次查询超时预算 5 秒（适配层硬上限 8 秒）。
- 服务端将用户授权范围（如客户 Scope）以 AND 并入过滤条件，不能被用户输入绕过。实现（P01-05）：登记身份的范围条件在 query_database 唯一入口内编译——`orders` 按 `customer_id in 范围`、`order_details` 按经 scoped orders 推导的 `order_id in 白名单`（fail-closed：范围超限/为空/未登记身份一律 403）、`customers` 按 `id in 范围`；`products` 为全局只读目录数据。测试用户映射：A→客户 {1,3,4,27}（含 Company AA/订单 30），B→客户 {6,7,8}，互不相交。
- `limit` 由服务端裁剪到目录上限；结果超限标记 `truncated`。

结果：

```json
{
  "status": "ok",
  "data": [ { "id": 30, "customer_id": 27, "order_date": "2006-01-15T00:00:00" } ],
  "page": { "limit": 50, "offset": 0, "truncated": false }
}
```

- 客户公司名等关联展示字段不在 `orders` 上（v1 不做跨表 join），由 `customers.company` 按 `customer_id` 二次查询，或经 P01-08 的 O1001 演示映射提供。

- `status=empty` 表示查询成功但无结果，不是失败；`data` 为空数组。
- 错误分类（统一错误信封，实现 `backend/app/modules/tools/query_database.py`）：
  - `query_validation_failed`（422）：目录外数据源/资源/字段/排序、运算符不允许、值类型或格式不符；输入模型不接受原始过滤字符串与 SQL（多余键直接 422）。
  - `query_permission_denied`（403）：授权层拒绝（P01-05 客户 Scope）。
  - `query_gateway_unavailable`（503）：网关连接失败。
  - `query_timeout`（504）：超过资源超时预算（默认 5s，硬上限 8s）。
  - `query_gateway_error`（502）：网关返回非预期状态（含应用↔网关凭据失配，网关响应体不透传）。
- 服务端实现：`extra_conditions`（服务端授权条件）与用户 filters 在 RSQL 片段层 AND 拼接；`truncated` 以「生效 limit+1 探测行」精确判定，截断时经网关 `/count` 补 `total_available`。
- 调试入口：`POST /api/admin/tools/query-database`（与 P05 Agent 工具同一服务层；P03 起挂管理台鉴权）。

## 4. ask_user

输入：

```json
{
  "kind": "information | selection | confirmation",
  "question": "需要订单明细还是摘要？",
  "options": [ { "value": "detail", "label": "明细" } ],
  "response_schema": { "type": "string", "enum": ["detail", "summary"] },
  "action": { "name": "delete_skill", "params": { "skill_id": "..." } }
}
```

- `selection` 必须提供 `options`；`confirmation` 必须提供 `action`。
- 产生 `UserQuestion`（唯一 question_id、所属任务/运行、节点、答案规范、状态），任务进入 `waiting_user` 并释放执行槽。
- 问题的幂等性见 `runtime.md` 第 4 节：同一节点重放不生成重复问题。
- 答案由用户经 API 提交，服务端按 `response_schema` 校验；不合法答案被拒绝且问题保持待答。

## 5. 流程相关工具（manage/validate/run）

- `manage_workflows`：draft → validated → revision 的写入操作，返回修订 ID；输入含 workflow.json 内容与意图。
- `validate_workflow`：纯校验，不改状态；返回与 P06 校验器相同的结构化错误列表（错误码、节点 ID、配置路径、原因、修正提示）。
- `run_workflow`：以技能修订或已安装版本 ID 发起运行，`mode` 为 `formal | trial`；返回 run_id 而非业务结果。对话内以工具调用幂等键查回同一个原子运行，避免重复发起。

## 6. 仓库相关工具（browse/install/upload）

- `browse_skill_repository`：按关键词检索仓库已发布技能，返回版本概要。
- `install_skill`：安装或升级到个人环境；已安装版本被仓库更新覆盖前必须显式升级，不自动变更。
- `upload_skill`：把个人修订发布为仓库共享版本；发布内容做与个人技能相同的文件限制检查。

## 7. 版本与演进

- 工具名与输入字段一旦进入本契约，首版内不再重命名；新增字段必须可选并向后兼容。
- 每个工具的详细 JSON Schema 在对应阶段实现时补充到本目录，作为前后端共同的唯一依据。
