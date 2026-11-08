/** 首版端点封装：与后端 API 路由一一对应。 */
import { ApiClient } from './client'
import type { ApiError } from './client'
import { CLOSING_EVENT_TYPES } from './contracts'
import type {
  AdminAuditLogItem,
  AdminConnectionTestResult,
  AdminCurrentSelection,
  AdminModelCallView,
  AdminPriceRevision,
  AdminProviderRevision,
  AdminProviderView,
  AdminRepositorySkillView,
  AdminRepositoryVersionDetail,
  AdminUserView,
  AdminUsageSummaryItem,
  CreateSkillRunResult,
  EventEnvelope,
  EventType,
  JsonAnswerValue,
  QueryDatabaseInput,
  QueryDatabaseResult,
  RepositoryCompatibilityReport,
  RepositoryInstallResult,
  RepositorySkillView,
  RepositoryUpgradeResult,
  RepositoryVersionDetail,
  RepositoryVersionDownload,
  RunStatus,
  SaveSkillRevisionResult,
  SkillDiff,
  CopySkillResult,
  UpdateSkillResult,
  SkillFileContent,
  SkillListItem,
  SkillRevisionItem,
  SkillRunDetail,
  SkillRunItem,
  SkillSummary,
  UserQuestion,
  WorkflowDefinition,
} from './contracts'

/** 流上可能出现的具名事件类型（与 docs/contracts/runtime.md 事件集一致）。 */
export const EVENT_LISTENER_TYPES: readonly EventType[] = [
  'message_delta',
  'message_completed',
  'tool_started',
  'tool_completed',
  'run_started',
  'run_step_updated',
  'user_question',
  'user_question_resolved',
  'run_finished',
  'task_finished',
  'error',
  'skill_updated',
  'skill_validated',
]

/**
 * 事件流句柄：close 释放连接与自建重连定时器（EventSource 在代理返回
 * 非 200/非 text/event-stream 时按规范永久放弃重连，故重连由封装自管）。
 */
export interface EventStreamHandle {
  close: () => void
}

/** 自建重连间隔：与服务端 SSE retry 提示一致。 */
const RECONNECT_MILLIS = 3000

/**
 * 帧静默阈值（P10-02/A18）：服务端每 15s 下发具名心跳帧，正常流最迟
 * 15s 有帧可读。超过阈值一帧未到即判定连接半开死亡（代理/网关吞掉
 * 断连时浏览器 onerror 永不触发，实测页面停在"执行中"直到手动刷新），
 * 主动关闭并走自建重连。15s 心跳 + 10s 余量。
 */
const STALE_FRAME_MILLIS = 25_000
const WATCHDOG_TICK_MILLIS = 3_000

export interface SessionView {
  session_id: string
  user_id: string
  kind: 'user' | 'admin'
  expires_at: string
}

/** P03 实测认证端点（/api/auth/*、/api/user/me、/api/admin/me）。 */
export type SessionPurpose = 'user' | 'admin'

export interface LoginResult {
  token: string
  user_id: string
  username: string
  role: string
  must_reset_password: boolean
  expires_at: string
}

export interface MeView {
  user_id: string
  username: string
  display_name?: string | null
  role: string
  must_reset_password: boolean
}

export class AuthApi {
  constructor(private readonly api: ApiClient) {}

  /** 登录：服务端按用途下发 HttpOnly Cookie（浏览器端忽略返回体中的 token）。 */
  login(username: string, password: string, purpose: SessionPurpose): Promise<LoginResult> {
    return this.api.post('/api/auth/login', { username, password, purpose })
  }

  logout(): Promise<{ revoked: boolean }> {
    return this.api.post('/api/auth/logout', {})
  }

  /** 会话自识别（不区分用途）；用途正确的恢复请用 userMe/adminMe。 */
  me(): Promise<MeView> {
    return this.api.get('/api/auth/me')
  }

