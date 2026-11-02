/** 用户端共享 API 实例：经 Vite 代理同源访问后端，会话走 HttpOnly Cookie。 */
import { ApiClient, AuthApi, UserApi } from '@agent-platform/api-client'

export const api = new ApiClient({ baseUrl: '' })
export const auth = new AuthApi(api)
export const userApi = new UserApi(api)
