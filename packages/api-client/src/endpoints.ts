/** 首版端点封装：与后端 API 路由一一对应。 */
import { ApiClient } from './client'
import type { ApiError } from './client'
import type {
  EventEnvelope,
  QueryDatabaseInput,
  QueryDatabaseResult,
  RunMode,
  RunStatus,
  UserQuestion,
} from './contracts'

export interface SessionView {
  session_id: string
  user_id: string
  kind: 'user' | 'admin'
  expires_at: string
}

export interface LoginRequest {
  username: string
  password: string
}

export interface ConversationSummary {
  id: string
  title: string
  created_at: string
  updated_at: string
  has_pending_question: boolean
}

export interface MessageView {
  id: string
  conversation_id: string
  role: 'user' | 'assistant' | 'tool'
  content: string
  created_at: string
  /** 工具消息展示所需元数据。 */
  tool_name?: string
  tool_status?: 'ok' | 'failed'
  tool_input_summary?: string
  tool_result_summary?: string
}

export interface AgentTaskView {
  id: string
  conversation_id: string
  status: RunStatus
  current_run_id?: string
  created_at: string
}

export interface RunStepView {
  id: string
  run_id: string
  node_id: string
  node_type: string
  status: RunStatus
  started_at?: string
  finished_at?: string
  input_summary?: string
  output_summary?: string
}

export interface RunView {
  id: string
  task_id?: string
  skill_revision_id?: string
  installed_version_id?: string
  mode: RunMode
  status: RunStatus
  inputs: Record<string, unknown>
  output?: unknown
  error?: { code: string; message: string; node_id?: string }
  created_at: string
  finished_at?: string
  steps: RunStepView[]
  pending_question?: UserQuestion
}

export interface SkillRevisionView {
  id: string
  skill_id: string
  version: string
  created_at: string
  summary?: string
}

export interface SkillView {
  id: string
  name: string
  description?: string
  source: 'personal' | 'repository_install'
  enabled: boolean
  current_revision?: SkillRevisionView
  installed_repository_version_id?: string
  updated_at: string
}

export class UserApi {
  constructor(private readonly api: ApiClient) {}

  // 会话与消息
  listConversations(): Promise<{ items: ConversationSummary[] }> {
    return this.api.get('/api/user/conversations')
  }

  createConversation(title: string): Promise<ConversationSummary> {
    return this.api.post('/api/user/conversations', { title })
  }

  listMessages(conversationId: string): Promise<{ items: MessageView[] }> {
    return this.api.get(`/api/user/conversations/${conversationId}/messages`)
  }

  sendMessage(conversationId: string, content: string, options?: { skill_revision_id?: string; idempotencyKey?: string }) {
    return this.api.post<{ message: MessageView; task: AgentTaskView }>(
      `/api/user/conversations/${conversationId}/messages`,
      { content, skill_revision_id: options?.skill_revision_id },
      { idempotencyKey: options?.idempotencyKey },
    )
  }

  getTask(taskId: string): Promise<AgentTaskView> {
    return this.api.get(`/api/user/tasks/${taskId}`)
  }

  cancelTask(taskId: string): Promise<AgentTaskView> {
    return this.api.post(`/api/user/tasks/${taskId}/cancel`, {})
  }

  /** SSE 订阅；重连时携带 lastEventId。 */
  subscribeEvents(taskId: string, onEvent: (event: EventEnvelope) => void, lastEventId?: string): EventSource {
    const base = this.api['config'].baseUrl.replace(/\/$/, '')
    const suffix = lastEventId ? `?after=${encodeURIComponent(lastEventId)}` : ''
    const source = new EventSource(`${base}/api/user/tasks/${taskId}/events${suffix}`, { withCredentials: true })
    source.onmessage = (ev) => {
      try {
        onEvent(JSON.parse(ev.data) as EventEnvelope)
      } catch {
        // 忽略无法解析的心跳帧
      }
    }
    return source
  }

  // 问题回答
  getQuestion(questionId: string): Promise<UserQuestion> {
    return this.api.get(`/api/user/questions/${questionId}`)
  }

  answerQuestion(questionId: string, answer: unknown, idempotencyKey?: string): Promise<{ accepted: boolean; reason?: string }> {
    return this.api.post(`/api/user/questions/${questionId}/responses`, { answer }, { idempotencyKey })
  }

  // 运行
  createRun(input: {
    skill_revision_id?: string
    installed_version_id?: string
    mode: RunMode
    inputs: Record<string, unknown>
  }, idempotencyKey?: string): Promise<RunView> {
    return this.api.post('/api/user/runs', input, { idempotencyKey })
  }

