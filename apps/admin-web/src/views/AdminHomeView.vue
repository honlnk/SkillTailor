<script setup lang="ts">
/** 管理台首页：P03-06 登录后的身份视图 + 用户列表（真实管理 API 访问证明）。 */
import { onMounted, ref } from 'vue'
import { useRouter } from 'vue-router'
import { ApiError } from '@agent-platform/api-client'
import { api } from '../lib/api'
import { useSessionStore } from '../stores/session'

interface AdminUserRow {
  user_id: string
  username: string
  display_name?: string | null
  role: string
  status: string
  must_reset_password: boolean
  customer_ids: number[]
}

const router = useRouter()
const session = useSessionStore()
const users = ref<AdminUserRow[]>([])
const loadError = ref('')
const loading = ref(true)

onMounted(async () => {
  try {
    users.value = await api.get<AdminUserRow[]>('/api/admin/users')
  } catch (exc) {
    loadError.value = exc instanceof ApiError ? `${exc.status} ${exc.code}` : '加载失败'
  } finally {
    loading.value = false
  }
})

async function logout() {
  await session.logout()
  await router.push('/login')
}
</script>

<template>
  <AppFrame app-name="Agent 平台管理台">
    <template #header-right>
      <span v-if="session.user" class="admin-home__who">{{ session.user.username }}（管理员）</span>
      <AppButton @click="logout">退出登录</AppButton>
    </template>
    <PageHeader title="管理台" description="用户、Provider 与用量管理（P03 起逐阶段开放）" />
    <p class="admin-home__nav">
      <RouterLink :to="{ name: 'admin-providers' }">Provider 管理与用量费用 →</RouterLink>
    </p>
    <p class="admin-home__nav">
      <RouterLink :to="{ name: 'admin-repository' }">共享仓库版本管理 →</RouterLink>
    </p>
    <section class="admin-home__panel">
      <h2 class="admin-home__section">用户列表（GET /api/admin/users）</h2>
      <p v-if="loading" class="admin-home__hint">加载中…</p>
      <p v-else-if="loadError" class="admin-home__error" role="alert">{{ loadError }}</p>
      <table v-else class="admin-home__table">
        <thead>
          <tr>
            <th>用户名</th>
            <th>显示名</th>
            <th>角色</th>
            <th>状态</th>
            <th>客户范围</th>
          </tr>
        </thead>
        <tbody>
          <tr v-for="u in users" :key="u.user_id">
            <td>{{ u.username }}</td>
            <td>{{ u.display_name || '—' }}</td>
            <td>{{ u.role }}</td>
            <td>
              <StatusTag :status="u.status" />
            </td>
            <td>{{ u.customer_ids.join(', ') || '—' }}</td>
          </tr>
        </tbody>
      </table>
    </section>
  </AppFrame>
</template>

<style scoped>
.admin-home__nav {
  margin: 0 0 14px;
  font-size: 14px;
}
.admin-home__nav a {
  color: #2563eb;
  text-decoration: none;
}
.admin-home__who {
  font-size: 13px;
  color: #111827;
}
.admin-home__panel {
  background: #ffffff;
  border: 1px solid #e5e7eb;
  border-radius: 10px;
  padding: 18px 20px;
}
.admin-home__section {
  margin: 0 0 12px;
  font-size: 15px;
}
.admin-home__hint,
.admin-home__error {
  font-size: 13px;
  color: #6b7280;
}
.admin-home__error {
  color: #dc2626;
}
.admin-home__table {
  width: 100%;
  border-collapse: collapse;
  font-size: 13px;
}
.admin-home__table th,
.admin-home__table td {
  text-align: left;
  padding: 8px 10px;
  border-bottom: 1px solid #f0f1f3;
}
.admin-home__table th {
  color: #6b7280;
  font-weight: 500;
}
</style>
