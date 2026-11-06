<script setup lang="ts">
/**
 * P04-08 Provider 基础管理页：列表与当前指针、保存（不自动切换）、显式切换、
 * 连接测试（真实网络，计量落库为系统归属）。页面与响应均不含任何 Key
 * 明文/密文（仅指纹）。P09-01 迁移至 AdminApi 与契约类型，用量视图拆分至 UsageView。
 */
import { onMounted, ref } from 'vue'
import { ApiError } from '@agent-platform/api-client'
import type {
  AdminConnectionTestResult,
  AdminCurrentSelection,
  AdminPriceRevision,
  AdminProviderRevision,
  AdminProviderView,
} from '@agent-platform/api-client'
import { adminApi } from '../lib/api'


// ---- 列表与指针 ----
const providers = ref<AdminProviderView[]>([])
const current = ref<AdminCurrentSelection | null>(null)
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
const testResult = ref<AdminConnectionTestResult | null>(null)
const testError = ref('')
// 被测修订上下文（P09-02：结果卡片标明测的是哪个 Provider 的哪个修订）
const testSubject = ref('')

// 用量与费用视图已拆分至 UsageView（P09-01 独立模块页）





async function loadAll() {
  loading.value = true
  loadError.value = ''
  try {
    const body = await adminApi.listProviders()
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


async function createProvider() {
  createBusy.value = true
  createError.value = ''
  try {
    await adminApi.createProvider({ name: newName.value, kind: 'deepseek' })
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
    const resp = await adminApi.saveConfigRevision(configForm.value.provider_id, {
      base_url: configForm.value.base_url,
      model: configForm.value.model,
      timeout_ms: Number(configForm.value.timeout_ms),
      max_retries: Number(configForm.value.max_retries),
      note: configForm.value.note || null,
      ...(configForm.value.api_key ? { api_key: configForm.value.api_key } : {}),
    })
    configSaved.value = `已保存修订 #${resp.revision.revision_no}（不自动切换，旧任务保持原配置；${
      resp.revision.has_api_key ? `Key 指纹 ${resp.revision.key_fingerprint ?? '—'}` : '该修订未保存 Key'}）`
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
    const resp = await adminApi.savePriceRevision(priceForm.value.provider_id, {
      model: priceForm.value.model,
      currency: priceForm.value.currency,
      unit_tokens: Number(priceForm.value.unit_tokens),
      input_mode: mode,
      note: priceForm.value.note || null,
      output_price: priceForm.value.output_price || null,
      ...(mode === 'uniform'
        ? { input_price: priceForm.value.input_price || null }
        : {
            cache_hit_price: priceForm.value.cache_hit_price || null,
            cache_miss_price: priceForm.value.cache_miss_price || null,
          }),
    })
    priceSaved.value = `已保存价格修订 #${resp.price_revision.revision_no}（不自动切换，旧任务保持原配置；历史计量金额不变）`
    await loadAll()
  } catch (exc) {
    priceError.value = exc instanceof ApiError ? exc.message : '保存失败'
  } finally {
    priceBusy.value = false
  }
}

function beginSwitch(provider: AdminProviderView, revision: AdminProviderRevision) {
  const matching = provider.price_revisions.filter((p) => p.model === revision.model)
  switchSelection.value = {
    provider_id: provider.provider_id,
    provider_revision_id: revision.revision_id,
    price_revision_id: matching.length ? matching[matching.length - 1].price_revision_id : '',
  }
  switchError.value = ''
}

function switchPriceOptions(providerId: string): AdminPriceRevision[] {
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
    await adminApi.switchSelection({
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

async function runTest(provider: AdminProviderView, revision: AdminProviderRevision) {
  testingRevisionId.value = revision.revision_id
  testError.value = ''
  testResult.value = null
  testSubject.value = `${provider.name} 修订 #${revision.revision_no}（${revision.model}）`
  try {
    testResult.value = await adminApi.runConnectionTest(provider.provider_id, {
      revision_id: revision.revision_id,
    })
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

/** ISO 时间 → 本地可读（页内统一格式，与 UsageView 一致）。 */
function fmtTime(iso?: string | null): string {
  if (!iso) return '—'
  return iso.replace('T', ' ').slice(0, 19)
}

onMounted(loadAll)

</script>

<template>
  <div>
    <PageHeader title="模型配置" description="Provider 配置修订、连接测试与显式切换（保存不自动切换；Key 只见指纹）" />

    <p v-if="loading" class="pv-hint">加载中…</p>
    <p v-else-if="loadError" class="pv-error" role="alert">{{ loadError }}</p>

    <template v-else>
      <!-- 当前指针 -->
      <section v-if="current" class="pv-card">
        <h2 class="pv-section">当前生效（单行指针，切换只影响之后启动的新任务）</h2>
        <div class="ui-table-scroll">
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
        </div>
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
            <div class="ui-table-scroll">
              <table class="pv-table pv-table--wide">
                <thead>
                  <tr><th>#</th><th>Base URL</th><th>模型</th><th>超时/重试</th><th>Key</th><th>备注</th><th>创建时间</th><th>操作</th></tr>
                </thead>
                <tbody>
                  <tr v-for="r in p.config_revisions" :key="r.revision_id">
                    <td>{{ r.revision_no }}</td>
                    <td class="pv-mono">{{ r.base_url }}</td>
                    <td>{{ r.model }}</td>
                    <td>{{ r.timeout_ms / 1000 }}s / {{ r.max_retries }}</td>
                    <td>{{ r.has_api_key ? `指纹 ${r.key_fingerprint ?? '—'}` : '未保存' }}</td>
                    <td>{{ r.note || '—' }}</td>
                    <td class="pv-dim">{{ fmtTime(r.created_at) }}</td>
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
            </div>
            <h3 class="pv-subsection">价格修订（不可变；修改价格不改历史计量）</h3>
            <div class="ui-table-scroll">
              <table class="pv-table pv-table--wide">
                <thead>
                  <tr><th>#</th><th>模型</th><th>币种</th><th>计价单位</th><th>模式</th><th>价格</th><th>备注</th><th>创建时间</th></tr>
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
                    <td class="pv-dim">{{ fmtTime(pr.created_at) }}</td>
                  </tr>
                </tbody>
              </table>
            </div>
          </div>
        </div>
        <EmptyState v-if="!providers.length" text="还没有 Provider" hint="先用下方表单创建一个。" />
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
              <input v-model="configForm.api_key" type="password" autocomplete="new-password" minlength="8" placeholder="留空 = 该修订不带 Key" />
            </label>
            <p class="pv-hint">每个修订独立保存 Key（不继承上一修订）；替换 Key = 保存带新 Key 的新修订后显式切换。</p>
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
        <p v-if="testError" class="pv-error" role="alert">{{ testSubject ? `被测 ${testSubject}：` : '' }}{{ testError }}</p>
        <template v-else-if="testResult">
          <p class="pv-hint">
            被测 <strong>{{ testSubject }}</strong> ·
            测试时间 {{ fmtTime(testResult.tested_at) }} ·
            总体 <strong>{{ testResult.result.ok ? '通过' : '未通过' }}</strong> ·
            计量落库 {{ testResult.recorded_calls }} 条（归属系统管理，金额待确定——价格快照未知，绝不显示确定零）
          </p>
          <div class="ui-table-scroll">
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
          </div>
        </template>
      </section>

    </template>
  </div>
</template>

<style scoped>
.pv-card {
  background: var(--card-bg);
  border: 1px solid var(--border);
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
  color: var(--text-secondary);
}
.pv-hint {
  font-size: 13px;
  color: var(--text-secondary);
}
.pv-error {
  font-size: 13px;
  color: var(--danger);
}
.pv-ok {
  font-size: 13px;
  color: var(--success);
}
.pv-warn {
  color: var(--warn-badge-text);
  font-weight: 500;
}
.pv-table {
  width: 100%;
  border-collapse: collapse;
  font-size: 13px;
}
.pv-table--wide {
  min-width: 780px; /* 修订表 8 列：窄屏由 .ui-table-scroll 局部横滚 */
}
.pv-table--wide th,
.pv-table--wide td {
  white-space: nowrap;
}
.pv-table th,
.pv-table td {
  text-align: left;
  padding: 8px 10px;
  border-bottom: 1px solid var(--divider);
  vertical-align: top;
}
.pv-table thead th {
  color: var(--text-secondary);
  font-weight: 500;
  white-space: nowrap; /* 窄屏靠 .ui-table-scroll 横向滚动，表头不折成竖排 */
}
.pv-table tbody th {
  color: var(--text-secondary);
  font-weight: 500;
  width: 120px;
  white-space: nowrap;
}
.pv-mono {
  font-family: ui-monospace, SFMono-Regular, Menlo, monospace;
  font-size: 12px;
  word-break: break-all;
}
.pv-dim {
  color: var(--text-secondary);
  white-space: nowrap;
}
.pv-provider {
  border: 1px solid var(--divider);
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
  color: var(--text-secondary);
  font-size: 12px;
}
.pv-badge {
  margin-left: auto;
  background: var(--success-bg);
  color: var(--success-text);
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
  color: var(--text-secondary);
}
.pv-field input,
.pv-field select {
  border: 1px solid var(--border-strong);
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
  border: 1px solid var(--border);
  border-radius: 8px;
  padding: 8px 12px;
  font-size: 13px;
  align-items: baseline;
}

/* ---- <1024 管理台窄屏（P10-06）：表单双列收为单列，操作行允许换行 ---- */
@media (max-width: 1023px) {
  .pv-grid {
    grid-template-columns: 1fr;
  }
  .pv-card {
    padding: 14px 12px;
  }
  .pv-provider-head {
    flex-wrap: wrap;
    gap: 8px;
  }
  .pv-actions {
    flex-wrap: wrap;
  }
}
@media (max-width: 767px) {
  .pv-row {
    flex-direction: column;
    gap: 8px;
  }
  .pv-field input,
  .pv-field select,
  .pv-field textarea {
    min-height: var(--touch-target);
  }
  .pv-inline {
    max-width: none;
  }
  .pv-summary-item {
    flex: 1 1 100%;
  }
}
</style>
