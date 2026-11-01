/**
 * 首版公共契约类型。
 *
 * 字段与 docs/contracts/tools.md、docs/contracts/runtime.md、docs/contracts/workflow.md
 * 保持一致；后端 OpenAPI 导出后再对齐细节。不要在两个前端各自重新定义互相矛盾的字段。
 */

/** 六种运行状态；终态不可恢复。 */
export type RunStatus =
  | 'queued'
  | 'running'
  | 'waiting_user'
  | 'succeeded'
  | 'failed'
  | 'cancelled'

/** 运行模式：试运行与正式运行共用同一执行逻辑。 */
export type RunMode = 'formal' | 'trial'

/** ask_user 的交互类型。 */
export type AskUserKind = 'information' | 'selection' | 'confirmation'

/** 统一错误信封。 */
export interface ApiErrorEnvelope {
  error: {
    code: string
    message: string
    /** 可选的问题定位：节点 ID、配置路径或字段名。 */
    detail?: string
    /** 服务端用于追踪的请求标识。 */
    request_id?: string
  }
}

/** 统一事件信封（SSE 与游标重放共用）。 */
export interface EventEnvelope {
  event_id: string
  /** 任务内单调递增序号；重连按此游标补发。 */
  sequence: number
  task_id: string
  run_id?: string
  type: EventType
  occurred_at: string
  payload: EventPayload
}

export type EventType =
  | 'message_delta'
  | 'message_completed'
  | 'tool_started'
  | 'tool_completed'
  | 'run_started'
  | 'run_step_updated'
  | 'user_question'
  | 'user_question_resolved'
  | 'run_finished'
  | 'task_finished'
  | 'error'

export type EventPayload =
  | { kind: 'message_delta'; text: string }
  | { kind: 'message_completed'; message_id: string }
  | { kind: 'tool'; tool_name: string; input_summary: string; result_summary?: string; status: 'ok' | 'failed' }
  | { kind: 'user_question'; question_id: string }
  | { kind: 'run'; status: RunStatus }
  | { kind: 'error'; code: string; message: string }

/** 用户问题（ask_user 产物）。 */
export interface UserQuestion {
  question_id: string
  task_id: string
  run_id?: string
  node_id?: string
  kind: AskUserKind
  question: string
  /** 选项，selection 必填。 */
  options?: Array<{ value: string; label: string }>
  /** 答案规范，服务端校验提交内容。 */
  response_schema: Record<string, unknown>
  /** 动作确认时展示的具体动作与参数。 */
  action?: { name: string; params: Record<string, unknown> }
  status: 'open' | 'answered' | 'cancelled' | 'invalidated'
}

/** query_database 结构化查询参数（项目侧接口，非 DB2Rest 原生格式）。 */
export interface QueryDatabaseInput {
  datasource: string
  resource: string
  fields?: string[]
  filters?: Array<{ field: string; op: FilterOperator; value: unknown }>
  order_by?: string
  order_dir?: 'asc' | 'desc'
  limit?: number
  offset?: number
}

export type FilterOperator =
  | 'eq'
  | 'ne'
  | 'gt'
  | 'gte'
  | 'lt'
  | 'lte'
  | 'in'
  | 'like'
  | 'is_null'
  | 'is_not_null'

/** query_database 结果。 */
export interface QueryDatabaseResult {
  /** ok 表示有结果，empty 表示空结果；两者都不是失败。 */
  status: 'ok' | 'empty'
  data: Array<Record<string, unknown>>
  page: {
    limit: number
    offset: number
    /** 结果被截断时为 true。 */
    truncated: boolean
    total_available?: number
  }
}

/** 幂等键：同一键的重复提交只产生一次效果。 */
export interface IdempotencyKey {
  /** 工具调用幂等键：父任务 + tool_call_id。 */
  tool_call_key?: string
  /** 请求幂等键。 */
  request_key?: string
}

export type ApiClientConfig = {
  baseUrl: string
  fetchImpl?: typeof fetch
}

/** 首版八个 Agent 工具名。 */
export const TOOL_NAMES = [
  'query_database',
  'ask_user',
  'manage_workflows',
  'validate_workflow',
  'run_workflow',
  'browse_skill_repository',
  'install_skill',
  'upload_skill',
] as const

export type ToolName = (typeof TOOL_NAMES)[number]

/** 流程协议首版支持的四类节点。 */
export type WorkflowNodeType = 'tool' | 'condition' | 'ask_user' | 'output'

export const WORKFLOW_SCHEMA_VERSION = '1.0'

/** workflow.json 受限值引用。 */
export interface WorkflowRef {
  ref: string
}

export interface WorkflowLiteral<T = unknown> {
  literal: T
}

export type WorkflowValue = WorkflowRef | WorkflowLiteral | string | number | boolean | null
