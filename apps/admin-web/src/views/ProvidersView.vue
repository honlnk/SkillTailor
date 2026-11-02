<script setup lang="ts">
/**
 * P04-08 Provider 基础管理页：列表与当前指针、保存（不自动切换）、显式切换、
 * 连接测试（真实网络，计量落库为系统归属）与用量视图（final 为空 = 待确定，
 * 绝不显示确定的 0）。页面与响应均不含任何 Key 明文/密文（仅指纹）。
 */
import { computed, onMounted, ref } from 'vue'
import { ApiError } from '@agent-platform/api-client'
import { api } from '../lib/api'

interface RevisionView {
  revision_id: string
  revision_no: number
  base_url: string
  model: string
  timeout_ms: number
  max_retries: number
  has_api_key: boolean
  key_fingerprint?: string | null
  note?: string | null
  created_at?: string | null
}

interface PriceRevisionView {
  price_revision_id: string
  revision_no: number
  model: string
  currency: string
  unit_tokens: number
  input_mode: 'uniform' | 'cache_split'
  input_price?: string | null
  output_price?: string | null
  cache_hit_price?: string | null
  cache_miss_price?: string | null
  note?: string | null
  created_at?: string | null
}

interface ProviderView {
  provider_id: string
  name: string
  kind: string
  config_revisions: RevisionView[]
  price_revisions: PriceRevisionView[]
}

interface CurrentView {
  provider_id: string
  provider_name: string
  provider_revision: RevisionView
  price_revision: PriceRevisionView
}

interface ConnectionTestResult {
  ok: boolean
  basic: { ok: boolean; latency_ms?: number; error_code?: string; usage_reported?: boolean }
  tool_call: { ok: boolean; latency_ms?: number; error_code?: string; tool_choice_mode?: string; function_name?: string }
  tested_at: string
}

interface ConnectionTestResponse {
  revision: RevisionView
  result: ConnectionTestResult
  attribution: string
  recorded_calls: number
}

interface UsageCall {
  call_id: string
  attempt_no: number
  purpose: string
  is_system: boolean
  username?: string | null
  provider_name?: string | null
  model: string
  status: string
  error_code?: string | null
  step_ref?: string | null
  usage: {
    input_tokens?: number | null
    output_tokens?: number | null
    complete: boolean
    issues?: string | null
  }
  amount: {
    currency?: string | null
    final?: string | null
    known?: string | null
    issues?: string | null
  }
  created_at?: string | null
}

interface UsageSummaryItem {
  count: number
  incomplete: number
  final?: string | null
  known?: string | null
}

// ---- 列表与指针 ----
const providers = ref<ProviderView[]>([])
const current = ref<CurrentView | null>(null)
const loadError = ref('')
const loading = ref(true)
const expanded = ref<string | null>(null)

// ---- 表单 ----
const newName = ref('')
const createBusy = ref(false)
const createError = ref('')

const configForm = ref({
  provider_id: '', base_url: '', model: 'deepseek-v4.1-flash',
  timeout_ms: 120000, max_retries: 2, api_key: '', note: '',
})
const configBusy = ref(false)
const configError = ref('')
const configSaved = ref('')

const priceForm = ref({
  provider_id: '', model: 'deepseek-v4.1-flash', currency: 'USD',
  unit_tokens: 1000000, input_mode: 'cache_split' as 'uniform' | 'cache_split',
  input_price: '', output_price: '', cache_hit_price: '', cache_miss_price: '', note: '',
})
const priceBusy = ref(false)
const priceError = ref('')
const priceSaved = ref('')

// ---- 切换 ----
const switchSelection = ref<{ provider_id: string; provider_revision_id: string; price_revision_id: string } | null>(null)
const switchBusy = ref(false)
const switchError = ref('')

// ---- 连接测试 ----
const testingRevisionId = ref('')
const testResult = ref<ConnectionTestResponse | null>(null)
const testError = ref('')

// ---- 用量 ----
const usageCalls = ref<UsageCall[]>([])
const usageSummary = ref<Record<string, UsageSummaryItem>>({})
const usageLoading = ref(false)

