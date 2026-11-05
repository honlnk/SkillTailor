<script setup lang="ts">
/**
 * P09-01 用量费用页骨架：从 ProvidersView 拆出的独立页——按币种汇总 +
 * 近期调用明细。展示规则（P04-07）：final 为 NULL 一律「待确定」，绝不
 * 显示确定的零；不完整用量带原因清单。按用户/Provider/模型的筛选与
 * 服务端筛选参数在 P09-03 深化（当前 API 为 limit 近期行）。
 */
import { onMounted, ref } from 'vue'
import { ApiError } from '@agent-platform/api-client'
import type {
  AdminModelCallView,
  AdminUsageSummaryItem,
} from '@agent-platform/api-client'
import { adminApi } from '../lib/api'

const calls = ref<AdminModelCallView[]>([])
const summary = ref<Record<string, AdminUsageSummaryItem>>({})
const loading = ref(true)
const loadError = ref('')
const limit = ref(50)

function fmtTime(iso?: string | null): string {
  if (!iso) return '—'
  return iso.replace('T', ' ').slice(0, 19)
}

function attributionText(call: AdminModelCallView): string {
  return call.is_system ? '系统管理' : (call.username ?? call.call_id.slice(0, 8))
}

function amountText(call: AdminModelCallView): string {
  const { final, known, currency } = call.amount
  if (final !== null) return `${final} ${currency ?? ''}`.trim()
  const knownPart = known !== null ? `（已知 ≥ ${known}）` : ''
  return `待确定${knownPart}`
}

function summaryText(item: AdminUsageSummaryItem): string {
  if (item.final !== null) return item.final
  return `待确定（已知 ≥ ${item.known ?? '0'}）`
}

async function load() {
  loading.value = true
  loadError.value = ''
  try {
    const body = await adminApi.listModelCalls({ limit: limit.value })
    calls.value = body.calls
    summary.value = body.summary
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
    title="用量费用"
    description="模型调用计量与按币种汇总（P09-03 完成按用户/日期/Provider/模型筛选；不提供充值、扣款或硬配额）"
  />
  <div class="usage-toolbar">
    <label class="usage-filter">
      <span>行数</span>
      <select v-model="limit" class="usage-input" data-test="usage-limit">
        <option :value="50">50</option>
        <option :value="100">100</option>
        <option :value="200">200</option>
      </select>
    </label>
    <AppButton :disabled="loading" @click="load">刷新</AppButton>
  </div>

  <p v-if="loading" class="usage-hint">加载中…</p>
  <p v-else-if="loadError" class="usage-error" role="alert" data-test="usage-error">{{ loadError }}</p>
  <template v-else>
    <section class="usage-card">
      <h2 class="usage-section">按币种汇总（全量精确合计；final NULL = 待确定）</h2>
      <div v-if="Object.keys(summary).length" class="usage-summary">
        <div
          v-for="(item, currency) in summary"
          :key="currency"
          class="usage-summary-item"
          data-test="usage-summary-item"
        >
          <strong>{{ currency }}</strong>
          <span>{{ item.count }} 次调用</span>
          <span>不完整 {{ item.incomplete }}</span>
          <span>合计 {{ summaryText(item) }}</span>
        </div>
      </div>
      <EmptyState v-else text="暂无模型调用计量" />
    </section>

    <section class="usage-card">
      <h2 class="usage-section">近期调用明细（新在前）</h2>
      <EmptyState v-if="!calls.length" text="近期没有调用记录" />
      <table v-else class="usage-table" data-test="usage-table">
        <thead>
          <tr>
            <th>时间</th><th>用途</th><th>归属</th><th>Provider</th><th>模型</th>
            <th>状态</th><th>用量（入/出）</th><th>金额</th>
          </tr>
        </thead>
        <tbody>
          <tr v-for="c in calls" :key="c.call_id">
            <td>{{ fmtTime(c.created_at) }}</td>
            <td>{{ c.purpose }}</td>
            <td>{{ attributionText(c) }}</td>
            <td>{{ c.provider_name ?? '—' }}</td>
            <td>{{ c.model }}</td>
            <td>
              <StatusTag :status="c.status" />
              {{ c.status }}<template v-if="c.error_code">（{{ c.error_code }}）</template>
            </td>
            <td>
              <template v-if="c.usage.complete">
                {{ c.usage.input_tokens ?? '—' }} / {{ c.usage.output_tokens ?? '—' }}
              </template>
              <template v-else>
                <span class="usage-warn">不完整</span>
                {{ c.usage.issues ? `（${c.usage.issues}）` : '' }}
              </template>
            </td>
            <td :class="{ 'usage-warn': c.amount.final === null }">{{ amountText(c) }}</td>
          </tr>
        </tbody>
      </table>
    </section>
  </template>
</template>

<style scoped>
.usage-toolbar {
  display: flex;
  align-items: flex-end;
  gap: 14px;
  margin: 0 0 16px;
}
.usage-filter {
  display: flex;
  flex-direction: column;
  gap: 4px;
  font-size: 13px;
  color: #6b7280;
}
.usage-input {
  border: 1px solid #d1d5db;
  border-radius: 6px;
  padding: 5px 9px;
  font-size: 13px;
  background: #ffffff;
}
.usage-card {
  background: #ffffff;
  border: 1px solid #e5e7eb;
  border-radius: 10px;
  padding: 18px 20px;
  margin-bottom: 16px;
}
.usage-section {
  margin: 0 0 12px;
  font-size: 15px;
}
.usage-summary {
  display: flex;
  flex-wrap: wrap;
  gap: 24px;
}
.usage-summary-item {
  display: flex;
  flex-direction: column;
  gap: 2px;
  font-size: 13px;
  color: #6b7280;
}
.usage-summary-item strong {
  font-size: 14px;
  color: #111827;
}
.usage-hint {
  font-size: 13px;
  color: #6b7280;
}
.usage-error {
  font-size: 13px;
  color: #dc2626;
}
.usage-warn {
  color: #b45309;
  font-weight: 500;
}
.usage-table {
  width: 100%;
  border-collapse: collapse;
  font-size: 13px;
}
.usage-table th,
.usage-table td {
  text-align: left;
  padding: 8px 10px;
  border-bottom: 1px solid #f0f1f3;
  vertical-align: top;
}
.usage-table thead th {
  color: #6b7280;
  font-weight: 500;
}
</style>
