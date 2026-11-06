<script setup lang="ts">
/** 用户端登录页：P03-06。错误信封（login_failed/account_disabled/…）原样呈现。 */
import { ref } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { ApiError } from '@agent-platform/api-client'
import { useSessionStore } from '../stores/session'

const router = useRouter()
const route = useRoute()
const session = useSessionStore()

const username = ref('')
const password = ref('')
const error = ref('')
const busy = ref(false)

async function submit() {
  error.value = ''
  busy.value = true
  try {
    await session.login(username.value, password.value)
    const next = typeof route.query.next === 'string' ? route.query.next : '/'
    await router.push(session.user?.must_reset_password ? '/change-password' : next)
  } catch (exc) {
    error.value = exc instanceof ApiError ? exc.message : '登录失败，请稍后重试'
  } finally {
    busy.value = false
  }
}
</script>

<template>
  <AppFrame app-name="Agent 平台">
    <div class="login">
      <form class="login__card" @submit.prevent="submit">
        <h1 class="login__title">登录 Agent 平台</h1>
        <p class="login__hint">使用管理员分配的账号登录用户端</p>
        <label class="login__field">
          <span>用户名</span>
          <input v-model="username" name="username" autocomplete="username" required />
        </label>
        <label class="login__field">
          <span>密码</span>
          <input
            v-model="password"
            name="password"
            type="password"
            autocomplete="current-password"
            required
          />
        </label>
        <p v-if="error" class="login__error" role="alert">{{ error }}</p>
        <AppButton type="primary" native-type="submit" :disabled="busy || !username || !password">
          {{ busy ? '登录中…' : '登录' }}
        </AppButton>
      </form>
    </div>
  </AppFrame>
</template>

<style scoped>
.login {
  display: flex;
  justify-content: center;
  padding-top: 8vh;
}
.login__card {
  width: 360px;
  display: flex;
  flex-direction: column;
  gap: 14px;
  padding: 28px;
  background: var(--card-bg);
  border: 1px solid var(--border);
  border-radius: 10px;
}
.login__title {
  margin: 0;
  font-size: 18px;
}
.login__hint {
  margin: 0 0 6px;
  font-size: 13px;
  color: var(--text-secondary);
}
.login__field {
  display: flex;
  flex-direction: column;
  gap: 6px;
  font-size: 13px;
  color: var(--text);
}
.login__field input {
  padding: 8px 10px;
  border: 1px solid var(--border-strong);
  border-radius: 6px;
  font-size: 14px;
}
.login__error {
  margin: 0;
  font-size: 13px;
  color: var(--danger);
}
</style>
