# Agent 聊天与技能工作流平台架构设计

版本：1.0  
日期：2026-11-01  
需求依据：[PRD v0.6](./PRD.md)  
状态：已定稿，作为首版实现与验收的架构基线；技术验证与配置检查按文末实施要求执行

本项目采用两个独立 Vue 前端、一个模块化 FastAPI 后端和独立执行 Worker。对话 Agent 本身实现为一个 LangGraph StateGraph，采用 ReAct 的模型决策、工具执行、结果观察循环，负责理解需求、生成流程、选择工具和解释结果；工作流执行器负责按固定配置执行步骤、判断分支、等待用户和恢复任务。两者共用工具注册表、权限策略与模型调用入口。

首版优先完成可追踪、可恢复的执行链路。技能、发布版本和运行实例分别建模，运行固定内容快照。业务查询通过受限适配层访问 DB2Rest，应用数据与业务数据使用独立账号和访问路径。

## 需求边界与设计取舍

| 类别 | 内容 |
| --- | --- |
| 需求与 Agent 架构 | Vue 双前端、FastAPI、LangChain 与 LangGraph、默认 DeepSeek、DB2Rest、只读业务查询、八个 Agent 工具、技能仓库、用户交互与恢复；Agent 使用单个 LangGraph StateGraph 实现 ReAct |
| 首版架构 | 单代码库的模块化后端、API 与 Worker 分进程、MySQL 持久化任务调度、SSE 进度事件、不可变内容修订、受限 JSON 流程协议 |
| 实施验证项 | MySQL checkpoint 适配、父子任务恢复、DB2Rest 查询转换与权限条件、Provider 工具调用和 usage 兼容 |
| 首版范围外 | LLM Wiki、通用文档解析、任意脚本执行、流程画布编辑、技能流程中的循环与并行、企业业务写入与审批集成 |

界面继续统一使用“技能”或“工作流”。内部区分技能包、流程定义和运行实例，以支持安装、版本管理和历史追溯。首版最小流程实现查询、条件、用户交互和输出；PRD 提及的模型节点保留为后续协议扩展。

## 总体架构

```mermaid
flowchart TB
    User[Vue 用户端] --> API[FastAPI 接口服务]
    Admin[Vue 管理台] --> API
    API --> Services[应用服务与权限策略]
    Services --> Queue[MySQL 持久化任务调度]
    Queue --> Worker[执行 Worker]
    Worker --> Start

    subgraph AgentGraph["对话 Agent：一个 LangGraph StateGraph，采用 ReAct"]
        Start["START"] --> Reason["agent 节点：Reason 模型决策"]
        Reason --> Route{"是否包含 tool_calls"}
        Route -->|是| Act["tools 节点：Act 工具执行"]
        Act -->|工具完成后| Observe["Observation：ToolMessage 写回共享 messages"]
        Observe -->|携带工具结果继续决策| Reason
        Route -->|否| Finish["END：返回本轮回答"]
    end

    Worker -->|调度子运行| Workflow["工作流执行器：JSON 配置生成的 LangGraph 图"]
    Act --> Tools[工具注册表与适配层]
    Tools -->|run_workflow| Workflow
    Workflow --> Tools
    Tools --> DB2Rest[内部 DB2Rest 服务]
    DB2Rest --> BusinessDB[Northwind 业务库 只读账号]
    Reason --> Model[统一模型调用入口]
    Model --> Provider[DeepSeek 或兼容 Provider]
    AgentGraph -.->|checkpoint 保存与恢复| Checkpoints[图状态持久化]
    Workflow -.->|checkpoint 保存与恢复| Checkpoints
    Checkpoints --> AppDB[应用数据库]
    Services --> AppDB
    Worker --> AppDB
    Model --> AppDB
```

图中的对话 Agent 是一个有状态的 LangGraph 图，ReAct 循环发生在图内部：`agent → tools → 工具结果写回 messages → agent`。模型没有发出工具调用时，本轮进入 END。Observation 表示工具结果回填，不要求额外调用模型或实现一个独立图节点；图中的菱形表示条件边路由。

`tools` 节点调用统一工具适配层；执行 `run_workflow` 时，将固定流程交给另一个按 JSON 配置构建的执行图。工作流执行器回调工具适配层时仅允许 query_database 和 ask_user，不允许递归调用 run_workflow。工具最终结果返回对应调用并形成 ToolMessage；遇到用户等待或子运行等待时，先持久化并暂停，完成恢复后再继续循环。

