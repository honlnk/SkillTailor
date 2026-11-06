<script setup lang="ts">
/**
 * 运行记录页面（P07-08）：跨技能的运行列表与详情。
 * - 列表 = GET /runs（本人全部技能运行，新在前；状态/模式/版本来自运行
 *   自带快照——技能可能已删除，历史仍可查）；
 * - 详情 = GET /runs/{id}（技能运行分支）：状态/模式/版本/输入/命中路径/
 *   步骤与错误；等待中（waiting_user）返回原问题并可就地作答（经对话
 *   问题端点，答案语义与对话内一致：提交即恢复执行）；
 * - 重新执行 = 以原输入与模式再次创建运行（新运行，不复用旧行）；技能已
 *   删除或流程含用户交互时如实报错；
 * - 非终态运行轮询刷新（1500ms，上限 200 次约 5 分钟；长时间无进展提示
 *   确认后台 Worker 是否在运行）。
 */
import { computed, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { ApiError } from '@agent-platform/api-client'
import type { SkillRunDetail, SkillRunItem } from '@agent-platform/api-client'
import IconNav from '../components/workspace/IconNav.vue'
import { userApi } from '../lib/api'
import { useListDrawer } from '../lib/listDrawer'
import { useChatStore } from '../stores/chat'

const TERMINAL_STATUSES = new Set(['succeeded', 'failed', 'cancelled'])
const MAX_POLL_ATTEMPTS = 200

const STATUS_LABELS: Record<string, string> = {
  queued: '排队中',
  running: '执行中',
  waiting_user: '等待回答',
  succeeded: '已完成',
  failed: '失败',
  cancelled: '已取消',
}

const NODE_TYPE_LABELS: Record<string, string> = {
  tool: '工具',
  condition: '条件',
  ask_user: '询问',
  output: '输出',
}

const chat = useChatStore()
const route = useRoute()
const router = useRouter()

const runs = ref<SkillRunItem[]>([])
const loading = ref(false)
const listError = ref<string | null>(null)
const selectedRunId = ref<string | null>(null)

const detail = ref<SkillRunDetail | null>(null)
const detailLoading = ref(false)
const detailError = ref<string | null>(null)
const actionError = ref<string | null>(null)
const rerunning = ref(false)
const answerValue = ref('')
const answering = ref(false)

let pollTimer: ReturnType<typeof setTimeout> | null = null
let pollAttempts = 0

function stopPolling(): void {
  if (pollTimer !== null) {
    clearTimeout(pollTimer)
    pollTimer = null
  }
  pollAttempts = 0
}

const isTerminal = computed(() =>
  detail.value !== null && TERMINAL_STATUSES.has(detail.value.status))

async function loadList(): Promise<void> {
  loading.value = true
  listError.value = null
  try {
    const result = await userApi.myRuns()
    runs.value = result.runs
  } catch (err) {
    listError.value = err instanceof ApiError ? err.message : '运行列表加载失败'
  } finally {
    loading.value = false
  }
}

async function loadDetail(runId: string): Promise<void> {
  selectedRunId.value = runId
  detail.value = null
  detailError.value = null
  actionError.value = null
  answerValue.value = ''
  stopPolling()
  detailLoading.value = true
  try {
    detail.value = await userApi.skillRunDetailGlobal(runId)
    if (!TERMINAL_STATUSES.has(detail.value.status)) schedulePoll(runId)
  } catch (err) {
    detailError.value = err instanceof ApiError ? err.message : '运行详情加载失败'
  } finally {
    detailLoading.value = false
  }
}

function schedulePoll(runId: string): void {
  stopPolling()
  pollTimer = setTimeout(async () => {
    try {
      const fresh = await userApi.skillRunDetailGlobal(runId)
      detail.value = fresh
      if (TERMINAL_STATUSES.has(fresh.status)) {
        void loadList()
        return
      }
    } catch {
      // 网络抖动：继续下一轮轮询，由上限兜底
    }
    pollAttempts += 1
    if (pollAttempts >= MAX_POLL_ATTEMPTS) return
    schedulePoll(runId)
  }, 1500)
}

function select(runId: string): void {
  if (runId === selectedRunId.value) return
  void router.replace({ name: 'runs', params: { runId } })
  void loadDetail(runId)
}

// ---- 响应式（P10-06）：<1024 列表转抽屉；选中后详情全宽并可回列表 ----
const { viewport, listOpen, navOpen, openList, closeList, openNav, closeOverlay } =
  useListDrawer()

const listVisible = computed(() =>
  !viewport.isNarrow.value || selectedRunId.value === null || listOpen.value)

function selectFromList(runId: string): void {
  select(runId)
  closeList()
}

/** 等待中运行就地作答：经对话问题端点（提交即恢复执行，与对话内一致）。 */
async function submitAnswer(): Promise<void> {
  const current = detail.value
  const question = current?.open_question
  if (!current || !question || answering.value) return
  const answer = answerValue.value.trim()
  if (!answer) {
    actionError.value = '请填写答案'
    return
  }
  if (!current.conversation_id) {
    actionError.value = '该运行没有对话上下文，请在对话中回答'
    return
  }
  answering.value = true
  actionError.value = null
  try {
    await userApi.submitAnswer(current.conversation_id, question.question_id, answer)
    answerValue.value = ''
    await loadDetail(current.run_id)
  } catch (err) {
    actionError.value = err instanceof ApiError ? err.message : '答案提交失败'
  } finally {
    answering.value = false
  }
}

/** 重新执行：以原输入与模式创建新运行（不复用旧行）。 */
async function rerun(): Promise<void> {
  const current = detail.value
  if (!current || rerunning.value) return
  if (!current.skill_id) {
    actionError.value = '技能已删除，无法重新执行'
    return
  }
  rerunning.value = true
  actionError.value = null
  try {
    const created = await userApi.createSkillRun(
      current.skill_id, current.inputs ?? {}, current.mode)
    await loadList()
    select(created.run_id)
  } catch (err) {
    actionError.value = err instanceof ApiError ? err.message : '重新执行失败'
  } finally {
    rerunning.value = false
  }
}

function statusLabel(status: string): string {
  return STATUS_LABELS[status] ?? status
}

function modeLabel(mode: string): string {
  return mode === 'trial' ? '试运行' : '正式'
}

function versionText(item: { source: string | null; revision_no: number | null }): string {
  if (item.source === 'draft') return '草稿快照'
  if (item.revision_no !== null) return `修订 ${item.revision_no}`
  return '版本未知'
}

function timeText(iso: string | null): string {
  if (!iso) return ''
  const date = new Date(iso.endsWith('Z') || iso.includes('+') ? iso : `${iso}Z`)
  if (Number.isNaN(date.getTime())) return ''
  return date.toLocaleString('zh-CN', {
    month: 'numeric', day: 'numeric', hour: '2-digit', minute: '2-digit',
  })
}

const questionChoices = computed<string[] | null>(() => {
  const options = detail.value?.open_question?.options
  const choices = (options as { choices?: string[] } | null | undefined)?.choices
  return Array.isArray(choices) && choices.length > 0 ? choices : null
})

onMounted(async () => {
  chat.nav = 'runs'
  await loadList()
  const target = route.params.runId
  if (typeof target === 'string' && target.length > 0) {
    void loadDetail(target)
  }
})

watch(
  () => route.params.runId,
  (target) => {
    if (route.name !== 'runs') return
    const id = typeof target === 'string' && target.length > 0 ? target : null
    if (id === null) {
      selectedRunId.value = null
      detail.value = null
      stopPolling()
    } else if (id !== selectedRunId.value) {
      void loadDetail(id)
    }
  },
)

onBeforeUnmount(stopPolling)
</script>

<template>
  <div
    class="runs-page"
    :class="{
      'runs-page--narrow': viewport.isNarrow.value,
      'runs-page--list-open': listVisible && viewport.isNarrow.value,
      'runs-page--nav-open': navOpen,
    }"
  >
    <IconNav v-model="chat.nav" />
    <div
      v-if="(listOpen || navOpen) && viewport.isNarrow.value && (navOpen || selectedRunId !== null)"
      class="runs-page__backdrop"
      aria-hidden="true"
      @click="closeOverlay"
    ></div>
    <aside v-show="listVisible" class="runs-side" :class="{ 'runs-side--drawer': viewport.isNarrow.value && listOpen }">
      <header class="runs-side__header">
        <button
          v-if="viewport.isMobile.value"
          type="button"
          class="runs-side__nav"
          title="导航"
          aria-label="打开导航"
          aria-controls="main-nav"
          :aria-expanded="navOpen"
          @click="openNav"
        >
          <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" aria-hidden="true">
            <path d="M4 6h16M4 12h10M4 18h16" />
          </svg>
        </button>
        <span class="runs-side__title">运行记录</span>
        <span class="runs-side__count">{{ runs.length }}</span>
      </header>
      <div class="runs-side__list" role="list">
        <button
          v-for="item in runs"
          :key="item.run_id"
          type="button"
          role="listitem"
          class="runs-side__item"
          :class="{ 'runs-side__item--active': item.run_id === selectedRunId }"
          @click="selectFromList(item.run_id)"
        >
          <div class="runs-side__item-row">
            <span class="runs-side__item-name">{{ item.skill_name ?? '（技能已删除）' }}</span>
            <span class="runs-side__badge" :class="`runs-side__badge--${item.status}`">
              {{ statusLabel(item.status) }}
            </span>
          </div>
          <div class="runs-side__item-row runs-side__item-sub">
            <span class="runs-side__meta">{{ modeLabel(item.mode) }} · {{ versionText(item) }}</span>
            <span class="runs-side__time">{{ timeText(item.created_at) }}</span>
          </div>
        </button>
        <p v-if="!loading && listError" class="runs-side__error">{{ listError }}</p>
        <p v-else-if="!loading && runs.length === 0" class="runs-side__empty">
          还没有技能运行——在对话中运行技能或在技能页发起试运行
        </p>
      </div>
    </aside>

    <section class="runs-main" aria-label="运行详情">
      <div v-if="viewport.isNarrow.value" class="runs-main__mobile-bar">
        <button type="button" class="runs-main__back" @click="openList">
          <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">
            <path d="m15 6-6 6 6 6" />
          </svg>
          列表
        </button>
      </div>
      <div v-if="!selectedRunId" class="runs-main__placeholder">
        <p class="runs-main__hint">选择左侧运行查看模式、版本、输入、路径、步骤与错误</p>
      </div>
      <div v-else-if="detailLoading" class="runs-main__placeholder">
        <p class="runs-main__hint">正在加载运行详情…</p>
      </div>
      <div v-else-if="detailError" class="runs-main__placeholder">
        <p class="runs-main__hint">{{ detailError }}</p>
      </div>
      <div v-else-if="detail" class="runs-main__content">
        <header class="runs-main__header">
          <div class="runs-main__heading">
            <h1 class="runs-main__name">{{ detail.snapshot.skill_name ?? '（技能已删除）' }}</h1>
            <span class="runs-main__badge" :class="`runs-main__badge--${detail.status}`">
              {{ statusLabel(detail.status) }}
            </span>
            <span class="runs-main__chip">{{ modeLabel(detail.mode) }}</span>
            <span class="runs-main__chip">{{ versionText(detail) }}</span>
          </div>
          <div class="runs-main__actions">
            <button
              type="button"
              class="runs-main__action"
              :disabled="rerunning || !detail.skill_id"
              :title="detail.skill_id ? '以原输入与模式创建新运行' : '技能已删除，无法重新执行'"
              @click="rerun"
            >重新执行</button>
          </div>
        </header>

        <p v-if="actionError" class="runs-main__note runs-main__note--error">{{ actionError }}</p>

        <section
          v-if="detail.status === 'waiting_user' && detail.open_question"
          class="runs-main__section runs-main__question"
          aria-label="等待回答的问题"
        >
          <h2 class="runs-main__section-title">等待你回答</h2>
          <p class="runs-main__question-text">{{ detail.open_question.question }}</p>
          <form class="runs-main__answer" @submit.prevent="submitAnswer">
            <select
              v-if="questionChoices"
              v-model="answerValue"
              class="runs-main__answer-input"
              aria-label="选择答案"
            >
              <option value="" disabled>请选择</option>
              <option v-for="choice in questionChoices" :key="choice" :value="choice">
                {{ choice }}
              </option>
            </select>
            <input
              v-else
              v-model="answerValue"
              class="runs-main__answer-input"
              type="text"
              maxlength="2000"
              aria-label="填写答案"
              placeholder="填写答案"
            />
            <button type="submit" class="runs-main__action" :disabled="answering">提交答案</button>
          </form>
          <p class="runs-main__note">提交后运行继续执行；答案也可在对话中提交。</p>
        </section>

        <section v-if="!isTerminal" class="runs-main__section runs-main__waiting">
          运行进行中（含排队与运行时间；长时间无进展请确认后台 Worker 是否在运行）
        </section>

        <div class="runs-main__body">
          <section class="runs-main__section" aria-label="输入">
            <h2 class="runs-main__section-title">输入</h2>
            <pre class="runs-main__code">{{ JSON.stringify(detail.inputs ?? {}, null, 2) }}</pre>
          </section>

          <section class="runs-main__section" aria-label="命中路径">
            <h2 class="runs-main__section-title">命中路径</h2>
            <div class="runs-main__path">
              <template v-if="detail.executed_path.length > 0">
                <span v-for="(nodeId, index) in detail.executed_path" :key="`${nodeId}-${index}`" class="runs-main__path-item">
                  <span v-if="index > 0" class="runs-main__path-arrow" aria-hidden="true">→</span>
                  {{ nodeId }}
                </span>
              </template>
              <span v-else class="runs-main__path-empty">尚无执行路径</span>
            </div>
          </section>

          <section class="runs-main__section" aria-label="步骤">
            <h2 class="runs-main__section-title">步骤</h2>
            <div class="ui-table-scroll">
              <table class="runs-main__steps">
                <thead>
                  <tr>
                    <th>顺序</th><th>节点</th><th>类型</th><th>状态</th><th>输入摘要</th><th>输出摘要</th><th>错误</th>
                  </tr>
                </thead>
                <tbody>
                  <tr v-for="(step, index) in detail.steps" :key="`${step.node_id}-${index}`">
                    <td>{{ index + 1 }}</td>
                    <td>{{ step.node_id }}</td>
                    <td>{{ NODE_TYPE_LABELS[step.node_type] ?? step.node_type }}</td>
                    <td>{{ statusLabel(step.status) }}</td>
                    <td class="runs-main__cell-summary">{{ step.input_summary ?? '—' }}</td>
                    <td class="runs-main__cell-summary">{{ step.output_summary ?? '—' }}</td>
                    <td class="runs-main__cell-summary runs-main__cell-error">
                      {{ step.error ? (step.error.message ?? step.error.code) : '—' }}
                    </td>
                  </tr>
                  <tr v-if="detail.steps.length === 0">
                    <td colspan="7" class="runs-main__cell-summary">尚无步骤记录</td>
                  </tr>
                </tbody>
              </table>
            </div>
          </section>

          <section v-if="detail.error" class="runs-main__section" aria-label="错误">
            <h2 class="runs-main__section-title">错误</h2>
            <pre class="runs-main__code runs-main__code--error">{{ JSON.stringify(detail.error, null, 2) }}</pre>
          </section>

          <section v-if="detail.output" class="runs-main__section" aria-label="输出">
            <h2 class="runs-main__section-title">输出</h2>
            <pre class="runs-main__code">{{ JSON.stringify(detail.output, null, 2) }}</pre>
          </section>
        </div>
      </div>
    </section>
  </div>