function fmtTime(iso?: string | null): string {
  if (!iso) return '—'
  return iso.replace('T', ' ').slice(0, 19)
}

function amountText(amount: UsageCall['amount']): string {
  if (amount.final !== null && amount.final !== undefined) {
    return `${amount.final} ${amount.currency ?? ''}`.trim()
  }
  const known = amount.known !== null && amount.known !== undefined ? `（已知 ≥ ${amount.known}）` : ''
  return `待确定${known}`
}

function summaryText(item: UsageSummaryItem): string {
  if (item.final !== null && item.final !== undefined) return item.final
  return `待确定（已知 ≥ ${item.known ?? '0'}）`
}

function attributionText(call: UsageCall): string {
  return call.is_system ? '系统管理' : (call.username ?? call.call_id.slice(0, 8))
}

async function loadAll() {
  loading.value = true
  loadError.value = ''
  try {
    const body = await api.get<{ providers: ProviderView[]; current: CurrentView }>('/api/admin/providers')
    providers.value = body.providers
    current.value = body.current
    if (!configForm.value.provider_id && body.providers.length) configForm.value.provider_id = body.providers[0].provider_id
    if (!priceForm.value.provider_id && body.providers.length) priceForm.value.provider_id = body.providers[0].provider_id
  } catch (exc) {
    loadError.value = exc instanceof ApiError ? `${exc.status} ${exc.code}` : '加载失败'
  } finally {
    loading.value = false
  }
}

async function loadUsage() {
  usageLoading.value = true
  try {
    const body = await api.get<{ calls: UsageCall[]; summary: Record<string, UsageSummaryItem> }>(
      '/api/admin/model-calls', { limit: 100 })
    usageCalls.value = body.calls
    usageSummary.value = body.summary
  } catch {
    usageCalls.value = []
    usageSummary.value = {}
  } finally {
    usageLoading.value = false
  }
}

async function createProvider() {
  createBusy.value = true
  createError.value = ''
  try {
    await api.post('/api/admin/providers', { name: newName.value, kind: 'deepseek' })
    newName.value = ''
    await loadAll()
  } catch (exc) {
    createError.value = exc instanceof ApiError ? exc.message : '创建失败'
  } finally {
    createBusy.value = false
  }
}

async function saveConfigRevision() {
  configBusy.value = true
  configError.value = ''
  configSaved.value = ''
  try {
    const body: Record<string, unknown> = {
      base_url: configForm.value.base_url,
      model: configForm.value.model,
      timeout_ms: Number(configForm.value.timeout_ms),
      max_retries: Number(configForm.value.max_retries),
      note: configForm.value.note || null,
    }
    if (configForm.value.api_key) body.api_key = configForm.value.api_key
    const resp = await api.post<{ revision: RevisionView; switched: boolean }>(
      `/api/admin/providers/${configForm.value.provider_id}/config-revisions`, body)
    configSaved.value = `已保存修订 #${resp.revision.revision_no}（不自动切换；${
      resp.revision.has_api_key ? `Key 指纹 ${resp.revision.key_fingerprint ?? '—'}` : '未保存 Key'}）`
    configForm.value.api_key = ''
    await loadAll()
  } catch (exc) {
    configError.value = exc instanceof ApiError ? exc.message : '保存失败'
  } finally {
    configBusy.value = false
  }
}

async function savePriceRevision() {
  priceBusy.value = true
  priceError.value = ''
  priceSaved.value = ''
  try {
    const mode = priceForm.value.input_mode
    const body: Record<string, unknown> = {
      model: priceForm.value.model,
      currency: priceForm.value.currency,
      unit_tokens: Number(priceForm.value.unit_tokens),
      input_mode: mode,
      note: priceForm.value.note || null,
      output_price: priceForm.value.output_price || null,
    }
    if (mode === 'uniform') body.input_price = priceForm.value.input_price || null
    else {
      body.cache_hit_price = priceForm.value.cache_hit_price || null
      body.cache_miss_price = priceForm.value.cache_miss_price || null
    }
    const resp = await api.post<{ price_revision: PriceRevisionView; switched: boolean }>(
      `/api/admin/providers/${priceForm.value.provider_id}/price-revisions`, body)
    priceSaved.value = `已保存价格修订 #${resp.price_revision.revision_no}（不自动切换；历史计量金额不变）`
    await loadAll()
  } catch (exc) {
    priceError.value = exc instanceof ApiError ? exc.message : '保存失败'
  } finally {
    priceBusy.value = false
  }
}