Agent 图和工作流执行器是同一后端中的逻辑模块。API 与 Worker 共用代码和数据库，分别负责请求处理与任务推进。技能仓库、用户管理、模型配置和费用记录先保留在同一应用中。

开发环境保留用户端 5173、管理台 5174、API 8000 的规划；正式环境两个域名各自通过 `/api` 反向代理到 FastAPI。DB2Rest 仅允许服务端访问。域名、菜单与 CORS 均不作为身份或权限依据。

### 组件选择

| 组件 | 采用方案 | 作用与边界 |
| --- | --- | --- |
| 两个前端 | Vue 3、TypeScript、Vite | 独立启动和构建，共享接口类型与必要 UI 组件 |
| 后端 API | FastAPI、Pydantic | 身份验证、输入校验、用户与管理接口 |
| 应用持久化 | MySQL 8.4、SQLAlchemy、Alembic | 沿用现有数据库，管理业务表与迁移 |
| Agent 与执行图 | LangChain、LangGraph StateGraph | Agent 以单图实现 ReAct，固定流程按配置构图，两者均支持 checkpoint |
| 任务调度 | MySQL 任务表与 Worker | 持久化领取、租约、有限重试与重启恢复 |
| 前端进度 | HTTP API 与 SSE | 命令通过 HTTP 提交，进度通过事件流推送 |
| 技能包存储 | 应用数据库中的受限文本文件记录 | 首版包较小，文件内容与不可变修订一起提交；下载时生成归档 |
| 业务数据访问 | DB2Rest 与只读数据库账号 | 通过后端允许的资源和查询结构访问 |

