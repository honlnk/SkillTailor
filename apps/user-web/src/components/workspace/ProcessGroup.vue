<script setup lang="ts">
/**
 * 轻量过程行：一次运行为一组，运行中显示当前动作，完成后收起为一行摘要，
 * 可重新展开。只回答“做了什么”——工具动作用业务名称 + 输入/结果摘要，
 * 技术名与参数细节放详情；不展示模型内部思维（首版无此类事件）。
 */
import { computed, ref, watch } from 'vue'
import type { EventEnvelope, RunStatus } from '@agent-platform/api-client'

const props = defineProps<{
  events: EventEnvelope[]
  /** 当前已知状态：进行中（queued/running/waiting_user）或终态。 */
  status: RunStatus | null
}>()

const collapsed = ref(false)
const userToggled = ref(false)

const terminal = computed(() =>
  props.status === 'succeeded' || props.status === 'failed' || props.status === 'cancelled')

watch(terminal, (done) => {
  if (done && !userToggled.value) collapsed.value = true
}, { immediate: true })

function toggle(): void {
  userToggled.value = true
  collapsed.value = !collapsed.value
}

const toolCount = computed(
  () => props.events.filter((e) => e.type === 'tool_started').length)

const failedToolCount = computed(
  () => props.events.filter((e) => e.type === 'tool_completed'
    && (e.payload as { status?: string }).status === 'failed').length)

/** 完成后的一行摘要按效果图口径：一次工具调用给业务摘要（如“查询销售订单 · 返回 1 条”）。 */
const summary = computed(() => {
  if (props.status === null) return '已提交'
  switch (props.status) {
    case 'queued':
      return '排队中…'
    case 'running':
      return '正在执行…'
    case 'waiting_user':
      return '等待你回答'
    case 'succeeded': {
      // 单次工具调用按效果图给业务摘要（“查询销售订单 · 返回 1 条”）；
      // 多次调用收为一组计数（“2 次工具调用 · 已完成”）。
      const toolLines = details.value.filter((row) => row.tool)
      if (toolCount.value === 1 && toolLines.length > 0) {
        return toolLines[toolLines.length - 1].text
      }
      return toolCount.value > 0 ? `${toolCount.value} 次工具调用 · 已完成` : '已完成'
    }
    case 'cancelled':
      return '已取消'
    case 'failed':
      return '执行失败'
    default:
      return '执行结束'
  }
})

/** 工具标识 → 业务名称（技术名仍保留在 title 提示中）。 */
const TOOL_LABELS: Record<string, string> = {
  query_database: '查询数据',
  ask_user: '向你提问',
  run_workflow: '运行技能',
  validate_workflow: '校验流程',
  manage_workflows: '制作技能',
  browse_skill_repository: '浏览技能仓库',
  install_skill: '安装技能',
  upload_skill: '共享技能',
}

interface DetailRow {
  key: string
  text: string
  hint?: string
  state: 'run' | 'ok' | 'fail' | 'ask' | 'info'
  /** 工具行标记：终态单次调用的业务摘要取最后一条工具行。 */
  tool?: boolean
}

/**
 * 把后端错误文本收敛成用户能读的一句原因。
 *
 * Worker 落库的 detail 是 `str(exc)`，异常类包装形如
 * `ModelEntryError('该配置修订未保存 API Key')`；原样渲染等于把 Python 类名
 * 甩给用户。剥掉 `XxxError('…')` 外壳，取出引号内文本；认不出的形态原样返回，
 * 不猜、不改写后端给的业务原因。
 */