function beginSwitch(provider: ProviderView, revision: RevisionView) {
  const matching = provider.price_revisions.filter((p) => p.model === revision.model)
  switchSelection.value = {
    provider_id: provider.provider_id,
    provider_revision_id: revision.revision_id,
    price_revision_id: matching.length ? matching[matching.length - 1].price_revision_id : '',
  }
  switchError.value = ''
}

function switchPriceOptions(providerId: string): PriceRevisionView[] {
  const provider = providers.value.find((p) => p.provider_id === providerId)
  if (!provider || !switchSelection.value) return []
  const revision = provider.config_revisions.find(
    (r) => r.revision_id === switchSelection.value?.provider_revision_id)
  if (!revision) return provider.price_revisions
  return provider.price_revisions.filter((p) => p.model === revision.model)
}

async function confirmSwitch() {
  if (!switchSelection.value) return
  switchBusy.value = true
  switchError.value = ''
  try {
    await api.post('/api/admin/providers/switch', {
      provider_revision_id: switchSelection.value.provider_revision_id,
      price_revision_id: switchSelection.value.price_revision_id,
    })
    switchSelection.value = null
    await loadAll()
  } catch (exc) {
    switchError.value = exc instanceof ApiError ? exc.message : '切换失败'
  } finally {
    switchBusy.value = false
  }
}

async function runTest(provider: ProviderView, revision: RevisionView) {
  testingRevisionId.value = revision.revision_id
  testError.value = ''
  testResult.value = null
  try {
    testResult.value = await api.post<ConnectionTestResponse>(
      `/api/admin/providers/${provider.provider_id}/connection-test`,
      { revision_id: revision.revision_id })
    await loadUsage()
  } catch (exc) {
    testError.value = exc instanceof ApiError ? exc.message : '连接测试失败'
  } finally {
    testingRevisionId.value = ''
  }
}

/** DECIMAL 序列化带尾随零（如 "0.006000000000"），展示时去除但保留原精度语义。 */
function trimPrice(value?: string | null): string {
  if (value === null || value === undefined || value === '') return '—'
  return value.includes('.') ? value.replace(/0+$/, '').replace(/\.$/, '') : value
}

const summaryEntries = computed(() => Object.entries(usageSummary.value))

onMounted(() => {
  void loadAll()
  void loadUsage()
})
</script>

