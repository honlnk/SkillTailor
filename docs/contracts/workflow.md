# 流程协议契约 workflow.json（首版 v1.0 草案）

> 状态：P00 固定草案，P06 实现时以版本化 JSON Schema 固化并补充细节。
> 目标读者：实现校验器、解释器与技能构建 UI 的开发者。

## 1. 顶层结构

```json
{
  "schema_version": "1.0",
  "name": "order-insight",
  "summary": "按订单号查询并汇总订单信息",
  "inputs_spec": {
    "order_id": { "type": "integer", "required": true, "description": "订单号" }
  },
  "entry": "fetch-order",
  "nodes": [ ... ],
  "edges": [ ... ],
  "outputs": {
    "message": { "ref": "nodes#/summarize/result" }
  }
}
```

- `schema_version` 必填；解释器按版本兼容性检查执行器与工具契约，不匹配直接拒绝。
- `inputs_spec` 声明运行入参的类型与必填性；未声明的输入不进入运行上下文。
- `entry` 必须指向存在的节点 ID。

## 2. 节点类型

| 类型 | 必填字段 | 说明 |
| --- | --- | --- |
| `tool` | `tool_name`、`params`、`next` | 仅允许 `query_database`、`ask_user` |
| `condition` | `cases`、`default` | 按运算符对引用求值，路由到目标节点 |
| `ask_user` | `kind`、`question`、`next` | 生成用户问题并等待；问题规范与 `runtime.md` 一致 |
| `output` | `values` | 结束节点，组装运行输出 |

- 节点 ID 全图唯一；`next` 与 `cases.then/else` 及 `default` 必须指向存在的节点。
- 图必须无环、从入口可达每个节点、每个可结束路径终止于 `output`。

## 3. 受限值引用

参数与输出只允许三种取值来源，不做模板字符串拼接：

```json
{ "ref": "inputs#/order_id" }
{ "literal": 30 }
"固定字符串"
```

- `inputs#` 后为 JSON Pointer，指向运行输入。
- `nodes#/<node_id>/result` 指向某节点结果（同样为 JSON Pointer）。
- 禁止 eval、脚本片段、开放模板语言；引用路径在静态校验时解析，绑定后再次校验类型。

## 4. 条件运算符

`condition` 节点的 `cases` 数组每项 `{ "when": <引用与运算>, "then": "<node_id>" }`：

- 运算符集合：`eq | ne | gt | gte | lt | lte | in | contains | is_null | is_not_null`。
- 类型必须在绑定后匹配（数值比较不接受字符串操作数）；不匹配按校验错误处理，不静默转换。
- 空值规则：引用值为 null 且运算符不支持空值比较时，走 `default` 分支而非抛错。
- 首个命中的 case 生效；无命中走 `default`；`default` 缺失视为校验错误。

## 5. 校验与错误

- 校验器同时被 `validate_workflow` 工具、保存草稿与构建 UI 调用，结果结构一致。
- 错误结构：`{ "code", "node_id", "config_path", "reason", "fix_hint" }`；页面与模型看到同一列表。
- 校验分级：结构错误（JSON/Schema）→ 图错误（唯一性、环、可达）→ 语义错误（引用、类型、工具白名单）。
- 技能修订保存时锁定 `content_hash`；运行时以哈希校验内容未被篡改。

## 6. 执行语义

- 合法配置编译为 LangGraph 图，复用 P02 的查询、问题与恢复组件。
- `ask_user` 节点触发 interrupt；问题幂等、恢复与取消语义见 `runtime.md`。
- 试运行与正式运行共用同一解释器；试运行也走完整校验与权限检查。
- 流程内不允许嵌套发起另一个流程（`run_workflow` 不在节点工具白名单内）。
