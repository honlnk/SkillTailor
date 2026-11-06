<script setup lang="ts">
/**
 * P09-07 审计日志页：管理端写操作（Provider 维护/切换、账号操作、仓库
 * 状态变更与推荐指针）成败留痕的只读查询。失败行（业务校验/冲突等可预期
 * 失败）同样展示并可按结果过滤；detail 只含必要事实，绝无口令/密钥。
 * 连接测试不落审计（已随用量计量留痕），页面口径注记说明。
 */
import { computed, onMounted, ref, watch } from 'vue'
import { ApiError } from '@agent-platform/api-client'
import type { AdminAuditLogItem } from '@agent-platform/api-client'
import { adminApi } from '../lib/api'

const logs = ref<AdminAuditLogItem[]>([])
const loading = ref(true)
const loadError = ref('')

const filterAction = ref('')
const filterTarget = ref('')
const filterResult = ref<'all' | 'ok' | 'failed'>('all')
const limit = ref(100)

/** 动作中文标签（与后端 action 一一对应；未识别的原样展示） */
const ACTION_LABELS: Record<string, string> = {
  'provider.create': '新建 Provider',
  'provider.config_revision': '保存配置修订',
  'provider.price_revision': '保存价格修订',
  'provider.switch': '切换当前模型',
  'user.create': '新建用户',
  'user.scopes': '修改授权范围',
  'user.status': '账号启停',
  'user.reset_password': '重置凭据',
  'repository.version_status': '版本状态流转',
  'repository.recommended_set': '设置推荐版本',
  'repository.recommended_clear': '清空推荐指针',
}

const TARGET_LABELS: Record<string, string> = {
  provider: 'Provider',
  user: '用户',
  repository_skill: '共享技能',
  repository_version: '仓库版本',
}

const actionOptions = computed(() => Object.keys(ACTION_LABELS))

const hasActiveFilter = computed(() =>
  Boolean(filterAction.value || filterTarget.value || filterResult.value !== 'all'))

function fmtTime(iso?: string | null): string {
  if (!iso) return '—'
  return iso.replace('T', ' ').slice(0, 19)
}

function actionText(log: AdminAuditLogItem): string {
  return ACTION_LABELS[log.action] ?? log.action
}

function targetText(log: AdminAuditLogItem): string {
  const type = TARGET_LABELS[log.target_type] ?? log.target_type
  return log.target_label ? `${log.target_label}（${type}）` : type
}

/** detail 摘要：k=v 逐对拼接（customer_ids 顿号连接；error 单列红字；null 跳过） */
function detailText(log: AdminAuditLogItem): string {
  if (!log.detail) return ''
  const parts: string[] = []
  for (const [key, value] of Object.entries(log.detail)) {
    if (key === 'error' || value === null || value === undefined) continue
    const text = Array.isArray(value) ? value.join('、') : String(value)
    parts.push(`${key}: ${text}`)
  }
  return parts.join(' · ')
}

function errorText(log: AdminAuditLogItem): string {
  const raw = log.detail?.error
  return typeof raw === 'string' ? raw : ''
}

async function load() {
  loading.value = true
  loadError.value = ''
  try {
    const body = await adminApi.listAuditLogs({
      limit: limit.value,
      ...(filterAction.value ? { action: filterAction.value } : {}),
      ...(filterTarget.value ? { target_type: filterTarget.value } : {}),
      ...(filterResult.value !== 'all' ? { ok: filterResult.value === 'ok' } : {}),
    })
    logs.value = body.logs
  } catch (exc) {
    loadError.value = exc instanceof ApiError ? `${exc.status} ${exc.code}` : '加载失败'
  } finally {
    loading.value = false
  }
}

function clearFilters(): void {
  const had = hasActiveFilter.value
  filterAction.value = ''
  filterTarget.value = ''
  filterResult.value = 'all'
  if (!had) void load()
}

// 任一筛选或行数变化即重新加载（select 均为原子提交，无逐键请求）
watch([limit, filterAction, filterTarget, filterResult], () => void load())

onMounted(load)
</script>