<template>
  <AppFrame app-name="Agent 平台管理台">
    <PageHeader title="Provider 管理" description="模型供应商配置、连接测试、显式切换与用量费用（保存不自动切换；金额为空显示待确定）" />

    <p v-if="loading" class="pv-hint">加载中…</p>
    <p v-else-if="loadError" class="pv-error" role="alert">{{ loadError }}</p>

    <template v-else>
      <!-- 当前指针 -->
      <section v-if="current" class="pv-card">
        <h2 class="pv-section">当前生效（单行指针，切换只影响之后启动的新任务）</h2>
        <table class="pv-table">
          <tbody>
            <tr><th>Provider</th><td>{{ current.provider_name }}</td></tr>
            <tr><th>配置修订</th><td>#{{ current.provider_revision.revision_no }} · {{ current.provider_revision.base_url }} · {{ current.provider_revision.model }}</td></tr>
            <tr><th>Key</th><td>{{ current.provider_revision.has_api_key ? `已保存（指纹 ${current.provider_revision.key_fingerprint ?? '—'}）` : '未保存' }}</td></tr>
            <tr>
              <th>价格修订</th>
              <td>#{{ current.price_revision.revision_no }} · {{ current.price_revision.currency }} / 每 {{ current.price_revision.unit_tokens.toLocaleString() }} tokens ·
                {{ current.price_revision.input_mode === 'cache_split'
                  ? `命中 ${trimPrice(current.price_revision.cache_hit_price)} / 未命中 ${trimPrice(current.price_revision.cache_miss_price)} / 输出 ${trimPrice(current.price_revision.output_price)}`
                  : `输入 ${trimPrice(current.price_revision.input_price)} / 输出 ${trimPrice(current.price_revision.output_price)}` }}
              </td>
            </tr>
          </tbody>
        </table>
      </section>

      <!-- Provider 列表 -->
      <section class="pv-card">
        <h2 class="pv-section">Provider 列表（{{ providers.length }}）</h2>
        <div v-for="p in providers" :key="p.provider_id" class="pv-provider">
          <button type="button" class="pv-provider-head" @click="expanded === p.provider_id ? (expanded = null) : (expanded = p.provider_id)">
            <span class="pv-provider-name">{{ p.name }}</span>
            <span class="pv-meta">{{ p.kind }} · 配置修订 {{ p.config_revisions.length }} · 价格修订 {{ p.price_revisions.length }}</span>
            <span v-if="current?.provider_id === p.provider_id" class="pv-badge">当前</span>
          </button>
          <div v-if="expanded === p.provider_id" class="pv-provider-body">
            <h3 class="pv-subsection">配置修订</h3>
            <table class="pv-table">
              <thead>
                <tr><th>#</th><th>Base URL</th><th>模型</th><th>超时/重试</th><th>Key</th><th>备注</th><th>操作</th></tr>
              </thead>
              <tbody>
                <tr v-for="r in p.config_revisions" :key="r.revision_id">
                  <td>{{ r.revision_no }}</td>
                  <td class="pv-mono">{{ r.base_url }}</td>
                  <td>{{ r.model }}</td>
                  <td>{{ r.timeout_ms / 1000 }}s / {{ r.max_retries }}</td>
                  <td>{{ r.has_api_key ? `指纹 ${r.key_fingerprint ?? '—'}` : '未保存' }}</td>
                  <td>{{ r.note || '—' }}</td>
                  <td class="pv-actions">
                    <AppButton :disabled="!r.has_api_key || testingRevisionId === r.revision_id"
                      @click="runTest(p, r)">
                      {{ testingRevisionId === r.revision_id ? '测试中…' : '连接测试' }}
                    </AppButton>
                    <AppButton type="primary" @click="beginSwitch(p, r)">切换</AppButton>
                  </td>
                </tr>
              </tbody>
            </table>
            <h3 class="pv-subsection">价格修订（不可变；修改价格不改历史计量）</h3>
            <table class="pv-table">
              <thead>
                <tr><th>#</th><th>模型</th><th>币种</th><th>计价单位</th><th>模式</th><th>价格</th><th>备注</th></tr>
              </thead>
              <tbody>
                <tr v-for="pr in p.price_revisions" :key="pr.price_revision_id">
                  <td>{{ pr.revision_no }}</td>
                  <td>{{ pr.model }}</td>
                  <td>{{ pr.currency }}</td>
                  <td>{{ pr.unit_tokens.toLocaleString() }} tokens</td>
                  <td>{{ pr.input_mode === 'cache_split' ? '缓存命中/未命中' : '统一输入' }}</td>
                  <td class="pv-mono">
                    {{ pr.input_mode === 'cache_split'
                      ? `${trimPrice(pr.cache_hit_price)} / ${trimPrice(pr.cache_miss_price)} / 输出 ${trimPrice(pr.output_price)}`
                      : `${trimPrice(pr.input_price)} / 输出 ${trimPrice(pr.output_price)}` }}
                  </td>
                  <td>{{ pr.note || '—' }}</td>
                </tr>
              </tbody>
            </table>
          </div>
        </div>
        <EmptyState v-if="!providers.length" description="还没有 Provider" />
      </section>

      <!-- 表单 -->
      <div class="pv-grid">
        <section class="pv-card">
          <h2 class="pv-section">新建 Provider</h2>
          <form class="pv-form" @submit.prevent="createProvider">
            <label class="pv-field"><span>名称</span><input v-model="newName" required maxlength="64" /></label>
            <p class="pv-hint">类型固定 deepseek（首版仅 DeepSeek 协议）</p>
            <p v-if="createError" class="pv-error" role="alert">{{ createError }}</p>
            <AppButton type="primary" native-type="submit" :disabled="createBusy || !newName">{{ createBusy ? '创建中…' : '创建' }}</AppButton>
          </form>
        </section>

        <section class="pv-card">
          <h2 class="pv-section">保存配置修订（不自动切换）</h2>
          <form class="pv-form" @submit.prevent="saveConfigRevision">
            <label class="pv-field"><span>Provider</span>
              <select v-model="configForm.provider_id" required>
                <option v-for="p in providers" :key="p.provider_id" :value="p.provider_id">{{ p.name }}</option>
              </select>
            </label>
            <label class="pv-field"><span>Base URL</span><input v-model="configForm.base_url" required placeholder="https://api.deepseek.com" /></label>
            <label class="pv-field"><span>模型</span><input v-model="configForm.model" required /></label>
            <div class="pv-row">
              <label class="pv-field"><span>超时（毫秒）</span><input v-model="configForm.timeout_ms" type="number" min="1" max="600000" required /></label>
              <label class="pv-field"><span>最大重试</span><input v-model="configForm.max_retries" type="number" min="0" max="10" required /></label>
            </div>
            <label class="pv-field"><span>API Key（仅本次提交，保存后只显示指纹）</span>
              <input v-model="configForm.api_key" type="password" autocomplete="new-password" minlength="8" placeholder="留空 = 本次不保存 Key" />
            </label>
            <label class="pv-field"><span>备注</span><input v-model="configForm.note" maxlength="255" /></label>
            <p v-if="configError" class="pv-error" role="alert">{{ configError }}</p>
            <p v-if="configSaved" class="pv-ok">{{ configSaved }}</p>
            <AppButton type="primary" native-type="submit" :disabled="configBusy || !configForm.provider_id || !configForm.base_url || !configForm.model">
              {{ configBusy ? '保存中…' : '保存修订' }}
            </AppButton>
          </form>
        </section>

        <section class="pv-card">
          <h2 class="pv-section">保存价格修订（不自动切换）</h2>
          <form class="pv-form" @submit.prevent="savePriceRevision">
            <label class="pv-field"><span>Provider</span>
              <select v-model="priceForm.provider_id" required>
                <option v-for="p in providers" :key="p.provider_id" :value="p.provider_id">{{ p.name }}</option>
              </select>
            </label>
            <label class="pv-field"><span>模型（须与配置修订一致才能切换搭配）</span><input v-model="priceForm.model" required /></label>
            <div class="pv-row">
              <label class="pv-field"><span>币种</span><input v-model="priceForm.currency" maxlength="3" required /></label>
              <label class="pv-field"><span>计价单位（tokens）</span><input v-model="priceForm.unit_tokens" type="number" min="1" required /></label>
            </div>
            <label class="pv-field"><span>输入计价模式</span>
              <select v-model="priceForm.input_mode">
                <option value="cache_split">缓存命中 / 未命中</option>
                <option value="uniform">统一输入价</option>
              </select>
            </label>
            <div class="pv-row">
              <template v-if="priceForm.input_mode === 'cache_split'">
                <label class="pv-field"><span>缓存命中价</span><input v-model="priceForm.cache_hit_price" required /></label>
                <label class="pv-field"><span>缓存未命中价</span><input v-model="priceForm.cache_miss_price" required /></label>
              </template>
              <template v-else>
                <label class="pv-field"><span>输入价</span><input v-model="priceForm.input_price" required /></label>
              </template>
              <label class="pv-field"><span>输出价</span><input v-model="priceForm.output_price" required /></label>
            </div>
            <label class="pv-field"><span>备注</span><input v-model="priceForm.note" maxlength="255" /></label>
            <p v-if="priceError" class="pv-error" role="alert">{{ priceError }}</p>
            <p v-if="priceSaved" class="pv-ok">{{ priceSaved }}</p>
            <AppButton type="primary" native-type="submit" :disabled="priceBusy || !priceForm.provider_id || !priceForm.model">
              {{ priceBusy ? '保存中…' : '保存价格' }}
            </AppButton>
          </form>
        </section>
      </div>

      <!-- 切换确认 -->
      <section v-if="switchSelection" class="pv-card pv-switch">
        <h2 class="pv-section">显式切换当前指针</h2>
        <p class="pv-hint">同 Provider 且模型一致才允许；只影响之后启动的新任务，已固定修订的运行不受影响。</p>
        <label class="pv-field pv-inline"><span>价格修订</span>
          <select v-model="switchSelection.price_revision_id">
            <option v-for="pr in switchPriceOptions(switchSelection.provider_id)" :key="pr.price_revision_id" :value="pr.price_revision_id">
              #{{ pr.revision_no }} · {{ pr.currency }} · {{ pr.input_mode === 'cache_split' ? '缓存分计' : '统一输入' }}
            </option>
          </select>
        </label>
        <p v-if="switchError" class="pv-error" role="alert">{{ switchError }}</p>
        <div class="pv-row">
          <AppButton type="primary" :disabled="switchBusy || !switchSelection.price_revision_id" @click="confirmSwitch">
            {{ switchBusy ? '切换中…' : '确认切换' }}
          </AppButton>
          <AppButton :disabled="switchBusy" @click="switchSelection = null">取消</AppButton>
        </div>
      </section>

      <!-- 连接测试结果 -->
      <section v-if="testResult || testError" class="pv-card">
        <h2 class="pv-section">连接测试结果（真实请求；每次请求计量为系统归属）</h2>
        <p v-if="testError" class="pv-error" role="alert">{{ testError }}</p>
        <template v-else-if="testResult">
          <p class="pv-hint">
            总体 <strong>{{ testResult.result.ok ? '通过' : '未通过' }}</strong> ·
            计量落库 {{ testResult.recorded_calls }} 条（归属系统管理，金额待确定——价格快照未知，绝不显示确定零）
          </p>
          <table class="pv-table">
            <tbody>
              <tr>
                <th>基础响应</th>
                <td>
                  <StatusTag :status="testResult.result.basic.ok ? 'succeeded' : 'failed'" />
                  {{ testResult.result.basic.ok ? `通过 · ${testResult.result.basic.latency_ms ?? '—'} ms` : `失败（${testResult.result.basic.error_code ?? '—'}）` }}
                </td>
              </tr>
              <tr>
                <th>结构化工具调用</th>
                <td>
                  <StatusTag :status="testResult.result.tool_call.ok ? 'succeeded' : 'failed'" />
                  {{ testResult.result.tool_call.ok
                    ? `通过 · ${testResult.result.tool_call.function_name} · 兼容档位 ${testResult.result.tool_call.tool_choice_mode ?? '—'}`
                    : `失败（${testResult.result.tool_call.error_code ?? '—'}）` }}
                </td>
              </tr>
            </tbody>
          </table>
        </template>
      </section>

      <!-- 用量与费用 -->
      <section class="pv-card">
        <h2 class="pv-section">用量与费用（近期模型调用计量）</h2>
        <p v-if="usageLoading" class="pv-hint">加载中…</p>
        <template v-else>
          <div v-if="summaryEntries.length" class="pv-summary">
            <div v-for="[currency, item] of summaryEntries" :key="currency" class="pv-summary-item">
              <strong>{{ currency }}</strong>
              <span>{{ item.count }} 次调用</span>
              <span>不完整 {{ item.incomplete }}</span>
              <span>合计 {{ summaryText(item) }}</span>
            </div>
          </div>
          <EmptyState v-else description="暂无模型调用计量" />
          <table v-if="usageCalls.length" class="pv-table">
            <thead>
              <tr><th>时间</th><th>用途</th><th>归属</th><th>Provider</th><th>模型</th><th>状态</th><th>用量（入/出）</th><th>金额</th></tr>
            </thead>
            <tbody>
              <tr v-for="c in usageCalls" :key="c.call_id">
                <td>{{ fmtTime(c.created_at) }}</td>
                <td>{{ c.purpose }}{{ c.step_ref ? ` · ${c.step_ref}` : '' }}</td>
                <td>{{ attributionText(c) }}</td>
                <td>{{ c.provider_name ?? '—' }}</td>
                <td>{{ c.model }}</td>
                <td>
                  <StatusTag :status="c.status" />
                  {{ c.status }}<template v-if="c.error_code">（{{ c.error_code }}）</template>
                </td>
                <td>
                  <template v-if="c.usage.complete">{{ c.usage.input_tokens ?? '—' }} / {{ c.usage.output_tokens ?? '—' }}</template>
                  <template v-else><span class="pv-warn">不完整</span>{{ c.usage.issues ? `（${c.usage.issues}）` : '' }}</template>
                </td>
                <td :class="{ 'pv-warn': c.amount.final === null || c.amount.final === undefined }">{{ amountText(c.amount) }}</td>
              </tr>
            </tbody>
          </table>
        </template>
      </section>
    </template>
  </AppFrame>