MySQL 已有社区 checkpoint 适配器，需锁定版本验证后使用。LangGraph 官方文档提供了 PostgreSQL 的生产持久化示例；若 MySQL 验证不满足要求，再评估调整应用存储或增加 checkpoint 存储，不在首版预先引入第二套数据库。[MySQL 适配器](https://github.com/tjni/langgraph-checkpoint-mysql)、[LangGraph 数据库持久化](https://docs.langchain.com/oss/python/langgraph/add-memory)

## 模块职责与代码组织

| 模块 | 主要职责 |
| --- | --- |
| identity | 用户与管理员登录、账号状态、会话验证、操作主体 |
| conversations | 消息、对话任务、工具展示、父子任务关联 |
| skills | 个人技能、不可变修订、启停、受限包文件访问 |
| repository | 上传、校验、版本状态、下载、安装与来源记录 |
| runtime | 流程校验与编译、执行、checkpoint、用户问题、取消与恢复 |
| tools | 八个工具定义、输入输出规范、上下文绑定、查询适配 |
| models | Provider 修订、连接测试、统一调用、usage 归一化与计价 |
| jobs | 调度、租约、重试、异常退出后的任务接管 |

页面 API 和 Agent 工具共用应用服务。例如，页面修改技能与 `manage_workflows` 修改技能都进入 skills 服务，不能各自实现一套权限和版本规则。核心服务不依赖 HTTP 请求对象；API 和 Worker 均通过明确的执行上下文调用服务。

代码按以下目录组织：

```text
apps/
  user-web/
  admin-web/
packages/
  api-client/
  ui/
backend/
  app/
    api/user/
    api/admin/
    modules/
      identity/
      conversations/
      skills/
      repository/
      runtime/
      tools/
      models/
      jobs/
    infrastructure/
  migrations/
  tests/
docs/
database/
scripts/
```

模块之间通过应用服务调用，避免跨模块直接修改彼此的数据表。外部 Provider、DB2Rest、checkpoint 和包存储均通过适配器接入，便于隔离协议变化。

## 对话 Agent 与流程执行器

### Agent Graph 与 ReAct 循环

对话 Agent 本身是一个 LangGraph StateGraph，ReAct 循环由图节点和条件边实现。Worker 调用这个图推进对话任务，API 负责提交输入与读取结果。

| 图元素 | 职责 | 后续路径 |
| --- | --- | --- |
| START | 接收本轮用户输入或恢复已有任务 | 进入 agent 节点 |
| agent 节点 | 调用模型，基于共享消息做出回答或生成结构化 tool_calls | 条件边检查是否有工具调用 |
| 条件边 | 根据 tool_calls 路由，不额外调用模型 | 有调用进入 tools，无调用进入 END |
| tools 节点 | 按工具注册表执行调用，将结果以匹配 tool_call_id 的 ToolMessage 写回 messages | 完成后返回 agent，等待时中断并保存状态 |
| END | 完成本轮回答并保存消息 | 后续用户消息可在同一会话图状态上开始新一轮 |

ReAct 在这里表示 Reason、Act 和 Observe 的循环：模型决策、执行工具、读取工具结果后继续决策。Observe 由工具结果写回共享状态实现，不另设一次“观察模型调用”；Reason 不要求输出或展示模型内部思维。该循环与官方所述的模型和工具交替执行模式一致。[LangChain Agent 循环](https://docs.langchain.com/oss/python/langchain/agents)

图的共享 State 至少保存 messages、当前任务标识、待处理工具调用及等待问题或子运行的关联。用户身份、权限和 Provider 修订通过服务端运行上下文绑定，不能由模型改写。checkpoint 关联稳定的会话标识，具体工具调用与子运行仍通过独立任务 ID 追踪；同一会话的图状态由一个任务串行推进。

服务端提供当前用户允许使用的工具、技能摘要和查询资源说明，模型决定直接回答、追问、调用工具或执行已有技能。选中技能后加载说明，参考文档按需读取。

Agent 图允许 ReAct 迭代，但需要设置模型调用轮数、工具调用次数与执行时间上限，并在节点边界检查取消。首版“无循环”的限制针对用户编写的 workflow.json 固定流程，不限制 Agent 图中的必要工具调用循环。

创建流程时，模型生成包内容草稿，程序校验后返回具体问题，模型据此修订。用户能够查看配置、变更和试运行结果，再保存可执行修订。缺失工具能力时返回缺失依赖，不以生成文本代替工具实现。

### 固定流程

执行器将校验通过的 JSON 配置构建为 LangGraph 执行图。查询、分支和用户交互分别对应独立节点，参数绑定与条件运算由程序处理。固定流程不需要每执行一步就调用模型。

一个运行固定技能内容、流程协议版本、执行器兼容版本和工具契约版本。恢复时加载同一快照并重建兼容执行图。checkpoint 保存执行状态，不替代流程定义或执行代码的版本管理；服务升级需保留对仍在等待的旧协议和状态的兼容能力。

### 父子任务

`run_workflow` 创建可独立查询的子运行，同时记录父对话任务、调用标识与子运行 ID。相同工具调用被重放时，查回原子运行，不能创建第二个运行。

子运行等待用户时，前端展示其问题，依赖它的父任务同时暂停推进。用户回答后先恢复子运行；子运行完成，再将最终结果作为原工具调用结果交给 Agent。异步调用返回的运行 ID 是调度信息，不能被 Agent 当作已完成的业务结果。

父任务等待子运行时不占用 Worker 执行槽。子运行成功、失败或取消后，均通过可幂等处理的完成通知唤醒父任务。

## 工具与权限边界

| 工具 | 对话 Agent 可用 | 流程节点可用 | 服务实现 |
| --- | --- | --- | --- |
| manage_workflows | 是 | 否 | 当前用户技能管理和包内文本读取 |
| validate_workflow | 是 | 否 | 结构、依赖、引用与分支校验 |
| run_workflow | 是 | 否 | 锁定修订，创建或查回子运行 |
| query_database | 是 | 是 | 结构化只读查询与权限过滤 |
| browse_skill_repository | 是 | 否 | 已发布技能与版本查询 |
| install_skill | 是 | 否 | 安装指定版本，保留来源 |
| upload_skill | 是 | 否 | 将明确选定的个人修订提交共享 |
| ask_user | 是 | 是 | 创建用户问题并暂停任务 |

每个工具在代码中注册输入规范、输出规范、契约版本、权限检查和允许调用场景。模型参数不包含可切换身份的 `user_id`、管理员角色或数据库凭据；执行主体来自认证与运行上下文。

技能包内容和数据库返回的文本均作为数据处理，不能改变权限或工具白名单。安装技能也不会增加资源权限。共享上传要求存在与具体修订绑定的用户共享意图，不能只凭技能说明要求自动上传。

执行前和恢复时重新检查账号与当前授权。流程内容保持固定，权限以执行时的有效授权为准；停用账号或撤销权限不会因旧 checkpoint 而被绕过。

## 技能包与流程协议

### 包结构

```text
order-detail-query/
  SKILL.md
  workflow.json
  examples.json
  references/
    business-rules.md
```

`SKILL.md` 使用 Agent Skills 的元数据与说明结构；`workflow.json` 是本项目协议；`examples.json` 和 `references/` 可选。首版只接受白名单文本文件，不执行包内代码。读取路径经过规范化和归属检查，拒绝绝对路径、目录穿越、符号链接与超限内容。

初版将包文件保存在应用库，以修订 ID 和规范化相对路径定位。模型只能通过受限包读取接口访问内容。共享包从选定修订的允许文件生成，不从会话或运行目录整体打包；示例必须使用公开样例或合成数据，上传校验对疑似凭据和业务数据给出阻断或人工处理结果。

Agent Skills 允许的目录比本项目范围更广。采用其说明格式，不代表支持任意第三方技能的脚本或平台依赖。[Agent Skills 规范](https://agentskills.io/specification)

### 最小节点与引用

协议首版包含四类节点：

| 类型 | 行为 |
| --- | --- |
| tool | 调用已注册的 query_database，成功后进入 next |
| condition | 使用受限运算符选择 true 或 false 分支 |
| ask_user | 保存问题，等待符合 response_schema 的真实答案，再选择分支 |
| output | 生成结构化输出，结束当前流程 |

协议使用 `schema_version` 标识解释规则。技能的展示版本、个人修订 ID 和协议版本分别保存。

动态值使用 `{"ref":"inputs#/order_id"}` 或 `{"ref":"steps.lookup#/data/0/id"}` 表示。`#` 后采用 JSON Pointer 路径；这是本项目的值引用语法，不是 JSON Schema 的 `$ref`。普通对象递归解析，需原样包含保留字段时使用 `{"literal":值}`。缺失路径报参数绑定错误，不隐式转换为空字符串。

条件首版支持 `eq`、`ne`、`gt`、`gte`、`lt`、`lte`、`in`、`exists`、`all` 和 `any`，每个运算符定义参数数量、类型和空值规则。集合先作为完整 JSON 值传递，可供查询的 `in` 条件使用；不开放脚本、模板表达式、循环或任意函数。

### 流程示例

下面的配置查询一个订单，存在时询问用户是否查看明细。资源对应现有 Northwind 表，仍需在服务端资源目录中显式开放；可用输入为 `{"order_id":30}`。

```json
{
  "schema_version": "1.0",
  "id": "order-detail-query",
  "inputs_schema": {
    "type": "object",
    "properties": {"order_id": {"type": "integer", "minimum": 1}},
    "required": ["order_id"],
    "additionalProperties": false
  },
  "dependencies": [{"tool": "query_database", "contract_version": "1"}],
  "entry": "lookup",
  "nodes": [
    {
      "id": "lookup", "type": "tool", "tool": "query_database",
      "arguments": {
        "datasource": "demo-business", "resource": "orders",
        "fields": ["id", "customer_id"],
        "filters": [{"field": "id", "op": "eq", "value": {"ref": "inputs#/order_id"}}],
        "limit": 1
      },
      "next": "check_found"
    },
    {
      "id": "check_found", "type": "condition",
      "test": {"op": "eq", "left": {"ref": "steps.lookup#/status"}, "right": "empty"},
      "true": "not_found", "false": "choose"
    },
    {
      "id": "choose", "type": "ask_user", "kind": "selection",
      "question": "订单已找到，是否继续查看商品明细？",
      "options": [
        {"value": "details", "label": "查看明细"},
        {"value": "summary", "label": "只看订单摘要"}
      ],
      "response_schema": {"type": "string", "enum": ["details", "summary"]},
      "routes": {"details": "details", "summary": "summary"}
    },
    {
      "id": "details", "type": "tool", "tool": "query_database",
      "arguments": {
        "datasource": "demo-business", "resource": "order_details",
        "fields": ["id", "order_id", "product_id", "quantity", "unit_price"],
        "filters": [{"field": "order_id", "op": "eq", "value": {"ref": "steps.lookup#/data/0/id"}}],
        "limit": 100
      },
      "next": "complete"
    },
    {
      "id": "complete", "type": "output",
      "value": {"outcome": "details", "order": {"ref": "steps.lookup#/data/0"}, "details": {"ref": "steps.details#"}}
    },
    {
      "id": "summary", "type": "output",
      "value": {"outcome": "summary", "order": {"ref": "steps.lookup#/data/0"}}
    },
    {
      "id": "not_found", "type": "output",
      "value": {"outcome": "not_found", "order_id": {"ref": "inputs#/order_id"}}
    }
  ]
}
```

查询工具成功返回 `status`、`data` 与 `page`；其中 `status` 为 `ok` 或 `empty`，`page` 明确是否截断及后续游标。无权访问、超时和服务不可用属于失败，默认使工具节点和流程失败，不被送入示例的“订单已找到”分支。示例输出完整的明细查询结果，以保留分页信息。

确认类型的 ask_user 另行包含具体动作和参数快照，并绑定其哈希；答案为同意或拒绝。拒绝走显式分支，没有拒绝分支则取消运行；取消问题也取消对应等待，不继续推进。上述 selection 示例只是选择查询范围，不涉及新增业务权限。

### 校验要求

程序校验依次处理 JSON 结构、节点类型、工具契约、数据引用、控制路径和限制条件。至少检查节点 ID 唯一、入口存在、边目标存在、无环、节点可达、每条可行路径能结束，以及流程节点不能使用管理工具或递归运行。

引用的步骤必须在当前路径上已完成，不能只因节点在数组中排得靠前就视为可引用。引用仅在部分分支存在时，应拒绝该配置或要求先汇合成明确的公共输出。工具的具体实参在运行时绑定后再做一次类型与权限校验。

错误返回包含错误码、节点 ID、配置路径、原因和可修正提示，例如 `nodes.details.arguments.filters[0].value`。校验通过不表示数据一定存在，也不表示未来授权永久有效。

## 运行状态与用户交互

### 状态流转

对外运行状态采用 PRD 中的六类：`queued`、`running`、`waiting_user`、`succeeded`、`failed`、`cancelled`。`running` 可进入等待、成功、失败或取消；`waiting_user` 接受有效答案后回到 `queued`，也可被取消。终态不再恢复。

父任务等待子运行是调度依赖，通过 `waiting_on_run_id` 表示，不新增一种对外状态。子运行等待用户时，父任务可显示 `waiting_user` 并关联同一问题；问题答案始终提交到实际拥有该问题的运行。

### 用户问题

问题记录至少包含 `question_id`、用户、对话、运行、节点、交互类型、问题内容、答案规范、动作摘要、快照哈希、interrupt 标识、状态和答案。模型只生成问题内容，不能提交恢复所需的可信用户答案。

响应接口按以下顺序处理：

1. 校验登录用户、账号状态、问题归属和答案格式。
2. 在事务中锁定问题与运行，检查仍处于可回答状态。
3. 条件更新问题，保存答案，并写入恢复任务。
4. Worker 领取任务，核对 checkpoint 对应的 interrupt 后恢复。
5. 已接受的相同请求返回原结果；冲突答案返回冲突，不再次推进。

答案提交与恢复任务入库在同一应用数据库事务中完成。checkpoint 由运行时独立提交，两者之间通过稳定标识和重试对账衔接，不假设可以组成一个跨组件事务。只有 checkpoint 中确实存在的待恢复 interrupt 才接受推进；界面收到较早的问题事件时可以显示“正在等待”，但不能绕过此检查。

LangGraph 恢复时会重新进入中断所在节点，因此创建问题应使用稳定幂等键，例如运行 ID、节点 ID 与交互序号的组合。中断前不放不可重复的副作用，也不将中断异常当作普通工具失败吞掉。[LangGraph 中断与恢复](https://docs.langchain.com/oss/python/langgraph/interrupts)

### 重试与取消

任务表通过数据库锁或条件更新实现领取，Worker 持有有期限的租约并定期续租。Worker 退出后，租约过期的任务可重新领取；每次领取带递增的所有权标识，旧 Worker 不能覆盖新 Worker 的状态。

查询瞬时失败可有限重试，校验错误、无权限和用户拒绝不重试。模型请求重试分别记录实际调用。checkpoint 之外仍可能出现“外部请求完成、结果尚未持久化就退出”的窗口，首版只读查询允许重做；未来业务写入必须依赖工具或外部系统的幂等能力。

取消通过持久化标记传播到父子任务。Worker 在调度节点前检查取消，取消后拒绝旧问题回答、不创建后续节点；已发出的查询或模型请求尽力终止，其实际用量仍需记录。

## 数据模型与版本

| 数据组 | 核心实体 | 关键规则 |
| --- | --- | --- |
| 身份 | users、auth_sessions | 一个默认管理员，普通用户可启停，认证会话可失效 |
| 对话 | conversations、messages、agent_tasks | 消息与任务关联，任务保存模型配置修订 |
| 个人技能 | skills、skill_revisions、skill_files | 修订不可变，文件按修订和路径唯一，当前修订是指针 |
| 共享仓库 | repository_skills、repository_versions、installations | 发布状态作用于版本，安装固定版本与内容哈希 |
| 执行 | runs、run_steps、run_events、user_questions | 保存快照、节点结果、顺序事件和用户答案 |
| 调度 | jobs、task_notifications | 幂等创建，租约领取，完成通知可重放 |
| 模型与费用 | providers、provider_revisions、price_revisions、model_calls | 连接配置和价格分别修订，逐次调用唯一计量 |
| 管理记录 | admin_audit_logs | 记录模型切换、用户维护和仓库状态操作 |
| 图状态 | checkpoint 适配器所需表 | 由选定适配器管理结构和迁移 |

个人技能修订、仓库版本和安装记录分开保存。修改已安装技能时创建个人副本，保留来源；删除个人技能不删除历史运行或已独立上传的仓库版本。技能启停影响新运行，已有运行仍使用锁定的快照并重新检查授权。

运行保存内容哈希和快照关联；相关修订在历史运行仍需读取时不能物理删除。已发布版本不原地覆盖，多版本可以同时发布。推荐版本是单独指针，不能用“最新一条记录”隐式决定。

Provider 编辑产生新修订，当前选择指向具体修订。新任务固定该修订，子流程继承父任务配置；旧任务恢复时不自动切换。Key 加密存储并通过受控引用读取，不进入 checkpoint、事件或模型上下文。凭据被撤销时旧任务明确失败，不静默改用其他配置。

## 模型调用与费用

统一模型入口供聊天、流程生成与修改、辅助调用以及后续模型节点使用。首版先定义 DeepSeek 与约定的兼容协议范围，连接测试同时验证基础响应和工具调用，不能只用地址可访问判断兼容。[DeepSeek 工具调用](https://api-docs.deepseek.com/guides/tool_calls/)

每次实际请求保存唯一调用 ID、逻辑任务、尝试序号、用户、用途、Provider 修订、实际模型、请求时间、状态、usage 与价格快照。逻辑步骤 ID 用于追踪，多次实际请求不能共用唯一计量键。重复保存同一次请求以唯一约束去重。

Provider 配置在任务启动时固定；价格按每次调用发生时选定。缓存命中与未命中只在 Provider 明确返回可用分类时分项计算，避免与总输入 Token 重复累计。费用使用精确小数，按币种分别汇总。

流式调用中断、取消或未取得完整 usage 时，将用量标记为不完整，费用保持待确定或仅展示已知部分，不能补成确定的零。管理员连接测试使用系统管理归属，不记入普通用户账目。LangChain 回调可以辅助采集，但计量唯一性与落库规则放在统一模型入口。

## 查询资源与业务数据

服务端维护资源目录，定义数据源别名、允许的表或视图、字段类型与说明、可用筛选和排序、默认分页、最大返回量与超时。目录按用户授权裁剪后提供给 Agent，也用于流程校验和运行时检查。首版目录由代码和部署配置维护，不增加后台配置页面或第九个模型工具。

查询请求依次经过结构校验、资源与字段授权、身份范围附加、分页限制和 DB2Rest 转换。用户数据范围与模型筛选使用强制 AND 组合，模型不能通过 OR 条件覆盖。校验器构建查询结构并编码成 DB2Rest 支持的语法，不直接拼接模型提供的过滤字符串。

DB2Rest 仅连接 Northwind 等业务库，使用 SELECT 账号；应用写入使用独立应用账号。DB2Rest 支持写入且认证默认关闭，部署时显式配置认证和访问规则，限制内部入口。[DB2Rest 配置](https://db2rest.com/docs/configuration-parameters)

Northwind 没有天然对应平台用户的数据归属，演示需显式定义“用户到客户范围”的授权映射或统一演示范围。不能只创建平台用户，就声称已经具备客户级数据隔离。

现有库使用数字订单 ID，30 号订单可以作为首个查询案例。库存数据是流水，需定义交易类型、统计时间和数量口径后再提供库存资源；PRD 的 O1001、工单表及预设缺货场景需另行映射或补充样例。[本地数据说明](./northwind.md)

## API 与前端事件

以下为首版接口约定，具体请求和响应类型在接口实现时通过 OpenAPI 固定。

| 接口 | 作用 |
| --- | --- |
| POST /api/user/conversations/{id}/messages | 保存用户消息，创建对话任务，返回消息和任务 ID |
| GET /api/user/tasks/{id} | 读取对话任务与关联运行 |
| GET /api/user/tasks/{id}/events | 按事件游标订阅任务与子运行进度 |
| POST /api/user/runs | 从指定修订或安装版本创建试运行或正式运行 |
| GET /api/user/runs/{id} | 读取状态、步骤与未完成问题 |
| POST /api/user/runs/{id}/cancel | 幂等取消运行及其执行依赖 |
| POST /api/user/questions/{id}/responses | 提交可信用户答案，触发恢复 |
| /api/user/skills 与 /api/user/repository | 个人技能、仓库、安装和下载接口组 |
| /api/admin/providers 与 /api/admin/usage | 模型配置、手动选择、计价与用量接口组 |
| /api/admin/repository 与 /api/admin/users | 仓库版本和普通用户管理接口组 |

前端事件使用统一信封，包含 `event_id`、`sequence`、`task_id`、可选 `run_id`、类型、时间与 payload。事件类型覆盖消息增量、工具开始与完成、步骤状态、用户问题、运行结束及错误，不展示模型内部思维。

重要状态和最终消息先持久化再通知。Token 增量可批量发送与落盘；重连时以已保存消息和运行快照恢复界面，再补取游标后的事件。事件过期时明确要求重新加载快照，不保证无限期保留每个 Token 片段。

两个前端均经各自同源代理访问 API。分别使用主机限定的安全会话 Cookie，并区分用户端和管理端会话用途；涉及修改的请求进行 CSRF 与来源校验。服务端始终检查角色、对象归属和账号状态，不能依赖前端路由隐藏管理能力。

## 参考项目与适用范围

| 参考系 | 可借鉴内容 | 本项目采用方式 |
| --- | --- | --- |
| [Dify](https://github.com/langgenius/dify) | 流程定义、运行快照、调试与人工输入节点 | 作为主要产品和后端建模参考，按本项目边界自行实现 |
| [LangGraph](https://docs.langchain.com/oss/python/langgraph/persistence) | Agent 图、状态保存、中断与恢复 | 作为执行基础，应用层补齐授权、调度、幂等与版本 |
| [Agent Skills](https://agentskills.io/specification) | 元数据、技能说明与按需读取参考资料 | 采用受限子集，增加本项目 workflow.json 协议 |
| [NovAI](https://github.com/honlnk/NovAI) | 对话驱动操作、diff 预览、确认、停止与中途补充 | 参考交互；其本地文件和用户自持 Key 模式不作为服务端架构 |
| [FastGPT](https://github.com/labring/FastGPT) | 聊天与可视化 AI 流程的产品组织 | 用于产品对照，知识库与画布能力不进入本次最小范围 |

Dify 的运行模型保存版本、图配置与输入输出，适合参考“定义与实例分离”的建模；Human Input 将等待用户作为流程节点，适合参考问题表单与分支处理。[运行模型源码](https://github.com/langgenius/dify/blob/main/api/models/workflow.py)、[Human Input 设计](https://www.dify.ai/de/blog/the-human-input-node-bringing-human-judgment-into-automated-workflows)

这些资料分别覆盖产品、协议和运行时，尚不能替代本项目的权限与恢复验收。若后续选择复制代码或整套平台二开，应针对选定版本另行评估代码适配、部署成本与许可要求。

## 实施顺序与验收

| 阶段 | 交付内容 | 完成标准 |
| --- | --- | --- |
| 技术验证 | MySQL checkpoint、Worker、单个 query_database、ask_user | 查询后暂停，重启服务后原用户回答，按同一快照继续；重复回答不重复推进 |
| 基础链路 | 双前端、登录、Provider、模型入口、DB2Rest 查询 | 管理员配置模型后普通用户可真实查询；权限与逐次 usage 可追踪 |
| 个人技能 | 包存储、修订、DSL 校验与执行、预览、试运行、父子任务 | 用户通过对话创建和修改流程，保存后复用；停止、失败和恢复表现一致 |
| 共享仓库 | 上传、版本校验与发布、浏览、下载、安装 | 私有技能不自动公开，多版本并存，安装和升级不影响旧运行 |
| 管理与交付 | 用户管理、费用统计、审计、双域名、恢复验证 | 停用生效、价格历史正确、管理接口隔离、部署与数据初始化可复现 |

技术验证阶段可先用固定配置和测试账号完成，不要求提前建设完整页面。验证通过后再铺开业务模块，以减少持久化选型和流程协议的返工。

验收重点包括：其他用户不能读取或回答本人的问题；相同确认并发提交只接受一次；取消与回答并发时只有一个有效结果；等待期间不调用模型；服务退出后任务可重新领取；新版本发布或 Provider 切换不改变旧任务快照；无权限和查询失败不被描述为成功；没有完整 usage 时不产生确定零费用；技能内容不能突破资源、工具或文件边界。

恢复和并发验证需包含强制终止 Worker、checkpoint 与应用状态提交之间退出、SSE 断线和租约过期的场景。费用核验区分重复入库与实际重复请求：前者去重，后者分别计量。

## 已确认取舍与实施检查

以下方案已确定。适配器兼容性、具体容量上限和保留时间在实施阶段验证或配置，并纳入对应验收记录；架构定稿不代表这些检查已经完成。

| 事项 | 确定方案 | 实施要求 |
| --- | --- | --- |
| 最小流程范围 | 四类节点先落地，模型节点后续扩展 | 按该范围实现协议、提示词与校验器 |
| 应用存储与 checkpoint | 保留 MySQL，先验证社区适配器 | 锁定兼容版本，完成重启恢复验证；不满足要求时按组件选择章节评估调整 |
| 首版账号入驻 | 管理台创建普通用户 | 实现账号初始化与后台创建，不开放公开注册 |
| 演示数据权限 | 显式提供测试用户到客户范围的映射 | 初始化授权样例，完成跨用户越权验收 |
| 包文件限制 | 限定文本类型、文件数、单文件与总包大小 | 在配置与测试用例中固定具体上限，验证超限拒绝 |
| 版本废弃 | 停止新安装，保留安装副本与历史记录 | 验证废弃不破坏历史运行；因安全原因强制停用作为单独扩展处理 |
| 查询结果与运行保留 | 分别配置保留时间、删除规则与事件窗口 | 落实清理与备份规则，保持运行记录和所引用修订的一致性 |
| 配额 | 首版记录用量与费用，不引入硬性配额、支付和充值 | 硬性限额作为后续扩展，另定并发预占与结算规则 |

## 资料索引

- [项目 PRD](./PRD.md)、[MySQL 环境](./mysql.md)、[Northwind 数据说明](./northwind.md)。
- [LangChain Agent 循环](https://docs.langchain.com/oss/python/langchain/agents)、[LangGraph 持久化](https://docs.langchain.com/oss/python/langgraph/persistence)、[中断](https://docs.langchain.com/oss/python/langgraph/interrupts)、[数据库持久化示例](https://docs.langchain.com/oss/python/langgraph/add-memory)。
- [MySQL checkpoint 社区实现](https://github.com/tjni/langgraph-checkpoint-mysql)。
- [Agent Skills 规范](https://agentskills.io/specification)。
- [DB2Rest 配置](https://db2rest.com/docs/configuration-parameters)、[DB2Rest 仓库](https://github.com/9tigerio/db2rest)。
- [DeepSeek 工具调用](https://api-docs.deepseek.com/guides/tool_calls/)。
- [Dify](https://github.com/langgenius/dify)、[NovAI](https://github.com/honlnk/NovAI)、[FastGPT](https://github.com/labring/FastGPT)。

外部资料查阅日期：2026-11-01。