  userMe(): Promise<MeView> {
    return this.api.get('/api/user/me')
  }

  adminMe(): Promise<MeView> {
    return this.api.get('/api/admin/me')
  }

  /** 本人改密：当前会话保留、其余会话撤销；must_reset_password 随之清除。 */
  changePassword(oldPassword: string, newPassword: string): Promise<{ changed: boolean }> {
    return this.api.post('/api/auth/password', { old_password: oldPassword, new_password: newPassword })
  }
}

export interface LoginRequest {
  username: string
  password: string
}

/** 会话列表项（GET /api/user/conversations）。 */
export interface ConversationListItem {
  conversation_id: string
  title: string | null
  updated_at: string | null
  /** 当前活动运行（queued/running/waiting_user）摘要；无则为 null。 */
  active_run: { run_id: string; status: RunStatus } | null
  pending_question_count: number
}

/** 会话消息（仅 user/assistant；过程细节在运行事件中）。 */
export interface ConversationMessageView {
  id: string
  role: 'user' | 'assistant'
  content: string
  run_id: string | null
  created_at: string | null
}

/** 运行摘要（GET /api/user/runs/{id} 与快照 active_run 共用）。 */
export interface RunSummaryView {
  run_id: string
  conversation_id: string
  kind: string
  status: RunStatus
  error: { code: string; message?: string; [key: string]: unknown } | null
  output: Record<string, unknown> | null
  created_at: string | null
  finished_at: string | null
}

/** 快照（GET /api/user/conversations/{id}）：刷新/重连的恢复基线。 */
export interface ConversationSnapshot {
  conversation_id: string
  title: string | null
  updated_at: string | null
  messages: ConversationMessageView[]
  /** 活动运行（含事件游标）；无活动运行时后续事件经它接续。 */
  active_run: (RunSummaryView & { last_sequence: number }) | null
  open_questions: UserQuestion[]
}

/** 事件游标页（GET /api/user/runs/{id}/events）。 */
export interface RunEventsPage {
  run: RunSummaryView
  events: EventEnvelope[]
  last_sequence: number
  has_more: boolean
}

export class UserApi {
  constructor(private readonly api: ApiClient) {}

  // 会话与消息（P05-03/04：写路径经幂等任务串行；读取以快照为基线）
  listConversations(): Promise<ConversationListItem[]> {
    return this.api.get('/api/user/conversations')
  }

  createConversation(title?: string): Promise<{ conversation_id: string; title: string | null }> {
    return this.api.post('/api/user/conversations', title === undefined ? {} : { title })
  }

  conversationSnapshot(conversationId: string): Promise<ConversationSnapshot> {
    return this.api.get(`/api/user/conversations/${conversationId}`)
  }

  /** 提交一轮对话；进行中（queued/running/waiting_user）提交下一轮 → 409 conversation_busy。 */
  submitMessage(conversationId: string, content: string, options?: { idempotencyKey?: string }): Promise<{ run_id: string; status: RunStatus }> {
    return this.api.post(
      `/api/user/conversations/${conversationId}/messages`,
      { content },
      { idempotencyKey: options?.idempotencyKey },
    )
  }

  /** 答案只能经此端点提交（F4：受限 JSON 值保持类型）；重复同答案 → duplicate，冲突答案 → 409。 */
  submitAnswer(conversationId: string, questionId: string, answer: JsonAnswerValue): Promise<{ status: 'accepted' | 'duplicate'; question_id: string; job_id?: string }> {
    return this.api.post(`/api/user/conversations/${conversationId}/questions/${questionId}/answers`, { answer })
  }

  /**
   * 停止当前任务（P05-07）：queued/waiting_user 即时终态取消，
   * running 返回 stopping（节点边界收敛 cancelled）；取消传播未终态子运行。
   * 无进行中任务或终态 → 400 stop_rejected。
   */
  stopConversation(conversationId: string): Promise<{
    conversation_id: string
    run_id: string
    status: 'cancelled' | 'stopping'
    child_runs: Record<string, string>
  }> {
    return this.api.post(`/api/user/conversations/${conversationId}/stop`, {})
  }

