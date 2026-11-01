<script setup lang="ts">
import { onMounted, ref } from 'vue'
import { ApiClient } from '@agent-platform/api-client'

const apiStatus = ref<'checking' | 'ok' | 'down'>('checking')

// P00 验收项：前端能访问后端健康检查
onMounted(async () => {
  const api = new ApiClient({ baseUrl: '' })
  try {
    const response = await (api as unknown as { request: (p: string) => Promise<{ status: string }> }).request(
      '/api/health/live',
    )
    apiStatus.value = response.status === 'ok' ? 'ok' : 'down'
  } catch {
    apiStatus.value = 'down'
  }
})
</script>

<template>
  <AppFrame app-name="Agent 平台">
    <template #header-right>
      <span class="home__status">API: {{ apiStatus }}</span>
    </template>
    <PageHeader title="Agent 平台" description="会话、技能与流程的一站式工作台（首版建设中）" />
    <EmptyState
      text="用户端功能将按开发计划在 P05 之后逐步上线"
      hint="当前页面仅用于 P00 环境连通性验证"
    />
  </AppFrame>
</template>

<style scoped>
.home__status {
  font-size: 13px;
  color: #6b7280;
}
</style>
