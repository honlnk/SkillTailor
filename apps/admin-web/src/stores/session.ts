/** 管理台会话状态：登录（admin 用途）、刷新恢复（/api/admin/me）、退出。 */
import { defineStore } from 'pinia'
import { ref } from 'vue'
import type { MeView } from '@agent-platform/api-client'
import { auth } from '../lib/api'

export const useSessionStore = defineStore('admin-session', () => {
  const user = ref<MeView | null>(null)
  const restored = ref(false)

  async function restore(): Promise<MeView | null> {
    try {
      user.value = await auth.adminMe()
    } catch {
      user.value = null
    } finally {
      restored.value = true
    }
    return user.value
  }

  async function login(username: string, password: string): Promise<MeView> {
    const result = await auth.login(username, password, 'admin')
    user.value = await auth.adminMe()
    return user.value ?? result
  }

  async function refreshMe(): Promise<void> {
    user.value = await auth.adminMe()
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