<template>
  <PageHeader
    title="审计日志"
    description="管理端写操作留痕（P09-07）：谁在何时对什么做了什么、成功还是失败；失败同样可追踪"
  />
  <div class="audit-toolbar">
    <label class="audit-filter">
      <span>动作</span>
      <select v-model="filterAction" class="audit-input" data-test="audit-filter-action">
        <option value="">全部动作</option>
        <option v-for="a in actionOptions" :key="a" :value="a">{{ ACTION_LABELS[a] }}</option>
      </select>
    </label>
    <label class="audit-filter">
      <span>对象类型</span>
      <select v-model="filterTarget" class="audit-input" data-test="audit-filter-target">
        <option value="">全部对象</option>
        <option value="provider">Provider</option>
        <option value="user">用户</option>
        <option value="repository_skill">共享技能</option>
        <option value="repository_version">仓库版本</option>
      </select>
    </label>
    <label class="audit-filter">
      <span>结果</span>
      <select v-model="filterResult" class="audit-input" data-test="audit-filter-result">
        <option value="all">全部</option>
        <option value="ok">成功</option>
        <option value="failed">失败</option>
      </select>
    </label>
    <label class="audit-filter">
      <span>行数</span>
      <select v-model="limit" class="audit-input" data-test="audit-limit">
        <option :value="50">50</option>
        <option :value="100">100</option>
        <option :value="200">200</option>
      </select>
    </label>
    <AppButton
      variant="secondary"
      :disabled="loading || !hasActiveFilter"
      data-test="audit-clear"
      @click="clearFilters"
    >
      清除筛选
    </AppButton>
    <AppButton :disabled="loading" @click="load">刷新</AppButton>
  </div>
  <p class="audit-note">
    口径：四类管理端写操作（Provider 维护/切换、账号操作、仓库状态与推荐指针）成败均留痕；
    失败行为业务校验/冲突等可预期失败；连接测试经用量计量留痕，不在此重复记录。
  </p>

  <p v-if="loading" class="audit-hint">加载中…</p>
  <p v-else-if="loadError" class="audit-error" role="alert" data-test="audit-error">{{ loadError }}</p>
  <template v-else>
    <EmptyState
      v-if="!logs.length"
      text="没有符合条件的审计记录"
      :hint="hasActiveFilter ? '换个筛选条件试试。' : '尚无管理端写操作。'"
    />
    <div v-else class="ui-table-scroll">
      <table class="audit-table" data-test="audit-table">
      <thead>
        <tr>
          <th>时间</th><th>操作者</th><th>动作</th><th>对象</th>
          <th>结果</th><th>事实与原因</th>
        </tr>
      </thead>
      <tbody>
        <tr v-for="log in logs" :key="log.log_id">
          <td>{{ fmtTime(log.created_at) }}</td>
          <td>{{ log.actor_username }}</td>
          <td>{{ actionText(log) }}</td>
          <td>{{ targetText(log) }}</td>
          <td>
            <StatusTag :status="log.ok ? 'succeeded' : 'failed'" />
            {{ log.ok ? '成功' : '失败' }}
            <div v-if="!log.ok && log.error_code" class="audit-dim">{{ log.error_code }}</div>
          </td>
          <td>
            <div v-if="detailText(log)" class="audit-dim">{{ detailText(log) }}</div>
            <div v-if="!log.ok && errorText(log)" class="audit-reason">{{ errorText(log) }}</div>
          </td>
        </tr>
      </tbody>
      </table>
    </div>
  </template>
</template>

<style scoped>
.audit-toolbar {
  display: flex;
  align-items: flex-end;
  flex-wrap: wrap;
  gap: 14px;
  margin: 0 0 8px;
}
.audit-filter {
  display: flex;
  flex-direction: column;
  gap: 4px;
  font-size: 13px;
  color: var(--text-secondary);
}
.audit-input {
  border: 1px solid var(--border-strong);
  border-radius: 6px;
  padding: 5px 9px;
  font-size: 13px;
  background: var(--card-bg);
}
.audit-note {
  margin: 0 0 16px;
  font-size: 12px;
  color: var(--text-faint);
}
.audit-hint {
  font-size: 13px;
  color: var(--text-secondary);
}
.audit-error {
  font-size: 13px;
  color: var(--danger);
}
.audit-dim {
  color: var(--text-secondary);
  font-size: 12px;
}
.audit-reason {
  color: var(--warn-badge-text);
  font-size: 12px;
}
.audit-table {
  width: 100%;
  border-collapse: collapse;
  font-size: 13px;
  background: var(--card-bg);
  border: 1px solid var(--border);
  border-radius: 10px;
  min-width: 720px; /* 列多：窄屏由 .ui-table-scroll 局部横滚，不压成竖排 */
}
.audit-table th,
.audit-table td {
  text-align: left;
  padding: 8px 10px;
  border-bottom: 1px solid var(--divider);
  vertical-align: top;
  /* 动作/对象/原因等描述列允许折行，时间与结果不折；表格整体靠 .ui-table-scroll 横滚 */
}
.audit-table td:nth-child(1),
.audit-table td:nth-child(2),
.audit-table td:nth-child(5) {
  white-space: nowrap;
}
.audit-table thead th {
  color: var(--text-secondary);
  font-weight: 500;
  white-space: nowrap; /* 窄屏靠 .ui-table-scroll 横向滚动，表头不折成竖排 */
}
@media (max-width: 767px) {
  .audit-table th,
  .audit-table td {
    padding: 8px 8px;
  }
}
</style>
