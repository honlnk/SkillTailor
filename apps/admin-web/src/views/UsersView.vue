<script setup lang="ts">
/**
 * P09-01 用户管理页骨架：列表 + 用户名/状态筛选 + 空态/错误反馈。
 * 维护操作（新建/启停/凭据重置/范围调整/关联用量）在 P09-06 深化；
 * 本页数据走 AdminApi（GET /api/admin/users）。
 */
import { computed, onMounted, ref } from 'vue'
import { ApiError } from '@agent-platform/api-client'
import type { AdminUserView } from '@agent-platform/api-client'
import { adminApi } from '../lib/api'

const users = ref<AdminUserView[]>([])
const loading = ref(true)
const loadError = ref('')
const keyword = ref('')
const statusFilter = ref<'all' | 'active' | 'disabled'>('all')

const filtered = computed(() => {
  const kw = keyword.value.trim().toLowerCase()
  return users.value.filter((u) => {
    if (statusFilter.value !== 'all' && u.status !== statusFilter.value) return false
    if (!kw) return true
    return (
      u.username.toLowerCase().includes(kw)
      || (u.display_name ?? '').toLowerCase().includes(kw)
    )
  })
})

const statusLabels: Record<string, string> = { active: '正常', disabled: '已停用' }

async function load() {
  loading.value = true
  loadError.value = ''
  try {
    users.value = await adminApi.listUsers()
  } catch (exc) {
    loadError.value = exc instanceof ApiError ? `${exc.status} ${exc.code}` : '加载失败'
  } finally {
    loading.value = false
  }
}

onMounted(load)
</script>

<template>
  <PageHeader
    title="用户管理"
    description="账号列表与授权范围（P09-06 完成维护操作；不扩展为角色权限配置器）"
  />
  <div class="users-toolbar">
    <label class="users-filter">
      <span>搜索</span>
      <input
        v-model="keyword"
        class="users-input"
        placeholder="用户名 / 显示名"
        data-test="users-keyword"
      />
    </label>
    <label class="users-filter">
      <span>状态</span>
      <select v-model="statusFilter" class="users-input" data-test="users-status">
        <option value="all">全部</option>
        <option value="active">正常</option>
        <option value="disabled">已停用</option>
      </select>
    </label>
    <AppButton :disabled="loading" @click="load">刷新</AppButton>
  </div>

  <p v-if="loading" class="users-hint">加载中…</p>
  <p v-else-if="loadError" class="users-error" role="alert" data-test="users-error">{{ loadError }}</p>
  <EmptyState
    v-else-if="!filtered.length"
    text="没有符合条件的用户"
    :hint="users.length ? '换个关键词或状态试试。' : '尚无用户。'"
  />
  <table v-else class="users-table" data-test="users-table">
    <thead>
      <tr>
        <th>用户名</th>
        <th>显示名</th>
        <th>角色</th>
        <th>状态</th>
        <th>授权范围</th>
        <th>首登重置</th>
      </tr>
    </thead>
    <tbody>
      <tr v-for="u in filtered" :key="u.user_id">
        <td>{{ u.username }}</td>
        <td>{{ u.display_name ?? '—' }}</td>
        <td>{{ u.role === 'admin' ? '管理员' : '普通用户' }}</td>
        <td>
          <StatusTag :status="u.status === 'active' ? 'succeeded' : 'failed'" />
          {{ statusLabels[u.status] ?? u.status }}
        </td>
        <td>{{ u.customer_ids.length ? u.customer_ids.join('、') : '—' }}</td>
        <td>{{ u.must_reset_password ? '待重置' : '—' }}</td>
      </tr>
    </tbody>
  </table>
</template>

<style scoped>
.users-toolbar {
  display: flex;
  align-items: flex-end;
  gap: 14px;
  margin: 0 0 16px;
}
.users-filter {
  display: flex;
  flex-direction: column;
  gap: 4px;
  font-size: 13px;
  color: #6b7280;
}
.users-input {
  border: 1px solid #d1d5db;
  border-radius: 6px;
  padding: 5px 9px;
  font-size: 13px;
  width: 200px;
  background: #ffffff;
}
.users-hint {
  font-size: 13px;
  color: #6b7280;
}
.users-error {
  font-size: 13px;
  color: #dc2626;
}
.users-table {
  width: 100%;
  border-collapse: collapse;
  font-size: 13px;
  background: #ffffff;
  border: 1px solid #e5e7eb;
  border-radius: 10px;
}
.users-table th,
.users-table td {
  text-align: left;
  padding: 9px 12px;
  border-bottom: 1px solid #f0f1f3;
}
.users-table th {
  color: #6b7280;
  font-weight: 500;
}
</style>
