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

/**
 * ask_user 的交互类型。契约文档值为 information/selection/confirmation
 * （docs/contracts/runtime.md §4）；当前后端（P02 最小流程与 P05 对话执行器）
 * 实际写入 choice（带选项）/text（自由输入），前端两种拼写都识别。
 */
export type AskUserKind =
  | 'information'
  | 'selection'
  | 'confirmation'
  | 'choice'
  | 'text'

/** 统一错误信封。 */
export interface ApiErrorEnvelope {
  error: {
    code: string
    message: string
    /** 可选的问题定位：节点 ID、配置路径或字段名。 */
    detail?: string
    /** 服务端用于追踪的请求标识。 */
    request_id?: string
    /** F5/问题 8：程序校验失败的结构化问题数组（与独立校验同构）。 */
    issues?: SkillValidationIssue[]
  }
}

/**
 * 统一事件信封（SSE 与游标重放共用；docs/contracts/runtime.md）。
 *
 * 对话运行（task_id = run_id）按 run 维度发布：sequence 为运行内单调序号，
 * 即重连游标（Last-Event-ID）。payload 具体字段按 type 解释，见下方
 * 各 payload 接口；后端保证“先落库再发布”，流上事件都已持久化。
 */
export interface EventEnvelope {
  event_id: string
  /** 运行内单调递增序号；重连按此游标补发。 */
  sequence: number
  task_id: string
  run_id: string
  type: EventType
  occurred_at: string
  payload: Record<string, unknown>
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
  /** P07-03 技能成果：create/save_draft/save_revision 成功（对话任务事件）。 */
  | 'skill_updated'
  /** P07-03 校验结果：validate_workflow 出结果（对话任务事件）。 */
  | 'skill_validated'

/** run_finished payload：运行收敛的终态。 */
export interface RunFinishedPayload {
  status: 'succeeded' | 'cancelled' | 'failed'
}

/**
 * 问题答案的受限 JSON 值（F4/问题 22）：字符串/整数/浮点/布尔/数组/对象，
 * 服务端按问题声明重校验并保持原始类型（"12" 不再隐式转 12）。
 */
export type JsonAnswerValue =
  | string
  | number
  | boolean
  | JsonAnswerValue[]
  | { [key: string]: JsonAnswerValue }

/** 选项的值/文案对（F4/问题 1）：界面显示文案，提交内部值。 */
export interface QuestionOptionItem {
  value: string
  label: string
}

/** 确认动作的安全摘要（F4/R-01）：content_hash 绑定动作名与参数。 */
export interface QuestionAction {
  name: string
  params: Record<string, unknown>
  /** 64 位十六进制 SHA-256。 */
  content_hash: string
}

/** 问题响应规范：type 决定前端控件（string/integer/number/boolean/object/array）。 */
export interface QuestionResponseSchema {
  type: 'string' | 'integer' | 'number' | 'boolean' | 'object' | 'array'
  enum?: string[]
  [key: string]: unknown
}

/** user_question payload：问题详情（与快照 open_questions 同源）。 */
export interface UserQuestionEventPayload {
  question_id: string
  node_id?: string | null
  question: string
  kind?: AskUserKind
  options?: { choices?: string[]; items?: QuestionOptionItem[] } | null
  action?: QuestionAction | null
}

/** error payload。 */
export interface ErrorEventPayload {
  code: string
  message?: string
}

/** skill_updated payload：对话内技能产生/更新（P07-03 成果入口）。 */
export interface SkillUpdatedEventPayload {
  action: 'create' | 'save_draft' | 'save_revision'
  skill_id: string
  name: string
  /** create/save_revision 带新修订；save_draft（纯草稿）无此键。 */
  revision_id?: string
  revision_no?: number
}

/** 校验问题（与统一校验器 ValidationIssue 同构；P07-02/03）。 */
export interface SkillValidationIssue {
  code: string
  node_id?: string | null
  config_path: string
  reason: string
  fix_hint?: string
}

/** skill_validated payload：validate_workflow 的纯校验结果。 */
export interface SkillValidatedEventPayload {
  valid: boolean
  issues: SkillValidationIssue[]
  truncated?: boolean
}

/** 服务端在以下事件后收线（waiting_user/终态且排空）：客户端主动关闭免重连。 */
export const CLOSING_EVENT_TYPES: readonly EventType[] = [
  'run_finished',
  'error',
  'task_finished',
]

/**
 * 用户问题（ask_user 产物；user_questions 表视图）。
 *
 * question_id 稳定幂等（运行 + 节点 + 序号）；同一答案并发只接受一次；
 * 冲突答案返回冲突；取消后问题失效。
 */
export interface UserQuestion {
  question_id: string
  run_id: string
  node_id?: string | null
  kind: AskUserKind
  question: string
  /** selection 时的选项：items（值/文案对）优先，choices（纯字符串）为旧数据回退。 */
  options?: { choices?: string[]; items?: QuestionOptionItem[] } | Record<string, unknown> | null
  /** 答案规范，服务端校验提交内容。 */
  response_schema?: QuestionResponseSchema | Record<string, unknown> | null
  /** confirmation 的动作摘要；历史问题缺快照为 null（只读，禁止执行确认）。 */
  action?: QuestionAction | null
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
    /** 截断且计数成功时是精确整数；未截断或计数失败保持未知（null）。 */
    total_available: number | null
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

// ---- 技能读取视图（P07-03；GET /api/user/skills*，与 manage_workflows 同一服务） ----

/** 本人技能清单行。 */
export interface SkillListItem {
  skill_id: string
  name: string
  status: 'enabled' | 'disabled'
  has_draft: boolean
  current_revision_no: number | null
  display_version: string | null
  protocol_version: string | null
  workflow_id: string | null
  content_hash: string | null
  updated_at: string | null
}

/** 技能摘要（元数据 + 文件清单，不含内容）。 */
export interface SkillSummary {
  skill_id: string
  name: string
  status: 'enabled' | 'disabled'
  has_draft: boolean
  revision_id: string
  revision_no: number
  protocol_version: string
  workflow_id: string
  display_version: string | null
  content_hash: string
  total_bytes: number
  created_at: string
  files: Array<{ path: string; bytes: number }>
}

/** 修订历史行（不含文件内容）。 */
export interface SkillRevisionItem {
  revision_id: string
  revision_no: number
  display_version: string | null
  protocol_version: string
  workflow_id: string
  content_hash: string
  file_count: number
  total_bytes: number
  is_current: boolean
  created_at: string | null
}

/** 单个包文件内容（说明 / 原始配置入口）。 */
export interface SkillFileContent {
  path: string
  content: string
}

/** workflow.json 节点定义（流程预览数据源；受限值引用见 WorkflowValue）。 */
export interface WorkflowNode {
  id: string
  type: WorkflowNodeType
  tool?: string
  next?: string
  true?: string
  false?: string
  on_accept?: string
  on_reject?: string
  arguments?: Record<string, unknown>
  test?: Record<string, unknown>
  value?: Record<string, unknown>
  question?: string
}

/** 解析后的 workflow.json。 */
export interface WorkflowDefinition {
  schema_version: string
  id: string
  inputs_schema?: Record<string, unknown>
  dependencies?: Array<{ tool: string; contract_version?: string }>
  entry: string
  nodes: WorkflowNode[]
}

/** 技能运行行（P07-04 执行路径对照；试运行 source=draft）。技能名取自运行
 * 自带快照——技能可能已删除，历史仍可查（P07-08）。 */
export interface SkillRunItem {
  run_id: string
  skill_id: string | null
  skill_name: string | null
  status: string
  mode: 'formal' | 'trial'
  source: 'current_revision' | 'draft' | null
  revision_no: number | null
  executed_path: string[]
  error_code: string | null
  conversation_id: string | null
  created_at: string | null
  finished_at: string | null
}

/** 运行步骤行（节点级状态与摘要；同节点重试多行）。 */
export interface SkillRunStepItem {
  node_id: string
  node_type: string
  status: string
  input_summary: string | null
  output_summary: string | null
  error: { code: string; message?: string; [key: string]: unknown } | null
  started_at: string | null
  finished_at: string | null
}

/** 运行详情（P07-05 试运行结果视图；P07-08 增 open_question）。 */
export interface SkillRunDetail extends SkillRunItem {
  inputs: Record<string, unknown> | null
  output: Record<string, unknown> | null
  error: { code: string; message?: string; [key: string]: unknown } | null
  snapshot: {
    skill_id: string | null
    skill_name: string | null
    source: string | null
    revision_no: number | null
    display_version: string | null
  }
  /** 等待中运行的未决问题（非 waiting_user 为 null）；答案经对话问题端点提交。 */
  open_question: SkillRunOpenQuestion | null
  steps: SkillRunStepItem[]
}

/** waiting_user 时运行详情附带的未决问题（P07-08 等待时返回原问题）。 */
export interface SkillRunOpenQuestion {
  question_id: string
  node_id: string | null
  kind: string
  question: string
  options: { choices?: string[]; items?: QuestionOptionItem[] } | Record<string, unknown> | null
  /** 答案规范（F4：决定控件与提交值类型）。 */
  response_schema?: QuestionResponseSchema | Record<string, unknown> | null
  /** confirmation 的动作摘要；历史问题缺快照为 null（只读，禁止执行确认）。 */
  action?: QuestionAction | null
}

/** 页面发起运行受理结果（202：异步执行）。 */
export interface CreateSkillRunResult {
  run_id: string
  status: string
  mode: 'formal' | 'trial'
  source: 'current_revision' | 'draft' | null
  revision_no: number | null
}

/** 保存草稿为新个人修订的结果（P07-06；必过统一校验，通过即本人可用）。 */
export interface SaveSkillRevisionResult {
  revision_id: string
  revision_no: number
  display_version: string | null
}

/** 改名/启停结果（P07-07 我的技能）。 */
export interface UpdateSkillResult {
  skill_id: string
  name: string
  status: 'enabled' | 'disabled'
}

/** 复制修改结果（P07-07：新技能草稿起步，修订 1 = 复制内容）。 */
export interface CopySkillResult {
  skill_id: string
  name: string
  revision_no: number
}

/** 内容差异的文件行（unified diff 文本，超限截断如实标记）。 */
export interface SkillDiffFile {
  path: string
  change: 'added' | 'removed' | 'modified'
  lines_added: number
  lines_removed: number
  diff: string
  truncated: boolean
}

/** 业务摘要：workflow 结构变化（节点/入口/输入规范/依赖）。 */
export interface SkillDiffSummary {
  available: boolean
  nodes_added: string[]
  nodes_removed: string[]
  nodes_modified: string[]
  entry: { from: string | null; to: string | null } | null
  inputs_added: string[]
  inputs_removed: string[]
  inputs_modified: string[]
  required_added: string[]
  required_removed: string[]
  dependencies_added: string[]
  dependencies_removed: string[]
}

/** 内容版本引用元数据（ref=draft 或修订 ID）。 */
export interface SkillDiffRef {
  ref: string
  revision_no: number | null
  display_version: string | null
  created_at: string | null
}

/** 两个内容版本（draft 或修订）的差异（P07-04 修改标签）。 */
export interface SkillDiff {
  from: SkillDiffRef
  to: SkillDiffRef
  summary: SkillDiffSummary
  files: SkillDiffFile[]
  truncated: boolean
}

/** 共享仓库版本清单行（P08-07/08 浏览与详情共用；仅可见版本）。 */
export interface RepositoryVersionItem {
  version_id: string
  version_no: number
  display_version: string
  status: 'pending' | 'draft' | 'published' | 'deprecated'
  content_hash: string
  file_count: number
  total_bytes: number
  uploaded_by_name: string | null
  created_at: string
}

/** 本人当前生效安装（P08-09 升级入口数据源）；无则 null。 */
export interface RepositoryMyInstallation {
  installation_id: string
  skill_id: string
  version_id: string
  content_hash: string
}

/** 共享技能列表行 / 详情（P08-07）：他人只见已发布版本，无已发布版本
 * 的技能整体不可见（403），不存在 404。 */
export interface RepositorySkillView {
  repository_skill_id: string
  name: string
  summary: string | null
  author_name: string | null
  /** 是否本人创建（F4：「我的技能」续传目标筛选）。 */
  is_mine: boolean
  recommended_version_id: string | null
  published_count: number
  latest_published: number | null
  versions: RepositoryVersionItem[]
  my_installation: RepositoryMyInstallation | null
}

/** 共享版本详情（P08-07）：输入 Schema、依赖、示例与文件清单——安装前
 * 兼容检查的数据源。 */
export interface RepositoryVersionDetail extends RepositoryVersionItem {
  repository_skill_id: string
  repository_skill_name: string
  is_recommended: boolean
  inputs_schema: Record<string, unknown> | null
  dependencies: Array<{ tool: string; contract_version: string }>
  examples: Array<Record<string, unknown>> | null
  nodes: Array<{ id: string | null; type: string | null }>
  files: Array<{ path: string; bytes: number }>
}

/** 指定版本下载（P08-08）：允许文件全集 + 内容哈希（完整性核对）。 */
export interface RepositoryVersionDownload {
  repository_skill_id: string
  repository_skill_name: string
  version_id: string
  version_no: number
  display_version: string
  content_hash: string
  files: Record<string, string>
}

/** 兼容检查问题行（P08-08：以当前工具契约重校验）。 */
export interface RepositoryCompatIssue {
  code: string
  node_id: string | null
  config_path: string | null
  reason: string
}

/** 安装前兼容检查报告（P08-08）。 */
export interface RepositoryCompatibilityReport {
  version_id: string
  compatible: boolean
  issues: RepositoryCompatIssue[]
  dependencies: Array<{ tool: string; contract_version: string }>
  protocol_version: string
}

/** 安装结果（P08-08）：副本即个人技能（修订 1 + 同内容草稿），来源指针
 * 与内容哈希可追踪；同名自动「共享副本」后缀。 */
export interface RepositoryInstallResult {
  skill_id: string
  name: string
  revision_no: number
  installation_id: string
  repository_skill_id: string
  version_id: string
  version_no: number
  content_hash: string
}

/** 升级结果（P08-09）：同一份副本追加新修订并移动当前指针；旧运行用
 * 自带快照不受影响；旧安装事实行标 superseded（历史可查）。 */
export interface RepositoryUpgradeResult extends RepositoryInstallResult {
  previous_version_id: string
  previous_content_hash: string
}

// ================================================================ P09 管理端契约

/** 管理端 Provider 配置修订（公开字段；Key 只见指纹，绝不回传明文/密文）。 */
export interface AdminProviderRevision {
  revision_id: string
  revision_no: number
  base_url: string
  model: string
  timeout_ms: number
  max_retries: number
  has_api_key: boolean
  key_fingerprint: string | null
  note: string | null
  created_by: string | null
  created_at: string | null
}

/** 管理端价格修订（不可变；金额为字符串保精度，NULL = 该计价模式下不适用）。 */
export interface AdminPriceRevision {
  price_revision_id: string
  revision_no: number
  model: string
  currency: string
  unit_tokens: number
  input_mode: 'uniform' | 'cache_split'
  input_price: string | null
  output_price: string | null
  cache_hit_price: string | null
  cache_miss_price: string | null
  note: string | null
  created_by: string | null
  created_at: string | null
}

/** 管理端 Provider 行：全部修订随行（修订列表即审计链）。 */
export interface AdminProviderView {
  provider_id: string
  name: string
  kind: string
  config_revisions: AdminProviderRevision[]
  price_revisions: AdminPriceRevision[]
}

/** 当前生效指针（单行）：切换只影响之后启动的新任务。 */
export interface AdminCurrentSelection {
  provider_id: string
  provider_name: string
  provider_revision: AdminProviderRevision
  price_revision: AdminPriceRevision
}

/** 管理端用户行（P03-04/05 视图；customer_ids 即授权范围）。 */
export interface AdminUserView {
  user_id: string
  username: string
  display_name: string | null
  role: 'user' | 'admin'
  status: 'active' | 'disabled'
  must_reset_password: boolean
  customer_ids: number[]
}

/** 管理端用量行（P04-08，P09-04 补当时价格快照）：金额 final 为 NULL = 待确定，绝不显示确定零。 */
export interface AdminModelCallView {
  call_id: string
  attempt_no: number
  purpose: string
  is_system: boolean
  user_id: string | null
  username: string | null
  provider_id: string
  provider_name: string | null
  provider_revision_no: number
  model: string
  responded_model: string | null
  status: string
  error_code: string | null
  task_ref: string | null
  step_ref: string | null
  usage: {
    input_tokens: number | null
    output_tokens: number | null
    total_tokens: number | null
    cache_hit_tokens: number | null
    cache_miss_tokens: number | null
    complete: boolean
    issues: string | null
  }
  amount: {
    currency: string | null
    final: string | null
    known: string | null
    issues: string | null
  }
  /** 当时价格快照（调用落库时钉住的单价）；未计价行 currency/单价全 NULL */
  price: {
    revision_id: string | null
    currency: string | null
    unit_tokens: number | null
    input_mode: string | null
    input_price: string | null
    cache_hit_price: string | null
    cache_miss_price: string | null
    output_price: string | null
  }
  started_at: string | null
  finished_at: string | null
  first_chunk_latency_ms: number | null
  created_at: string | null
}

/** 按币种汇总：final 为 NULL = 存在不完整计费（待确定），known 保留可计部分。 */
export interface AdminUsageSummaryItem {
  count: number
  incomplete: number
  final: string | null
  known: string | null
}

/** 管理端版本行（P08-06）：含未发布/废弃版本、流转记录与筛查标记。 */
export interface AdminRepositoryVersionItem {
  version_id: string
  version_no: number
  display_version: string | null
  status: 'draft' | 'pending' | 'published' | 'deprecated'
  status_note: string | null
  /** 处理记录（P09-05）：逐条流转（时间/目标状态/原因），与 status_note 同源 */
  status_history: Array<{ at: string | null; to_status: string | null; note: string }>
  content_hash: string
  protocol_version: string
  workflow_id: string
  file_count: number
  total_bytes: number
  uploaded_by: string
  uploaded_by_name: string | null
  scan_flags: Array<{ path: string; kind: string; excerpt: string }>
  created_at: string
}

/** 管理端共享技能行：全部版本随行（校验/发布/废弃/推荐的数据源）。 */
export interface AdminRepositorySkillView {
  repository_skill_id: string
  name: string
  summary: string | null
  created_by: string
  created_by_name: string | null
  recommended_version_id: string | null
  created_at: string
  versions: AdminRepositoryVersionItem[]
}

/** 管理端版本详情：元数据 + 推荐标记 + 文件清单（校验视图数据源）。 */
export interface AdminRepositoryVersionDetail extends AdminRepositoryVersionItem {
  repository_skill_id: string
  repository_skill_name: string
  is_recommended: boolean
  files: Array<{ path: string; bytes: number }>
}

/**
 * 管理操作审计行（P09-07）：Provider 维护/切换、账号操作、仓库状态变更
 * 与推荐指针——成功与业务失败同样落行。detail 只含必要事实，绝无口令/密钥。
 */
export interface AdminAuditLogItem {
  log_id: string
  created_at: string | null
  actor_user_id: string | null
  actor_username: string
  /** provider.create / provider.switch / user.status / repository.version_status 等 */
  action: string
  /** provider / user / repository_skill / repository_version */
  target_type: string
  target_id: string
  target_label: string | null
  ok: boolean
  /** 失败代码（AppError.code，如 conflict/validation_failed）；成功为 null */
  error_code: string | null
  detail: Record<string, unknown> | null
}

/** 连接测试响应：双项结果 + 被测修订（仅公共字段）+ 归属与计量行数。 */
export interface AdminConnectionTestResult {
  revision: AdminProviderRevision
  result: {
    ok: boolean
    basic: { ok: boolean; latency_ms?: number; error_code?: string; usage_reported?: boolean }
    tool_call: {
      ok: boolean
      function_name?: string
      tool_choice_mode?: string
      error_code?: string
    }
  }
  tested_at: string
  attribution: string
  recorded_calls: number
}
