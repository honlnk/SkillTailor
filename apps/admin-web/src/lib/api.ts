/** 管理台共享 API 实例：经 Vite 代理同源访问后端，会话走 HttpOnly Cookie。 */
import { AdminApi, ApiClient, AuthApi } from '@agent-platform/api-client'

export const api = new ApiClient({ baseUrl: '' })
export const auth = new AuthApi(api)
/** P09-01：四模块统一走 AdminApi（与后端 app/api/admin/* 端点一一对应）。 */
export const adminApi = new AdminApi(api)
