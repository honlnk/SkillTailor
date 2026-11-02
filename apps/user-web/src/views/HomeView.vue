<script setup lang="ts">
/** 用户端首页：P03-06 登录后的身份视图与会话操作。 */
import { onMounted, ref } from 'vue'
import { useRouter } from 'vue-router'
import { api } from '../lib/api'
import { useSessionStore } from '../stores/session'

const router = useRouter()
const session = useSessionStore()
const apiStatus = ref<'checking' | 'ok' | 'down'>('checking')

onMounted(async () => {
  try {
    const response = await api.get<{ status: string }>('/api/health/live')
    apiStatus.value = response.status === 'ok' ? 'ok' : 'down'
  } catch {
    apiStatus.value = 'down'
  }
})

async function logout() {
  await session.logout()
  await router.push('/login')
}
</script>

<template>
  <AppFrame app-name="Agent 平台">
    <template #header-right>
      <span class="home__status">API: {{ apiStatus }}</span>
      <span v-if="session.user" class="home__who">{{ session.user.display_name || session.user.username }}</span>
      <AppButton @click="logout">退出登录</AppButton>
    </template>
    <PageHeader title="Agent 平台" description="会话、技能与流程的一站式工作台（首版建设中）" />
    <EmptyState
      v-if="session.user"
      :text="`已登录：${session.user.username}（${session.user.role}）`"
      hint="用户端功能将按开发计划在 P05 之后逐步上线"
    />
    <EmptyState v-else text="会话已失效" hint="正在返回登录页…" />
  </AppFrame>
</template>

<style scoped>
.home__status {
  font-size: 13px;
  color: #6b7280;
}
.home__who {
  font-size: 13px;
  color: #111827;
}
</style>