  // 运行与事件
  getRun(runId: string): Promise<RunSummaryView> {
    return this.api.get(`/api/user/runs/${runId}`)
  }

  runEvents(runId: string, after = 0, limit = 500): Promise<RunEventsPage> {
    return this.api.get(`/api/user/runs/${runId}/events`, { after, limit })
  }

  // 技能读取（P07-03/04：对话成果展示只读面；写路径走对话工具，页面在 P07-07）
  listSkills(): Promise<{ skills: SkillListItem[] }> {
    return this.api.get('/api/user/skills')
  }

  /**
   * 技能运行详情（不经过技能路径；P07-08 运行记录页）：与 getRun 同一 URL，
   * 技能运行分支返回输入/输出/步骤明细与等待中的原问题；技能可能已删除，
   * 详情依赖运行自带快照。
   */
  skillRunDetailGlobal(runId: string): Promise<SkillRunDetail> {
    return this.api.get(`/api/user/runs/${runId}`)
  }

  /** 本人全部技能运行（跨技能聚合，新在前；P07-08 运行记录列表）。 */
  myRuns(limit = 20): Promise<{ runs: SkillRunItem[] }> {
    return this.api.get('/api/user/runs', { limit })
  }

  /**
   * 运行级取消（R3.6 运行记录页）：与对话停止同一取消语义——待确认/等待
   * 即时终态取消，running 返回 stopping（节点边界收敛）；确认、拒绝走答案
   * 端点，三者语义分离。终态 → 400 stop_rejected，他人运行 404。
   */
  stopRun(runId: string): Promise<{
    run_id: string
    status: 'cancelled' | 'stopping'
    child_runs: Record<string, string>
  }> {
    return this.api.post(`/api/user/runs/${runId}/stop`, {})
  }

  /** 技能摘要；revision_id 缺省为当前修订。 */
  skillSummary(skillId: string, revisionId?: string): Promise<SkillSummary> {
    const query = revisionId === undefined ? '' : `?revision_id=${encodeURIComponent(revisionId)}`
    return this.api.get(`/api/user/skills/${skillId}${query}`)
  }

  skillRevisions(skillId: string): Promise<{ revisions: SkillRevisionItem[] }> {
    return this.api.get(`/api/user/skills/${skillId}/revisions`)
  }

  /** 解析后的 workflow.json（流程预览数据源）；source='draft' 读草稿快照。 */
  skillWorkflow(skillId: string, revisionId?: string, source?: 'draft'): Promise<{ workflow: WorkflowDefinition }> {
    const parts: string[] = []
    if (revisionId !== undefined) parts.push(`revision_id=${encodeURIComponent(revisionId)}`)
    if (source !== undefined) parts.push(`source=${source}`)
    const query = parts.length > 0 ? `?${parts.join('&')}` : ''
    return this.api.get(`/api/user/skills/${skillId}/workflow${query}`)
  }

  /** 单个包文件（SKILL.md 说明 / workflow.json 原始配置等）；source='draft' 读草稿。 */
  skillFile(skillId: string, path: string, revisionId?: string, source?: 'draft'): Promise<SkillFileContent> {
    const parts: string[] = []
    if (revisionId !== undefined) parts.push(`revision_id=${encodeURIComponent(revisionId)}`)
    if (source !== undefined) parts.push(`source=${source}`)
    const suffix = parts.length > 0 ? `?${parts.join('&')}` : ''
    return this.api.get(`/api/user/skills/${skillId}/files/${encodeURIComponent(path)}${suffix}`)
  }

