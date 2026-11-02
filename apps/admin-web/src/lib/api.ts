/** 管理台共享 API 实例：经 Vite 代理同源访问后端，会话走 HttpOnly Cookie。 */
import { ApiClient, AuthApi } from '@agent-platform/api-client'

export const api = new ApiClient({ baseUrl: '' })
export const auth = new AuthApi(api)
