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
