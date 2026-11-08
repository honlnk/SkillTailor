import { createPinia, setActivePinia } from 'pinia'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import type { LoginResult, MeView } from '@agent-platform/api-client'
import { auth } from '../lib/api'
import { useSessionStore } from './session'

vi.mock('../lib/api', () => ({
  auth: {
    login: vi.fn(),
    userMe: vi.fn(),
    logout: vi.fn(),
  },
}))

const api = vi.mocked(auth)

function loginResult(overrides: Partial<LoginResult> = {}): LoginResult {
  return {
    token: 'token-1',
    user_id: 'u-1',
    username: 'r4browser',
    role: 'user',
    must_reset_password: false,
    expires_at: '2026-11-09T00:00:00',
    ...overrides,
  }
}

function meView(overrides: Partial<MeView> = {}): MeView {
  return {
    user_id: 'u-1',
    username: 'r4browser',
    display_name: null,
    role: 'user',
    must_reset_password: false,
    ...overrides,
  }
}

describe('session store login（首登待改密契约）', () => {
  beforeEach(() => {
    setActivePinia(createPinia())
    vi.clearAllMocks()
  })

  it('must_reset_password=true：不调 /user/me（该会话必 403），登录结果直接入会话', async () => {
    api.login.mockResolvedValue(loginResult({ must_reset_password: true }))
    const store = useSessionStore()
    const me = await store.login('r4browser', 'pw')
    expect(api.login).toHaveBeenCalledWith('r4browser', 'pw', 'user')
    expect(api.userMe).not.toHaveBeenCalled()
    expect(me.must_reset_password).toBe(true)
    expect(store.user?.must_reset_password).toBe(true)
  })

  it('must_reset_password=false：以 /user/me 的完整资料入会话', async () => {
    api.login.mockResolvedValue(loginResult())
    api.userMe.mockResolvedValue(meView({ display_name: '走查' }))
    const store = useSessionStore()
    const me = await store.login('r4browser', 'pw')
    expect(api.userMe).toHaveBeenCalledOnce()
    expect(me.display_name).toBe('走查')
    expect(store.user?.must_reset_password).toBe(false)
  })
})