</template>

<style scoped>
.pv-card {
  background: #ffffff;
  border: 1px solid #e5e7eb;
  border-radius: 10px;
  padding: 18px 20px;
  margin-bottom: 16px;
}
.pv-section {
  margin: 0 0 12px;
  font-size: 15px;
}
.pv-subsection {
  margin: 14px 0 8px;
  font-size: 13px;
  color: #6b7280;
}
.pv-hint {
  font-size: 13px;
  color: #6b7280;
}
.pv-error {
  font-size: 13px;
  color: #dc2626;
}
.pv-ok {
  font-size: 13px;
  color: #059669;
}
.pv-warn {
  color: #b45309;
  font-weight: 500;
}
.pv-table {
  width: 100%;
  border-collapse: collapse;
  font-size: 13px;
}
.pv-table th,
.pv-table td {
  text-align: left;
  padding: 8px 10px;
  border-bottom: 1px solid #f0f1f3;
  vertical-align: top;
}
.pv-table thead th {
  color: #6b7280;
  font-weight: 500;
}
.pv-table tbody th {
  color: #6b7280;
  font-weight: 500;
  width: 120px;
}
.pv-mono {
  font-family: ui-monospace, SFMono-Regular, Menlo, monospace;
  font-size: 12px;
  word-break: break-all;
}
.pv-provider {
  border: 1px solid #f0f1f3;
  border-radius: 8px;
  margin-bottom: 10px;
}
.pv-provider-head {
  display: flex;
  gap: 12px;
  align-items: center;
  width: 100%;
  background: none;
  border: none;
  padding: 10px 12px;
  cursor: pointer;
  font-size: 14px;
}
.pv-provider-name {
  font-weight: 600;
}
.pv-meta {
  color: #6b7280;
  font-size: 12px;
}
.pv-badge {
  margin-left: auto;
  background: #ecfdf5;
  color: #047857;
  border-radius: 999px;
  padding: 2px 10px;
  font-size: 12px;
}
.pv-provider-body {
  padding: 0 12px 12px;
}
.pv-actions {
  white-space: nowrap;
  display: flex;
  gap: 6px;
}
.pv-grid {
  display: grid;
  grid-template-columns: repeat(auto-fit, minmax(320px, 1fr));
  gap: 16px;
}
.pv-form {
  display: flex;
  flex-direction: column;
  gap: 10px;
}
.pv-field {
  display: flex;
  flex-direction: column;
  gap: 4px;
  font-size: 13px;
}
.pv-field > span {
  color: #6b7280;
}
.pv-field input,
.pv-field select {
  border: 1px solid #d1d5db;
  border-radius: 6px;
  padding: 7px 9px;
  font-size: 13px;
}
.pv-inline {
  max-width: 420px;
}
.pv-row {
  display: flex;
  gap: 10px;
}
.pv-row .pv-field {
  flex: 1;
}
.pv-summary {
  display: flex;
  flex-wrap: wrap;
  gap: 10px;
  margin-bottom: 14px;
}
.pv-summary-item {
  display: flex;
  gap: 10px;
  border: 1px solid #e5e7eb;
  border-radius: 8px;
  padding: 8px 12px;
  font-size: 13px;
  align-items: baseline;
}
</style>