  /** 本人该技能的运行列表（新在前；P07-04 执行路径对照）。 */
  skillRuns(skillId: string, limit = 20): Promise<{ runs: SkillRunItem[] }> {
    return this.api.get(`/api/user/skills/${skillId}/runs`, { limit })
  }

  /**
   * 保存草稿为新个人修订（P07-06）：与对话 save_revision 工具同一服务，
   * 必过统一校验——未通过 400（问题清单在 message），草稿保持原样。
   */
  saveSkillRevision(skillId: string, displayVersion?: string): Promise<SaveSkillRevisionResult> {
    return this.api.post(`/api/user/skills/${skillId}/revisions`, {
      ...(displayVersion !== undefined ? { display_version: displayVersion } : {}),
    })
  }

  /** 改名/启停（P07-07 我的技能；启停只影响新运行，历史运行不受影响）。 */
  updateSkill(skillId: string, patch: { name?: string; status?: 'enabled' | 'disabled' }): Promise<UpdateSkillResult> {
    return this.api.patch(`/api/user/skills/${skillId}`, patch)
  }

  /** 删除本人技能（P07-07；级联修订/文件/草稿，历史运行用自身快照）。 */
  deleteSkill(skillId: string): Promise<{ deleted: boolean }> {
    return this.api.delete(`/api/user/skills/${skillId}`)
  }

  /**
   * 复制修改（P07-07）：当前修订文件集复制为本人新技能（草稿起步），
   * 新名缺省「原名 副本」；同名冲突 409。
   */
  copySkill(skillId: string, name?: string): Promise<CopySkillResult> {
    return this.api.post(`/api/user/skills/${skillId}/copy`, {
      ...(name !== undefined ? { name } : {}),
    })
  }

  /** 运行详情（P07-05 试运行结果：输入/输出/错误 + 步骤明细）。 */
  skillRunDetail(skillId: string, runId: string): Promise<SkillRunDetail> {
    return this.api.get(`/api/user/skills/${skillId}/runs/${runId}`)
  }

  // 共享仓库（P08-07 浏览；P08-08 下载/兼容检查/安装——与页面、对话工具同源）
  /** 仓库搜索（名称/简介）；只列对本人有可见版本的技能。 */
  browseRepositorySkills(q?: string): Promise<{ skills: RepositorySkillView[] }> {
    return this.api.get('/api/user/repository/skills', q === undefined ? undefined : { q })
  }

  repositorySkillDetail(skillId: string): Promise<RepositorySkillView> {
    return this.api.get(`/api/user/repository/skills/${skillId}`)
  }

  /** 版本详情：输入 Schema/依赖/示例/文件清单（兼容检查数据源）。 */
  repositoryVersionDetail(versionId: string): Promise<RepositoryVersionDetail> {
    return this.api.get(`/api/user/repository/versions/${versionId}`)
  }

  /** 指定版本下载：文件全集 + 内容哈希（完整性核对）。 */
  repositoryVersionDownload(versionId: string): Promise<RepositoryVersionDownload> {
    return this.api.get(`/api/user/repository/versions/${versionId}/download`)
  }

  /** 安装前兼容检查：以当前工具契约重校验（上传通过≠今天仍兼容）。 */
  repositoryVersionCompatibility(versionId: string): Promise<RepositoryCompatibilityReport> {
    return this.api.get(`/api/user/repository/versions/${versionId}/compatibility`)
  }

  /**
   * 安装已发布版本为个人副本（修订 1 + 同内容草稿，同「复制修改」语义）。
   * 同版本重复 409；已装其它版本 409 指引走升级（P08-09）；安装不增权限。
   */
  installRepositoryVersion(versionId: string): Promise<RepositoryInstallResult> {
    return this.api.post(`/api/user/repository/versions/${versionId}/install`, {})
  }

