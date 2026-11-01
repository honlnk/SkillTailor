<script setup lang="ts">
import { onMounted, ref } from 'vue'
import { ApiClient } from '@agent-platform/api-client'

const apiStatus = ref<'checking' | 'ok' | 'down'>('checking')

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
  <AppFrame app-name="Agent 平台管理台">
    <template #header-right>
      <span class="admin-home__status">API: {{ apiStatus }}</span>
    </template>
    <PageHeader title="管理台" description="用户、Provider 与用量管理（P03 起逐阶段开放）" />
    <EmptyState text="管理台功能将在后续阶段上线" hint="当前页面仅用于 P00 环境连通性验证" />
  </AppFrame>
</template>

<style scoped>
.admin-home__status {
  font-size: 13px;
  color: #6b7280;
}
</style>