  getRun(runId: string): Promise<RunView> {
    return this.api.get(`/api/user/runs/${runId}`)
  }

  listRuns(query?: { status?: RunStatus; conversation_id?: string }): Promise<{ items: RunView[] }> {
    return this.api.get('/api/user/runs', query)
  }

  cancelRun(runId: string): Promise<RunView> {
    return this.api.post(`/api/user/runs/${runId}/cancel`, {})
  }

  // 技能
  listSkills(query?: { search?: string; source?: SkillView['source'] }): Promise<{ items: SkillView[] }> {
    return this.api.get('/api/user/skills', query)
  }

  getSkill(skillId: string): Promise<SkillView & { revisions: SkillRevisionView[] }> {
    return this.api.get(`/api/user/skills/${skillId}`)
  }

  setSkillEnabled(skillId: string, enabled: boolean): Promise<SkillView> {
    return this.api.post(`/api/user/skills/${skillId}/enabled`, { enabled })
  }

  deleteSkill(skillId: string): Promise<void> {
    return this.api.delete(`/api/user/skills/${skillId}`)
  }

  // 仓库
  searchRepository(query?: { search?: string }): Promise<{ items: Array<{ skill_id: string; name: string; author: string; description?: string }> }> {
    return this.api.get('/api/user/repository', query)
  }

  installSkill(versionId: string): Promise<SkillView> {
    return this.api.post('/api/user/repository/install', { version_id: versionId })
  }
}

export interface ProviderView {
  id: string
  name: string
  protocol: string
  base_url: string
  model: string
  /** 保存后遮罩展示，不回传明文。 */
  api_key_masked: string
  is_current: boolean
}

export interface ProviderUsageSummary {
  user_id: string
  username: string
  input_tokens: number
  output_tokens: number
  total_tokens: number
  currency: string
  amount: string
  incomplete: boolean
}

export interface ModelCallDetailView {
  id: string
  user_id: string
  username: string
  purpose: string
  provider_name: string
  model: string
  status: string
  input_tokens: number
  output_tokens: number
  cached_tokens?: number
  currency: string
  amount: string
  amount_incomplete: boolean
  created_at: string
}

export class AdminApi {
  constructor(private readonly api: ApiClient) {}

  login(request: LoginRequest, csrfToken?: string): Promise<SessionView> {
    return this.api.post('/api/admin/auth/login', request, { csrfToken })
  }

  logout(csrfToken?: string): Promise<void> {
    return this.api.post('/api/admin/auth/logout', {}, { csrfToken })
  }

  // Provider 配置
  listProviders(): Promise<{ items: ProviderView[] }> {
    return this.api.get('/api/admin/providers')
  }

  createProvider(input: Omit<ProviderView, 'id' | 'api_key_masked' | 'is_current'> & { api_key: string }): Promise<ProviderView> {
    return this.api.post('/api/admin/providers', input)
  }

  updateProvider(providerId: string, input: Partial<Omit<ProviderView, 'id' | 'api_key_masked'>> & { api_key?: string }): Promise<ProviderView> {
    return this.api.put(`/api/admin/providers/${providerId}`, input)
  }

  testProvider(providerId: string): Promise<{ basic_ok: boolean; tool_call_ok: boolean; message?: string }> {
    return this.api.post(`/api/admin/providers/${providerId}/test`, {})
  }

  setCurrentProvider(providerId: string): Promise<void> {
    return this.api.post(`/api/admin/providers/${providerId}/current`, {})
  }

  // 用量费用
  listUsage(query?: { user_id?: string; date_from?: string; date_to?: string; provider_id?: string; model?: string }): Promise<{ items: ProviderUsageSummary[] }> {
    return this.api.get('/api/admin/usage', query)
  }

  listUsageDetail(query?: { user_id?: string; date_from?: string; date_to?: string }): Promise<{ items: ModelCallDetailView[] }> {
    return this.api.get('/api/admin/usage/details', query)
  }

  // 用户管理
  listUsers(): Promise<{ items: Array<{ id: string; username: string; display_name?: string; enabled: boolean; created_at: string }> }> {
    return this.api.get('/api/admin/users')
  }

  createUser(input: { username: string; password: string; display_name?: string }): Promise<{ id: string }> {
    return this.api.post('/api/admin/users', input)
  }

  setUserEnabled(userId: string, enabled: boolean): Promise<void> {
    return this.api.post(`/api/admin/users/${userId}/enabled`, { enabled })
  }

  resetUserCredentials(userId: string, input: { new_password: string }): Promise<void> {
    return this.api.post(`/api/admin/users/${userId}/credentials`, input)
  }
}

export { ApiClient }
export type { ApiError, QueryDatabaseInput, QueryDatabaseResult }