  /**
   * 升级已有安装到目标已发布版本（P08-09）：同一份副本追加新修订——旧运行
   * 和等待中的问题用自带快照不受影响，新运行用新修订；可来回切换版本；
   * 废弃版本阻止升级；安装历史追加可查。
   */
  upgradeRepositoryVersion(versionId: string): Promise<RepositoryUpgradeResult> {
    return this.api.post(`/api/user/repository/versions/${versionId}/upgrade`, {})
  }

  /**
   * 上传本人选定修订为共享版本（F4/问题 19）：页面直传的确认按钮即用户
   * 真实意图（confirm_share=true 由用户点击产生）；新建共享技能给 name
   * （全局唯一），续传给 repository_skill_id（仅该共享技能作者）。版本
   * 插入即 pending，发布由管理员流转。
   */
  uploadToRepository(body: {
    skill_id: string
    revision_id: string
    display_version: string
    name?: string
    repository_skill_id?: string
    summary?: string
  }): Promise<{
    repository_skill_id: string
    repository_skill_name: string
    version_id: string
    version_no: number
    display_version: string
    status: string
    content_hash: string
    source_revision_id: string
  }> {
    return this.api.post('/api/user/repository/upload', {
      ...body,
      confirm_share: true, // 页面确认按钮即用户真实共享意图
    })
  }

  /**
   * 页面发起运行（P07-05 试运行入口）：与对话 run_workflow 同一执行服务；
   * trial 有草稿固定草稿快照（不改已保存修订）。含 ask_user 节点的流程
   * 422 拒绝（无回答通道，请在对话中运行）。
   */
  createSkillRun(
    skillId: string,
    inputs: Record<string, unknown>,
    mode: 'formal' | 'trial' = 'trial',
  ): Promise<CreateSkillRunResult> {
    return this.api.post(`/api/user/skills/${skillId}/runs`, { inputs, mode })
  }

  /**
   * 内容差异（P07-04 修改标签）：业务摘要 + 文件差异。from/to 取 'draft'
   * 或修订 ID；缺省为制作中视角（有草稿：当前修订→草稿；无草稿：前一修订→当前修订）。
   */
  skillDiff(skillId: string, fromRef?: string, toRef?: string): Promise<SkillDiff> {
    const params: Record<string, string> = {}
    if (fromRef !== undefined) params.from = fromRef
    if (toRef !== undefined) params.to = toRef
    return this.api.get(`/api/user/skills/${skillId}/diff`, params)
  }