</template>

<style scoped>
.runs-page {
  height: 100vh;
  display: flex;
  overflow: hidden;
  background: var(--main-bg);
}
.runs-side {
  width: 320px;
  flex: none;
  display: flex;
  flex-direction: column;
  border-right: 1px solid var(--border);
  background: var(--panel-bg);
  min-height: 0;
}
.runs-side__header {
  display: flex;
  align-items: center;
  justify-content: space-between;
  padding: 16px 16px 8px;
}
.runs-side__nav {
  display: none;
}
.runs-side__title {
  font-size: 15px;
  font-weight: 600;
  color: var(--text);
}
.runs-side__count {
  font-size: 12px;
  color: var(--text-faint);
}
.runs-side__list {
  flex: 1;
  overflow-y: auto;
  padding: 0 8px 8px;
  min-height: 0;
}
.runs-side__item {
  display: block;
  width: 100%;
  text-align: left;
  padding: 9px 10px;
  margin: 2px 0;
  border: none;
  border-radius: 8px;
  background: transparent;
  cursor: pointer;
}
.runs-side__item:hover {
  background: var(--hover-bg);
}
.runs-side__item--active {
  background: var(--accent-bg);
}
.runs-side__item-row {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
}
.runs-side__item-name {
  font-size: 13px;
  color: var(--text);
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}
.runs-side__item--active .runs-side__item-name {
  color: var(--accent-strong);
}
.runs-side__badge {
  flex: none;
  font-size: 11px;
  padding: 1px 7px;
  border-radius: 999px;
  background: var(--hover-bg);
  color: var(--text-secondary);
}
.runs-side__badge--running,
.runs-side__badge--queued {
  background: var(--accent-bg);
  color: var(--accent-strong);
}
.runs-side__badge--waiting_user {
  background: var(--warn-badge-bg);
  color: var(--warn-badge-text);
}
.runs-side__badge--succeeded {
  background: var(--success-bg);
  color: var(--success-text);
}
.runs-side__badge--failed {
  background: var(--danger-bg);
  color: var(--danger-text);
}
.runs-side__item-sub {
  margin-top: 3px;
}
.runs-side__meta {
  font-size: 12px;
  color: var(--text-faint);
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}
.runs-side__time {
  flex: none;
  font-size: 12px;
  color: var(--text-faint);
}
.runs-side__empty,
.runs-side__error {
  padding: 24px 12px;
  font-size: 13px;
  color: var(--text-faint);
  text-align: center;
}
.runs-side__error {
  color: var(--danger);
}
.runs-main {
  flex: 1;
  min-width: 0;
  display: flex;
  flex-direction: column;
  overflow-y: auto;
}
.runs-main__placeholder {
  flex: 1;
  display: grid;
  place-items: center;
}
.runs-main__hint {
  font-size: 14px;
  color: var(--text-faint);
}
.runs-main__content {
  display: flex;
  flex-direction: column;
  gap: 14px;
  padding: 24px 28px 40px;
  max-width: 960px;
  width: 100%;
  box-sizing: border-box;
}
.runs-main__header {
  display: flex;
  align-items: flex-start;
  justify-content: space-between;
  gap: 12px;
  flex-wrap: wrap;
}
.runs-main__heading {
  display: flex;
  align-items: center;
  gap: 10px;
  flex-wrap: wrap;
}
.runs-main__name {
  font-size: 20px;
  font-weight: 600;
  color: var(--text);
  margin: 0;
  /* 技能快照名可含无断点长串：限制宽度并允许任意位置折行，避免撑破容器被裁。 */
  max-width: 100%;
  min-width: 0;
  overflow-wrap: anywhere;
}
.runs-main__badge {
  font-size: 12px;
  padding: 2px 9px;
  border-radius: 999px;
  background: var(--hover-bg);
  color: var(--text-secondary);
}
.runs-main__badge--running,
.runs-main__badge--queued {
  background: var(--accent-bg);
  color: var(--accent-strong);
}
.runs-main__badge--waiting_user {
  background: var(--warn-badge-bg);
  color: var(--warn-badge-text);
}
.runs-main__badge--succeeded {
  background: var(--success-bg);
  color: var(--success-text);
}
.runs-main__badge--failed {
  background: var(--danger-bg);
  color: var(--danger-text);
}
.runs-main__chip {
  font-size: 12px;
  color: var(--text-secondary);
  border: 1px solid var(--border);
  border-radius: 999px;
  padding: 2px 9px;
}
.runs-main__actions {
  display: flex;
  gap: 8px;
}
.runs-main__action {
  padding: 6px 13px;
  font-size: 13px;
  border: 1px solid var(--border-strong);
  border-radius: 8px;
  background: var(--card-bg);
  color: var(--text);
  cursor: pointer;
}
.runs-main__action:hover:not(:disabled) {
  border-color: var(--accent);
  color: var(--accent);
}
.runs-main__action:disabled {
  border-color: var(--border);
  background: var(--hover-bg);
  color: var(--text-faint);
  cursor: not-allowed;
}
.runs-main__note {
  font-size: 12px;
  color: var(--text-faint);
  margin: 0;
}
.runs-main__note--error {
  color: var(--danger);
  word-break: break-all;
}
.runs-main__section {
  border: 1px solid var(--border);
  border-radius: 10px;
  padding: 14px 16px;
}
.runs-main__section-title {
  font-size: 14px;
  font-weight: 600;
  color: var(--text);
  margin: 0 0 10px;
}
.runs-main__question {
  border-color: var(--notice-border);
  background: var(--notice-bg);
}
.runs-main__question-text {
  font-size: 14px;
  color: var(--text);
  margin: 0 0 10px;
}
.runs-main__answer {
  display: flex;
  gap: 8px;
  align-items: center;
  flex-wrap: wrap;
}
.runs-main__answer-input {
  flex: 1;
  min-width: 220px;
  max-width: 420px;
  padding: 7px 10px;
  font-size: 13px;
  border: 1px solid var(--border);
  border-radius: 8px;
  background: var(--card-bg);
  color: var(--text);
}
.runs-main__answer-input:focus {
  outline: none;
  border-color: var(--accent);
}
.runs-main__question .runs-main__note {
  margin-top: 8px;
}
.runs-main__waiting {
  font-size: 12px;
  color: var(--text-secondary);
  background: var(--panel-bg);
}
.runs-main__body {
  display: flex;
  flex-direction: column;
  gap: 14px;
}
.runs-main__code {
  margin: 0;
  padding: 12px;
  font-size: 12px;
  line-height: 1.6;
  background: var(--panel-bg);
  border: 1px solid var(--border);
  border-radius: 8px;
  color: var(--text);
  overflow: auto;
  max-height: 320px;
  white-space: pre-wrap;
  word-break: break-word;
}
.runs-main__code--error {
  color: var(--danger-text);
  background: var(--danger-bg);
  border-color: var(--danger-border);
}
.runs-main__path {
  display: flex;
  align-items: center;
  gap: 4px;
  flex-wrap: wrap;
}
.runs-main__path-item {
  font-size: 12px;
  font-family: ui-monospace, SFMono-Regular, Menlo, monospace;
  background: var(--accent-bg);
  color: var(--accent-strong);
  border-radius: 6px;
  padding: 3px 8px;
  display: inline-flex;
  align-items: center;
  gap: 4px;
}
.runs-main__path-arrow {
  color: var(--text-faint);
}
.runs-main__path-empty {
  font-size: 12px;
  color: var(--text-faint);
}
.runs-main__steps {
  width: 100%;
  border-collapse: collapse;
  font-size: 12px;
}
.runs-main__steps th {
  text-align: left;
  font-weight: 500;
  color: var(--text-secondary);
  padding: 6px 8px;
  border-bottom: 1px solid var(--border);
  white-space: nowrap;
}
.runs-main__steps td {
  padding: 7px 8px;
  color: var(--text);
  border-bottom: 1px solid var(--divider);
  vertical-align: top;
  /* 前四列（顺序/节点/类型/状态）不折行；摘要列由 .runs-main__cell-summary 控制换行 */
  white-space: nowrap;
}
.runs-main__cell-summary {
  max-width: 220px;
  word-break: break-all;
  white-space: normal;
}
.runs-main__cell-error {
  color: var(--danger-text);
}

