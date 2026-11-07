<script setup lang="ts">
/**
 * P09-03 用量费用页筛选完善：按用户/日期/Provider/模型筛选 + 币种卡片下钻，
 * 筛选同时作用于明细与汇总（服务端在全量匹配行上算汇总，不受 limit 影响）。
 * P09-04 明细深化：当时价格快照（调用落库时钉住的单价，与金额同源）、
 * 缓存命中/未命中分类、请求状态细节（尝试号与首字延迟）、完整性原因。
 * 展示规则（P04-07）：final 为 NULL 一律「待确定」，绝不显示确定的零。
 * 不提供充值、扣款或硬配额。
 */
import { computed, onMounted, ref, watch } from 'vue'
import { useRoute } from 'vue-router'
import { ApiError } from '@agent-platform/api-client'
import type {
  AdminModelCallView,
  AdminProviderView,
  AdminUsageSummaryItem,
  AdminUserView,
} from '@agent-platform/api-client'
import { adminApi } from '../lib/api'

const calls = ref<AdminModelCallView[]>([])
const summary = ref<Record<string, AdminUsageSummaryItem>>({})
const modelOptions = ref<string[]>([])
const loading = ref(true)
const loadError = ref('')
const filterNote = ref('')

// 筛选状态（'' = 不筛选）；下拉选项来自用户/Provider 接口与响应内去重模型
// 关联用量入口（P09-06）：用户管理页「查看用量」带 user_id 预置用户筛选
const limit = ref(50)
const routeQueryUser = useRoute().query.user_id
const filterUserId = ref<string>(
  typeof routeQueryUser === 'string' ? routeQueryUser : '')
const filterProviderId = ref('')
const filterModel = ref('')
const filterDateFrom = ref('')
const filterDateTo = ref('')
const filterCurrency = ref('')
const users = ref<AdminUserView[]>([])
const providers = ref<AdminProviderView[]>([])

const hasActiveFilter = computed(() =>
  Boolean(filterUserId.value || filterProviderId.value || filterModel.value
    || filterDateFrom.value || filterDateTo.value || filterCurrency.value))

function fmtTime(iso?: string | null): string {
  if (!iso) return '—'
  return iso.replace('T', ' ').slice(0, 19)
}

function attributionText(call: AdminModelCallView): string {
  return call.is_system ? '系统管理' : (call.username ?? call.call_id.slice(0, 8))
}

/** 金额文案（F5/问题 5 统一规则）：未知费用不是零下界——有已观测可计
 * 部分显示其合计；没有任何已知金额显示"暂无可计金额"；真实零才显示零。 */
function pendingAmountText(known: string | null): string {
  return known !== null
    ? `待确定（已观测可计部分：${known}）`
    : '待确定（暂无可计金额）'
}

function amountText(call: AdminModelCallView): string {
  const { final, known, currency } = call.amount
  if (final !== null) return `${final} ${currency ?? ''}`.trim()
  return pendingAmountText(known)
}

function summaryText(item: AdminUsageSummaryItem): string {
  if (item.final !== null) return item.final
  return pendingAmountText(item.known)
}

/** 计价单位的人类可读形式（价格快照 unit_tokens） */
function unitText(unitTokens: number | null): string {
  if (unitTokens === null) return ''
  if (unitTokens === 1000000) return '百万 tokens'
  if (unitTokens === 1000) return '千 tokens'
  return `${unitTokens} tokens`
}

/** 当时价格（调用落库时钉住的单价）：cache_split 双档输入价，uniform 单价；未计价为 null */
function priceLines(call: AdminModelCallView): { head: string; detail: string } | null {
  const p = call.price
  if (!p.currency) return null
  const unit = unitText(p.unit_tokens)
  const head = `${p.currency}${unit ? ` / ${unit}` : ''}`
  const detail = p.input_mode === 'cache_split'
    ? `命中 ${p.cache_hit_price ?? '—'} / 未命中 ${p.cache_miss_price ?? '—'} · 输出 ${p.output_price ?? '—'}`
    : `输入 ${p.input_price ?? '—'} · 输出 ${p.output_price ?? '—'}`
  return { head, detail }
}

/** 缓存分类：协议上报了命中/未命中拆分才展示（两列都缺失则空） */
function cacheText(call: AdminModelCallView): string {
  const { cache_hit_tokens: hit, cache_miss_tokens: miss } = call.usage
  if (hit === null && miss === null) return ''
  return `缓存命中 ${hit ?? 0} · 未命中 ${miss ?? 0}`
}

/** 请求状态细节：重试过的调用标尝试号，流式调用标首字延迟 */
function requestStateText(call: AdminModelCallView): string {
  const parts: string[] = []
  if (call.attempt_no > 1) parts.push(`第 ${call.attempt_no} 次尝试`)
  if (call.first_chunk_latency_ms !== null) parts.push(`首字 ${call.first_chunk_latency_ms}ms`)
  return parts.join(' · ')
}

/** 汇总标签 ↔ 服务端币种参数：未计价行（无价格快照）两处同用 UNKNOWN 口径 */
function currencyParamOf(label: string): string {
  return label === '未知币种' ? 'UNKNOWN' : label
}