  /**
   * 运行事件流（SSE）：先按 after 补发再跟随。
   *
   * 事件为具名 event（type 即事件名），需按类型 addEventListener；
   * 浏览器断线自动重连并携带 Last-Event-ID（服务端按 sequence 续发）。
   * 服务端在 waiting_user/终态且排空后收线——收到 user_question 或收线事件
   * （run_finished/error/task_finished）后应主动 close()，避免无谓重连。
   *
   * onDisconnect：未收线时的连接中断（自动重连中）；重连成功回调 onOpen。
   */
  streamRunEvents(
    runId: string,
    onEvent: (event: EventEnvelope) => void,
    options?: {
      after?: number
      onOpen?: () => void
      onDisconnect?: () => void
      onServerClose?: () => void
    },
  ): EventStreamHandle {
    const base = this.api['config'].baseUrl.replace(/\/$/, '')
    let cursor = options?.after ?? 0
    let disposed = false
    let settled = false // 已见到收线事件（服务端即将断开）
    let retryTimer: ReturnType<typeof setTimeout> | null = null
    let source: EventSource | null = null
    let lastFrameAt = Date.now()

    const attach = (): void => {
      settled = false // 每条连接独立判定收线（服务端收线前会重发标记事件）
      lastFrameAt = Date.now()
      source = new EventSource(
        `${base}/api/user/runs/${runId}/events/stream?after=${cursor}`,
        { withCredentials: true })
      for (const type of EVENT_LISTENER_TYPES) {
        source.addEventListener(type, (ev) => {
          try {
            const envelope = JSON.parse((ev as MessageEvent<string>).data) as EventEnvelope
            if (envelope.type === 'user_question' || CLOSING_EVENT_TYPES.includes(envelope.type)) {
              settled = true
            }
            if (envelope.sequence > cursor) cursor = envelope.sequence
            onEvent(envelope)
          } catch {
            // 坏帧忽略
          }
        })
      }
      // 具名心跳帧只养活看门狗，不进事件序列（P10-02/A18）
      source.addEventListener('heartbeat', () => { lastFrameAt = Date.now() })
      source.onopen = () => { lastFrameAt = Date.now(); options?.onOpen?.() }
      source.onerror = () => {
        if (settled) {
          source?.close()
          options?.onServerClose?.()
          return
        }
        // 网络级断线浏览器按 retry 自动重连（Last-Event-ID 续发）；但代理/
        // 网关以非 200 或非 text/event-stream 应答（如 502 错误页）时，按
        // 规范连接被永久关闭（readyState=CLOSED）不再重试——自建重连，
        // 断线提示才有机会在服务端恢复后自动解除。
        if (source?.readyState === EventSource.CLOSED) {
          retryTimer = setTimeout(() => {
            if (!disposed) attach()
          }, RECONNECT_MILLIS)
        }
        options?.onDisconnect?.()
      }
    }
    attach()

    // 帧静默看门狗（P10-02/A18）：连接被代理/网关无声吞掉时 onerror 不
    // 触发、断线提示永不出现——按"超过阈值没有任何帧"主动放弃死连接，
    // 走与 onerror 相同的自建重连路径。正常流有心跳帧保活不会误判。
    const watchdog = setInterval(() => {
      if (disposed || settled || source === null) return
      if (Date.now() - lastFrameAt < STALE_FRAME_MILLIS) return
      source.close()
      source = null
      options?.onDisconnect?.()
      retryTimer = setTimeout(() => {
        if (!disposed) attach()
      }, RECONNECT_MILLIS)
    }, WATCHDOG_TICK_MILLIS)

    return {
      close: () => {
        disposed = true
        if (retryTimer !== null) clearTimeout(retryTimer)
        clearInterval(watchdog)
        source?.close()
      },
    }
  }
}

/** 管理端 API（P09-01）：与后端 app/api/admin/* 一一对应的真实端点。
 *  P03-06 登录/登出走 AuthApi（purpose=admin），此处只承载四个业务模块。 */
export class AdminApi {
  constructor(private readonly api: ApiClient) {}

  // ---- 模型配置 ----
  listProviders(): Promise<{ providers: AdminProviderView[]; current: AdminCurrentSelection }> {
    return this.api.get('/api/admin/providers')
  }

  createProvider(input: { name: string; kind: string }): Promise<AdminProviderView> {
    return this.api.post('/api/admin/providers', input)
  }

  saveConfigRevision(
    providerId: string,
    input: {
      base_url: string
      model: string
      timeout_ms: number
      max_retries: number
      api_key?: string | null
      note?: string | null
    },
  ): Promise<{ revision: AdminProviderRevision; switched: false }> {
    return this.api.post(`/api/admin/providers/${providerId}/config-revisions`, input)
  }

  savePriceRevision(
    providerId: string,
    input: {
      model: string
      currency: string
      unit_tokens: number
      input_mode: 'uniform' | 'cache_split'
      input_price?: string | null
      output_price?: string | null
      cache_hit_price?: string | null
      cache_miss_price?: string | null
      note?: string | null
    },
  ): Promise<{ price_revision: AdminPriceRevision; switched: false }> {
    return this.api.post(`/api/admin/providers/${providerId}/price-revisions`, input)
  }

  switchSelection(input: {
    provider_revision_id: string
    price_revision_id: string
  }): Promise<AdminCurrentSelection> {
    return this.api.post('/api/admin/providers/switch', input)
  }

