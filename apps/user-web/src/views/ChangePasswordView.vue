<script setup lang="ts">
/** 首登/主动改密页：P03-06。改密成功后当前会话保留、其余会话被服务端撤销。 */
import { ref } from 'vue'
import { useRouter } from 'vue-router'
import { ApiError } from '@agent-platform/api-client'
import { auth } from '../lib/api'
import { useSessionStore } from '../stores/session'

const router = useRouter()
const session = useSessionStore()

const oldPassword = ref('')
const newPassword = ref('')
const confirm = ref('')
const error = ref('')
const busy = ref(false)

async function submit() {
  error.value = ''
  if (newPassword.value !== confirm.value) {
    error.value = '两次输入的新密码不一致'
    return
  }
  busy.value = true
  try {
    await auth.changePassword(oldPassword.value, newPassword.value)
    await session.refreshMe()
    await router.push('/')
  } catch (exc) {
    error.value = exc instanceof ApiError ? exc.message : '修改失败，请稍后重试'
  } finally {
    busy.value = false
  }
}
</script>

<template>
  <AppFrame app-name="Agent 平台">
    <div class="cpw">
      <form class="cpw__card" @submit.prevent="submit">
        <h1 class="cpw__title">修改密码</h1>
        <p class="cpw__hint">
          {{ session.user?.must_reset_password ? '首次登录必须修改初始密码后继续使用' : '定期更新密码有助于账号安全' }}
        </p>
        <label class="cpw__field">
          <span>当前密码</span>
          <input v-model="oldPassword" type="password" autocomplete="current-password" required />
        </label>
        <label class="cpw__field">
          <span>新密码（至少 12 位）</span>
          <input v-model="newPassword" type="password" autocomplete="new-password" minlength="12" required />
        </label>
        <label class="cpw__field">
          <span>确认新密码</span>
          <input v-model="confirm" type="password" autocomplete="new-password" minlength="12" required />
        </label>
        <p v-if="error" class="cpw__error" role="alert">{{ error }}</p>
        <AppButton type="primary" native-type="submit" :disabled="busy || !oldPassword || !newPassword || !confirm">
          {{ busy ? '提交中…' : '修改密码' }}
        </AppButton>
      </form>
    </div>
  </AppFrame>
</template>

<style scoped>
.cpw {
  display: flex;
  justify-content: center;
  padding-top: 6vh;
}
.cpw__card {
  width: 380px;
  display: flex;
  flex-direction: column;
  gap: 14px;
  padding: 28px;
  background: var(--card-bg);
  border: 1px solid var(--border);
  border-radius: 10px;
}
.cpw__title {
  margin: 0;
  font-size: 18px;
}
.cpw__hint {
  margin: 0 0 6px;
  font-size: 13px;
  color: var(--text-secondary);
}
.cpw__field {
  display: flex;
  flex-direction: column;
  gap: 6px;
  font-size: 13px;
  color: var(--text);
}
.cpw__field input {
  padding: 8px 10px;
  border: 1px solid var(--border-strong);
  border-radius: 6px;
  font-size: 14px;
}
.cpw__error {
  margin: 0;
  font-size: 13px;
  color: var(--danger);
}
</style>