function toggleCurrency(label: string): void {
  const param = currencyParamOf(label)
  filterCurrency.value = filterCurrency.value === param ? '' : param
}

function buildQuery(): Record<string, string | number> {
  return {
    limit: limit.value,
    ...(filterUserId.value ? { user_id: filterUserId.value } : {}),
    ...(filterProviderId.value ? { provider_id: filterProviderId.value } : {}),
    ...(filterModel.value ? { model: filterModel.value } : {}),
    ...(filterDateFrom.value ? { date_from: filterDateFrom.value } : {}),
    ...(filterDateTo.value ? { date_to: filterDateTo.value } : {}),
    ...(filterCurrency.value ? { currency: filterCurrency.value } : {}),
  }
}

async function load() {
  loading.value = true
  loadError.value = ''
  try {
    const body = await adminApi.listModelCalls(buildQuery())
    calls.value = body.calls
    summary.value = body.summary
    modelOptions.value = body.filter_options.models
    // 当前模型不在新选项集时回退到全部，避免留下无行的悬空选择
    if (filterModel.value && !modelOptions.value.includes(filterModel.value)) {
      filterModel.value = ''
    }
  } catch (exc) {
    loadError.value = exc instanceof ApiError ? `${exc.status} ${exc.code}` : '加载失败'
  } finally {
    loading.value = false
  }
}

async function loadFilterOptions() {
  try {
    const [userRows, providerBody] = await Promise.all([
      adminApi.listUsers(),
      adminApi.listProviders(),
    ])
    users.value = userRows
    providers.value = providerBody.providers
  } catch {
    filterNote.value = '筛选选项（用户/Provider）加载失败，可刷新重试'
  }
}

function clearFilters(): void {
  const had = hasActiveFilter.value
  filterUserId.value = ''
  filterProviderId.value = ''
  filterModel.value = ''
  filterDateFrom.value = ''
  filterDateTo.value = ''
  filterCurrency.value = ''
  // watch 在同批修改后触发一次 load；无筛选可清时 watch 不触发，手动补一次
  if (!had) void load()
}

// 任一筛选或行数变化即重新加载（select/date 输入均为原子提交，无逐键请求）
watch(
  [limit, filterUserId, filterProviderId, filterModel, filterDateFrom, filterDateTo, filterCurrency],
  () => void load(),
)

onMounted(() => {
  void loadFilterOptions()
  void load()
})
</script>

<template>
  <PageHeader
    title="用量费用"
    description="模型调用计量与按币种汇总（P09-03：按用户/日期/Provider/模型筛选与币种下钻；不提供充值、扣款或硬配额）"
  />
  <div class="usage-toolbar">
    <label class="usage-filter">
      <span>用户</span>
      <select v-model="filterUserId" class="usage-input" data-test="usage-filter-user">
        <option value="">全部用户</option>
        <option v-for="u in users" :key="u.user_id" :value="u.user_id">{{ u.username }}</option>
      </select>
    </label>
    <label class="usage-filter">
      <span>Provider</span>
      <select v-model="filterProviderId" class="usage-input" data-test="usage-filter-provider">
        <option value="">全部 Provider</option>
        <option v-for="p in providers" :key="p.provider_id" :value="p.provider_id">
          {{ p.name }}
        </option>
      </select>
    </label>
    <label class="usage-filter">
      <span>模型</span>
      <select v-model="filterModel" class="usage-input" data-test="usage-filter-model">
        <option value="">全部模型</option>
        <option v-for="m in modelOptions" :key="m" :value="m">{{ m }}</option>
      </select>
    </label>
    <label class="usage-filter">
      <span>起始日期</span>
      <input
        v-model="filterDateFrom"
        type="date"
        class="usage-input"
        data-test="usage-filter-date-from"
      />
    </label>
    <label class="usage-filter">
      <span>结束日期</span>
      <input
        v-model="filterDateTo"
        type="date"
        class="usage-input"
        data-test="usage-filter-date-to"
      />
    </label>
    <label class="usage-filter">
      <span>行数</span>
      <select v-model="limit" class="usage-input" data-test="usage-limit">
        <option :value="50">50</option>
        <option :value="100">100</option>
        <option :value="200">200</option>
      </select>
    </label>
    <AppButton
      variant="secondary"
      :disabled="loading || !hasActiveFilter"
      data-test="usage-clear"
      @click="clearFilters"
    >
      清除筛选
    </AppButton>
    <AppButton :disabled="loading" @click="load">刷新</AppButton>
  </div>
  <p class="usage-note">
    筛选同时作用于明细与汇总；按用户筛选不含系统调用；日期按 UTC 口径（与计量时间一致）。
    点击币种卡片可下钻该币种。
  </p>
  <p v-if="filterNote" class="usage-hint" data-test="usage-filter-note">{{ filterNote }}</p>

  <p v-if="loading" class="usage-hint">加载中…</p>
  <p v-else-if="loadError" class="usage-error" role="alert" data-test="usage-error">{{ loadError }}</p>
  <template v-else>
    <section class="usage-card">
      <h2 class="usage-section">
        按币种汇总（{{ hasActiveFilter ? '当前筛选合计' : '全量精确合计' }}；final NULL = 待确定）
      </h2>
      <div v-if="Object.keys(summary).length" class="usage-summary">
        <button
          v-for="(item, label) in summary"
          :key="label"
          type="button"
          class="usage-summary-item"
          :class="{ 'usage-summary-item--active': filterCurrency === currencyParamOf(label) }"
          :title="`筛选币种：${label}`"
          data-test="usage-summary-item"
          @click="toggleCurrency(label)"
        >
          <strong>{{ label }}</strong>
          <span>{{ item.count }} 次调用</span>
          <span>不完整 {{ item.incomplete }}</span>
          <span>合计 {{ summaryText(item) }}</span>
        </button>
      </div>
      <EmptyState v-else text="暂无模型调用计量" />
    </section>

    <section class="usage-card">
      <h2 class="usage-section">调用明细（新在前）</h2>
      <EmptyState v-if="!calls.length" text="该筛选范围内没有调用记录" />
      <div v-else class="ui-table-scroll">
      <table class="usage-table" data-test="usage-table">
        <thead>
          <tr>
            <th>时间</th><th>用途</th><th>归属</th><th>Provider</th><th>模型</th>
            <th>请求状态</th><th>用量（入/出）</th><th>当时价格</th><th>金额</th>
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
              <div v-if="requestStateText(c)" class="usage-dim">{{ requestStateText(c) }}</div>
            </td>
            <td>
              <template v-if="c.usage.complete">
                {{ c.usage.input_tokens ?? '—' }} / {{ c.usage.output_tokens ?? '—' }}
                <div v-if="cacheText(c)" class="usage-dim">{{ cacheText(c) }}</div>
              </template>
              <template v-else>
                <span class="usage-warn">不完整</span>
                {{ c.usage.issues ? `（${c.usage.issues}）` : '' }}
              </template>
            </td>
            <td>
              <template v-if="priceLines(c)">
                <div>{{ priceLines(c)?.head }}</div>
                <div class="usage-dim">{{ priceLines(c)?.detail }}</div>
              </template>
              <span v-else class="usage-dim">—</span>
            </td>
            <td :class="{ 'usage-warn': c.amount.final === null }">{{ amountText(c) }}</td>
          </tr>
        </tbody>
      </table>
      </div>
    </section>
  </template>