  runConnectionTest(
    providerId: string,
    input: { revision_id: string },
  ): Promise<AdminConnectionTestResult> {
    return this.api.post(`/api/admin/providers/${providerId}/connection-test`, input)
  }

  // ---- 用量费用 ----
  /** 筛选（P09-03）同时作用于明细与汇总；currency='UNKNOWN' 表示未计价行。 */
  listModelCalls(query?: {
    limit?: number
    user_id?: string
    date_from?: string
    date_to?: string
    provider_id?: string
    model?: string
    currency?: string
  }): Promise<{
    calls: AdminModelCallView[]
    summary: Record<string, AdminUsageSummaryItem>
    filter_options: { models: string[] }
  }> {
    return this.api.get('/api/admin/model-calls', query)
  }

  // ---- 用户管理 ----
  listUsers(): Promise<AdminUserView[]> {
    return this.api.get('/api/admin/users')
  }

  getUser(userId: string): Promise<AdminUserView> {
    return this.api.get(`/api/admin/users/${userId}`)
  }

  createUser(input: {
    username: string
    password?: string | null
    display_name?: string | null
    role: 'user' | 'admin'
    customer_ids: number[]
  }): Promise<{ user: AdminUserView; initial_password: string | null }> {
    return this.api.post('/api/admin/users', input)
  }

  replaceUserScopes(userId: string, customerIds: number[]): Promise<AdminUserView> {
    return this.api.put(`/api/admin/users/${userId}/scopes`, { customer_ids: customerIds })
  }

  setUserStatus(
    userId: string,
    status: 'active' | 'disabled',
  ): Promise<{ user: AdminUserView; revoked_sessions: number }> {
    return this.api.put(`/api/admin/users/${userId}/status`, { status })
  }

  resetUserPassword(
    userId: string,
    input?: { password?: string | null },
  ): Promise<{ reset: true; initial_password: string | null; revoked_sessions: 'all'; must_reset_password: true }> {
    return this.api.post(`/api/admin/users/${userId}/reset-password`, input ?? {})
  }

  // ---- 共享技能管理 ----
  listRepositorySkills(): Promise<{ skills: AdminRepositorySkillView[] }> {
    return this.api.get('/api/admin/repository/skills')
  }

  repositoryVersionDetail(versionId: string): Promise<AdminRepositoryVersionDetail> {
    return this.api.get(`/api/admin/repository/versions/${versionId}`)
  }

  readRepositoryVersionFile(
    versionId: string,
    filePath: string,
  ): Promise<{ content: string }> {
    return this.api.get(`/api/admin/repository/versions/${versionId}/files/${filePath}`)
  }

  setRepositoryVersionStatus(
    versionId: string,
    input: { to_status: 'draft' | 'pending' | 'published' | 'deprecated'; note?: string },
  ): Promise<{ version_id: string; status: string; status_note: string | null }> {
    return this.api.post(`/api/admin/repository/versions/${versionId}/status`, input)
  }

  setRecommendedVersion(skillId: string, versionId: string): Promise<{
    repository_skill_id: string
    recommended_version_id: string
  }> {
    return this.api.post(`/api/admin/repository/skills/${skillId}/recommended`, {
      version_id: versionId,
    })
  }

  clearRecommendedVersion(skillId: string): Promise<{
    repository_skill_id: string
    recommended_version_id: null
  }> {
    return this.api.delete(`/api/admin/repository/skills/${skillId}/recommended`)
  }

  // ---- 审计日志（P09-07）----
  /** 管理端写操作审计（新在前）：按动作/对象类型/结果过滤。 */
  listAuditLogs(query?: {
    action?: string
    target_type?: string
    ok?: boolean
    limit?: number
  }): Promise<{ logs: AdminAuditLogItem[] }> {
    return this.api.get('/api/admin/audit-logs', query)
  }
}

export { ApiClient }
export type { ApiError, QueryDatabaseInput, QueryDatabaseResult }
