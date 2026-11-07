/** API 请求封装：两个前端共用，统一错误信封处理与凭据 Cookie。 */
import type { ApiErrorEnvelope, ApiClientConfig, SkillValidationIssue } from './contracts'

export class ApiError extends Error {
  constructor(
    readonly status: number,
    readonly code: string,
    message: string,
    readonly detail?: string,
    readonly requestId?: string,
    /** F5/问题 8：程序校验失败的结构化问题数组（保存错误与独立校验同构）。 */
    readonly issues?: SkillValidationIssue[],
  ) {
    super(message)
    this.name = 'ApiError'
  }
}

async function parseError(response: Response): Promise<ApiError> {
  let envelope: ApiErrorEnvelope | undefined
  try {
    const body = (await response.json()) as ApiErrorEnvelope | Record<string, unknown>
    if (body && typeof body === 'object' && 'error' in body) {
      envelope = body as ApiErrorEnvelope
    }
  } catch {
    // 非 JSON 响应按网络错误处理
  }
  const err = envelope?.error
  return new ApiError(
    response.status,
    err?.code ?? `http_${response.status}`,
    err?.message ?? (response.statusText || '请求失败'),
    err?.detail,
    err?.request_id,
    err?.issues,
  )
}

export interface RequestOptions {
  method?: 'GET' | 'POST' | 'PUT' | 'PATCH' | 'DELETE'
  body?: unknown
  query?: Record<string, string | number | boolean | undefined>
  headers?: Record<string, string>
  /** 修改类请求的 CSRF 令牌，与 Cookie 会话配套。 */
  csrfToken?: string
  idempotencyKey?: string
  signal?: AbortSignal
}

export class ApiClient {
  constructor(private readonly config: ApiClientConfig) {}

  private buildUrl(path: string, query?: RequestOptions['query']): string {
    const base = this.config.baseUrl.replace(/\/$/, '')
    const url = new URL(`${base}${path}`, window.location.origin)
    if (query) {
      for (const [key, value] of Object.entries(query)) {
        if (value !== undefined) url.searchParams.set(key, String(value))
      }
    }
    return url.toString()
  }

  async request<T>(path: string, options: RequestOptions = {}): Promise<T> {
    const headers: Record<string, string> = { Accept: 'application/json', ...options.headers }
    let body: string | undefined
    if (options.body !== undefined) {
      headers['Content-Type'] = 'application/json'
      body = JSON.stringify(options.body)
    }
    if (options.csrfToken) headers['X-CSRF-Token'] = options.csrfToken
    if (options.idempotencyKey) headers['X-Idempotency-Key'] = options.idempotencyKey

    const response = await (this.config.fetchImpl ?? fetch)(this.buildUrl(path, options.query), {
      method: options.method ?? 'GET',
      headers,
      body,
      credentials: 'same-origin',
      signal: options.signal,
    })
    if (!response.ok) throw await parseError(response)
    if (response.status === 204) return undefined as T
    return (await response.json()) as T
  }

  get<T>(path: string, query?: RequestOptions['query'], signal?: AbortSignal): Promise<T> {
    return this.request<T>(path, { method: 'GET', query, signal })
  }

  post<T>(path: string, body?: unknown, options: RequestOptions = {}): Promise<T> {
    return this.request<T>(path, { method: 'POST', body, ...options })
  }

  put<T>(path: string, body?: unknown, options: RequestOptions = {}): Promise<T> {
    return this.request<T>(path, { method: 'PUT', body, ...options })
  }

  patch<T>(path: string, body?: unknown, options: RequestOptions = {}): Promise<T> {
    return this.request<T>(path, { method: 'PATCH', body, ...options })
  }

  delete<T>(path: string, options: RequestOptions = {}): Promise<T> {
    return this.request<T>(path, { method: 'DELETE', ...options })
  }
}
