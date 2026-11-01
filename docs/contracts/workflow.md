# workflow.json 1.0 流程契约

本契约以 [架构设计](../architecture.md) 的四类节点及订单查询示例为准。版本化结构定义为 [`workflow.schema.json`](../../backend/app/modules/runtime/workflow_validation/workflow.schema.json)，它只覆盖结构；保存前还必须调用语义校验器。旧草案的 `inputs_spec`、`edges`、`outputs`、`nodes#`、`tool_name/params`、`cases/default` 均不属于本协议。

## 结构和控制流

顶层必须包含 `schema_version: "1.0"`、`id`、对象类型的 `inputs_schema`、`dependencies`、`entry`、`nodes`；可选 `name`、`description`。ID 以 ASCII 字母开头，后接至多 63 个字母、数字、下划线或连字符。节点最多 256 个，ID 唯一。所有节点从入口可达，边指向已有节点，图无环；所有正常路径以 `output` 结束，确认被拒绝且没有拒绝分支时取消运行。失败和取消由执行层处理，不能冒充正常输出。

- `tool`：`tool` 固定为 `query_database`，`arguments` 是参数模板，`next` 是成功后的目标。每个调用的工具都须在 `dependencies` 中声明 `{ "tool": "query_database", "contract_version": "1" }`；版本须匹配服务端注册表。首版也允许声明 `ask_user` 依赖，其版本同样匹配注册表；交互只能使用独立节点。管理工具、递归流程、脚本和任意 SQL 均不能作为业务工具节点。
- `condition`：`test` 是下述条件，`true` 和 `false` 分别指定目标。
- `ask_user`：`kind`、非空 `question`、`response_schema` 必填。`information` 使用 `next`；`selection` 使用非空 `options`（每项唯一字符串 `value` 和非空 `label`）及 `routes`（与选项值一一对应）。其答案 Schema 必须为字符串类型，`enum` 与选项集合一致，并实际接受每个选项。`confirmation` 包含 `{ "name": ..., "params": ... }` 形式的 `action` 快照以及 `on_accept`，可选 `on_reject`；答案 Schema 必须接受布尔 `true` 和 `false`。没有拒绝分支时拒绝即取消运行。问题取消也取消等待。执行层须在提问前绑定动作参数、保存具体快照及其哈希，回答时校验快照和答案；`action` 是确认上下文，不授权执行或自动派发任意工具。
- `output`：`value` 是输出模板，正常结束。

`steps.<id>#...` 引用当前节点之前的结果：工具结果为工具输出，问题结果为已验证答案，条件结果为布尔值。必须在从入口到该节点的**每条**路径上先完成该步骤，不能引用自身、未来节点或只在某个分支执行的节点；判断依据是图，而非节点数组顺序。引用的具体数据可能缺失，仍须在运行时检查。

## 值、引用和绑定

参数、输出、条件操作数及确认动作的 `params` 可包含 JSON 值、数组或普通对象；普通对象和数组递归解析。`{"ref":"inputs#/order_id"}` 指向运行输入，`{"ref":"steps.lookup#/data/0/id"}` 指向步骤结果。`#` 后为空表示整个值，否则必须是以 `/` 开始的 JSON Pointer；`~0` 代表 `~`，`~1` 代表 `/`，其他 `~` 转义无效。对象键按解码后的原样匹配；数组下标仅允许 `0` 或无前导零的十进制非负整数，`-`、负数、越界均为缺失。不存在的步骤、键或下标产生 `reference_missing`，不变成空串或 null。静态 Schema 能确定路径不可能存在时提前拒绝；可选字段、数组长度和开放对象等仍需绑定时检查。

`ref` 和 `literal` 是保留对象键：出现任一键时对象必须恰好只有该键。`{"literal": ...}` 内的完整 JSON 数据按原样复制，不再解释其中的保留键；包含这些键的普通业务数据须用 literal 包装。不能使用模板拼接、表达式、脚本或其他引用形式。绑定返回独立值，不修改输入、步骤结果或模板。

## 条件

`eq/ne/gt/gte/lt/lte/in` 结构为 `{"op": ..., "left": 值, "right": 值}`；`exists` 为 `{"op":"exists", "value": 值}`；`all/any` 为 `{"op": ..., "conditions": [条件, ...]}`，数组非空。条件结构不允许额外字段。

`eq/ne` 使用递归 JSON 相等：布尔与数字不同，数字整数和浮点按数值比较，null 只等于 null；`in` 的右侧必须为数组，逐项按同一相等规则比较。`gt/gte/lt/lte` 只接受数值，布尔、字符串、null、数组和对象均报类型错误，不隐式转换。普通比较遇到缺失引用报绑定错误；`exists` 的引用缺失为 false，存在但值为 null 仍为 true。`all` 和 `any` 从左到右短路，分别遇到 false 或 true 停止，允许用 `exists` 保护可选值。静态分析仍要求所引用步骤在每条路径上先完成。

## Schema、错误和限制

输入和答案使用 JSON Schema Draft 2020-12 的受限子集：`type`、`properties`、`required`、`additionalProperties`、`items`、`prefixItems`、`minItems/maxItems/uniqueItems`、`const/enum`、数值上下限及 `multipleOf`、字符串长度、对象属性数量、`allOf/anyOf/oneOf/not/if/then/else`、`title/description/default/examples`，可显式指定 `$schema` 为 Draft 2020-12 URI。拒绝 `$ref`、`$dynamicRef`、其他方言和未列出的关键字，不下载外部 Schema。工具契约也使用此子集，注册表由服务端提供并替换内置默认目录。

纯模块每个 JSON 对象上限 1,048,576 字节（按 JSON 转义后的 UTF-8 计），嵌套深度上限 64，最多返回 100 个问题；并有 Schema 中列出的节点及选项数限制。非 JSON、非有限数字、循环对象、无效 Schema、超限和不支持的引用均拒绝。错误包括 `code`、`node_id`（无节点时为 null）、`config_path`、`reason`、`fix_hint`；诊断不包含实际值。调用方应把用户输入与路径本身也视为潜在敏感信息，按产品策略处理日志。

静态分析采用保守的类型和路径推断，不能证明动态数据、分支条件、权限或资源存在；通过不意味着运行可授权。执行层必须对真实输入调用输入 Schema 校验，在实际绑定后对完整参数重新调用当前工具契约校验，并在执行及恢复时重新检查当前账号、资源、字段和数据范围权限。服务端工具目录和查询工具还负责资源、字段、操作、数据范围及分页等约束；内置默认契约只是离线结构基础，不能代替主线正式工具目录或权限控制。
