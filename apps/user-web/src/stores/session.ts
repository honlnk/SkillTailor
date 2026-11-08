/** 用户端会话状态：登录、刷新恢复（/api/user/me 用途正确）、退出。 */
import { defineStore } from 'pinia'
import { ref } from 'vue'
import type { MeView } from '@agent-platform/api-client'
import { auth } from '../lib/api'

export const useSessionStore = defineStore('user-session', () => {
  const user = ref<MeView | null>(null)
  /** 首次恢复是否已完成（路由守卫等待它，避免刷新时误跳登录页）。 */
  const restored = ref(false)

  async function restore(): Promise<MeView | null> {
    try {
      user.value = await auth.userMe()
    } catch {
      user.value = null
    } finally {
      restored.value = true
    }
    return user.value
  }

  async function login(username: string, password: string): Promise<MeView> {
    const result = await auth.login(username, password, 'user')
    if (result.must_reset_password) {
      // 待改密会话的 /user/me 会 403（仅允许改密与退出）——以登录结果直接入会话，
      // 由路由守卫把后续导航引到 /change-password 完成首登改密。
      user.value = {
        user_id: result.user_id,
        username: result.username,
        role: result.role,
        must_reset_password: true,
      }
      return user.value
    }
    user.value = await auth.userMe()
    return user.value ?? result
  }

  async function refreshMe(): Promise<void> {
    user.value = await auth.userMe()
  }

  async function logout(): Promise<void> {
    try {
      await auth.logout()
    } finally {
      user.value = null
    }
  }

  return { user, restored, restore, login, refreshMe, logout }
})