function humanReason(value: unknown): string | null {
  if (value === null || value === undefined) return null
  const text = String(value).trim()
  if (text === '') return null
  const wrapped = /^[A-Za-z_][\w.]*(?:Error|Exception)\(\s*(['"])([\s\S]*)\1\s*\)$/.exec(text)
  if (wrapped) return wrapped[2].trim() || text
  return text
}

const details = computed<DetailRow[]>(() => {
  const rows: DetailRow[] = []
  for (const event of props.events) {
    const payload = event.payload as Record<string, unknown>
    switch (event.type) {
      case 'run_started':
        rows.push({ key: event.event_id, text: '开始执行', state: 'info' })
        break
      case 'tool_started': {
        const name = String(payload.tool ?? payload.tool_name ?? '')
        const label = String(payload.label ?? TOOL_LABELS[name] ?? name)
        const input = payload.input_summary ? ` · ${String(payload.input_summary)}` : ''
        rows.push({ key: event.event_id, text: `${label}${input}`, hint: name, state: 'run', tool: true })
        break
      }
      case 'tool_completed': {
        const name = String(payload.tool ?? payload.tool_name ?? '')
        const label = String(payload.label ?? TOOL_LABELS[name] ?? name)
        const state = payload.status === 'failed' ? 'fail' : 'ok'
        const tail = payload.result_summary
          ? ` · ${String(payload.result_summary)}`
          : payload.status === 'failed' ? ' · 失败' : ' · 完成'
        rows.push({ key: event.event_id, text: `${label}${tail}`, hint: name, state, tool: true })
        break
      }
      case 'user_question':
        rows.push({ key: event.event_id, text: '提出问题，等待回答', state: 'ask' })
        break
      case 'user_question_resolved':
        rows.push({ key: event.event_id, text: '问题已回答，继续执行', state: 'ok' })
        break
      case 'error': {
        // 后端 error 事件带 code 与 detail（可读原因，如「该配置修订未保存 API
        // Key」）。只显示 code 时用户看到 worker_job_failed 这类技术串，看不出
        // 该做什么；但 worker 的 detail 是 str(exc) 形如 ModelEntryError('…')，
        // 直接显示又会把 Python 类名甩给用户——剥掉包装只留原因。
        // 原始 code 留在 title 里供排查（同工具行 hint）。
        const code = String(payload.code ?? 'error')
        const reason = humanReason(payload.detail ?? payload.message)
        rows.push({ key: event.event_id, text: reason ?? code, hint: code, state: 'fail' })
        break
      }
      case 'run_finished':
      case 'task_finished':
      case 'message_delta':
      case 'message_completed':
      case 'run_step_updated':
      default:
        break
    }
  }
  return rows
})
</script>

<template>
  <section class="process" :class="{ 'process--failed': status === 'failed' }">
    <button type="button" class="process__head" :aria-expanded="!collapsed" @click="toggle">
      <svg
        class="process__chevron"
        :class="{ 'process__chevron--open': !collapsed }"
        viewBox="0 0 24 24"
        fill="none"
        stroke="currentColor"
        stroke-width="2.2"
        stroke-linecap="round"
        stroke-linejoin="round"
        aria-hidden="true"
      >
        <path d="m9 6 6 6-6 6" />
      </svg>
      <span v-if="status === 'running' || status === 'queued'" class="process__pulse" aria-hidden="true"></span>
      <span class="process__summary">{{ summary }}</span>
      <span v-if="terminal && failedToolCount > 0" class="process__warn">有失败步骤</span>
    </button>
    <div v-if="!collapsed && details.length > 0" class="process__details">
      <div v-for="row in details" :key="row.key" class="process__row" :title="row.hint">
        <span class="process__dot" :class="`process__dot--${row.state}`" aria-hidden="true"></span>
        <span class="process__text">{{ row.text }}</span>
      </div>
    </div>
  </section>
</template>

<style scoped>
.process {
  margin: 10px 0;
}
.process__head {
  display: flex;
  align-items: center;
  gap: 6px;
  width: 100%;
  border: none;
  background: transparent;
  padding: 5px 8px;
  margin-left: -8px;
  border-radius: 8px;
  cursor: pointer;
  color: var(--text-secondary);
  font-size: 13px;
}
.process__head:hover {
  background: var(--hover-bg);
}
.process__chevron {
  width: 13px;
  height: 13px;
  flex: none;
  transition: transform 0.12s ease;
}
.process__chevron--open {
  transform: rotate(90deg);
}
.process__pulse {
  width: 7px;
  height: 7px;
  flex: none;
  border-radius: 50%;
  background: var(--accent-solid);
  animation: process-pulse 1.2s ease-in-out infinite;
}
@keyframes process-pulse {
  0%, 100% { opacity: 0.35; }
  50% { opacity: 1; }
}
.process__summary {
  flex: none;
}
.process__warn {
  font-size: 12px;
  color: var(--danger-text);
}
.process--failed .process__summary {
  color: var(--danger-text);
}
.process__details {
  margin: 4px 0 4px 12px;
  padding-left: 10px;
  border-left: 1px solid var(--border);
  display: flex;
  flex-direction: column;
  gap: 6px;
}
.process__row {
  display: flex;
  align-items: baseline;
  gap: 8px;
  font-size: 12.5px;
  color: var(--text-secondary);
}
.process__dot {
  width: 6px;
  height: 6px;
  border-radius: 50%;
  flex: none;
  transform: translateY(-1px);
}
.process__dot--info { background: var(--border-strong); }
.process__dot--run { background: var(--accent-solid); }
.process__dot--ok { background: var(--success); }
.process__dot--ask { background: var(--warn); }
.process__dot--fail { background: var(--danger-solid); }
</style>