</template>

<style scoped>
.usage-toolbar {
  display: flex;
  align-items: flex-end;
  flex-wrap: wrap;
  gap: 14px;
  margin: 0 0 8px;
}
.usage-filter {
  display: flex;
  flex-direction: column;
  gap: 4px;
  font-size: 13px;
  color: var(--text-secondary);
}
.usage-input {
  border: 1px solid var(--border-strong);
  border-radius: 6px;
  padding: 5px 9px;
  font-size: 13px;
  background: var(--card-bg);
}
.usage-note {
  margin: 0 0 16px;
  font-size: 12px;
  color: var(--text-faint);
}
.usage-card {
  background: var(--card-bg);
  border: 1px solid var(--border);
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
  gap: 12px;
}
.usage-summary-item {
  display: flex;
  flex-direction: column;
  align-items: flex-start;
  gap: 2px;
  padding: 8px 14px;
  font-size: 13px;
  color: var(--text-secondary);
  background: var(--panel-bg);
  border: 1px solid var(--border);
  border-radius: 8px;
  cursor: pointer;
}
.usage-summary-item:hover {
  border-color: var(--accent);
}
.usage-summary-item--active {
  border-color: var(--accent);
  background: var(--accent-bg);
}
.usage-summary-item strong {
  font-size: 14px;
  color: var(--text);
}
.usage-hint {
  font-size: 13px;
  color: var(--text-secondary);
}
.usage-error {
  font-size: 13px;
  color: var(--danger);
}
.usage-warn {
  color: var(--warn-badge-text);
  font-weight: 500;
}
.usage-dim {
  color: var(--text-secondary);
  font-size: 12px;
}
.usage-table {
  width: 100%;
  border-collapse: collapse;
  font-size: 13px;
  min-width: 980px; /* 9 列：窄屏局部横滚，金额列不被挤断 */
}
.usage-table th,
.usage-table td {
  text-align: left;
  padding: 8px 10px;
  border-bottom: 1px solid var(--divider);
  vertical-align: top;
  /* 窄屏靠 .ui-table-scroll 横向滚动；单元格不折行，避免金额/时间被压成多行 */
  white-space: nowrap;
}
.usage-table thead th {
  color: var(--text-secondary);
  font-weight: 500;
  white-space: nowrap;
}

/* ---- <1024 管理台窄屏（P10-06）：筛选与卡片内边距收紧 ---- */
@media (max-width: 1023px) {
  .usage-toolbar {
    gap: 10px;
  }
  .usage-input {
    width: 160px;
  }
  .usage-card {
    padding: 14px 12px;
  }
}
@media (max-width: 767px) {
  .usage-filter,
  .usage-input {
    width: 100%;
  }
  .usage-input {
    min-height: var(--touch-target);
  }
}
</style>