/* ---- <1024 主从页转"列表 / 详情"单栏（P10-06） ---- */
@media (max-width: 1023px) {
  .runs-side {
    width: 100%;
    border-right: none;
  }
  .runs-side--drawer {
    position: fixed;
    left: 56px;
    top: 0;
    bottom: 0;
    z-index: 26;
    width: min(340px, 86vw);
    background: var(--panel-bg);
    box-shadow: var(--shadow-overlay);
  }
  .runs-page__backdrop {
    position: fixed;
    inset: 0;
    z-index: 24;
    background: rgba(0, 0, 0, 0.32);
  }
  .runs-main__mobile-bar {
    display: flex;
    align-items: center;
    padding: 6px 8px;
    border-bottom: 1px solid var(--border);
  }
  .runs-main__back {
    display: inline-flex;
    align-items: center;
    gap: 4px;
    border: none;
    border-radius: 8px;
    background: transparent;
    color: var(--accent);
    font-size: 13px;
    padding: 6px 8px;
    cursor: pointer;
  }
  .runs-main__back svg {
    width: 16px;
    height: 16px;
  }
  .runs-main__back:hover {
    background: var(--hover-bg);
  }
  .runs-main__content {
    padding: 12px 14px 28px;
  }
}
@media (max-width: 767px) {
  .runs-side__item {
    min-height: var(--touch-target);
    padding: 10px;
  }
  .runs-side--drawer {
    left: 0;
    width: min(320px, 88vw);
  }
  /* <768 导航让位内容：图标导航转抽屉，列表/详情占满整屏 */
  .runs-page :deep(.icon-nav) {
    position: fixed;
    left: 0;
    top: 0;
    bottom: 0;
    z-index: 28;
    transform: translateX(-100%);
    transition: transform 0.18s ease;
  }
  .runs-page--nav-open :deep(.icon-nav) {
    transform: none;
  }
  .runs-page__backdrop {
    z-index: 27;
  }
  .runs-side__nav {
    display: inline-flex;
    align-items: center;
    justify-content: center;
    width: var(--touch-target);
    height: var(--touch-target);
    margin-right: 4px;
    border: none;
    border-radius: 8px;
    background: transparent;
    color: var(--text-secondary);
    cursor: pointer;
  }
  .runs-side__nav svg {
    width: 18px;
    height: 18px;
  }
  .runs-side__nav:hover {
    background: var(--hover-bg);
    color: var(--text);
  }
  .runs-side__header {
    padding: 8px 12px 6px;
  }
  .runs-main__mobile-bar {
    position: sticky;
    top: 0;
    z-index: 10;
    background: var(--main-bg);
  }
  .runs-main__back {
    min-height: var(--touch-target);
    padding: 8px 10px;
  }
  .runs-main__action {
    min-height: var(--touch-target);
  }
  .runs-main__content {
    padding: 10px 12px 32px;
  }
  .runs-main__section {
    padding: 12px;
  }
  .runs-main__answer-input {
    min-height: var(--touch-target);
  }
}
</style>
