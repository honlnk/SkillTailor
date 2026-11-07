<script setup lang="ts">
/**
 * 右侧工作区（P07-03/04）：技能成果详情——流程/修改/校验三个标签 + 说明与
 * 原始配置入口（流程页内子视图）。P07-04 增强：
 * - 定义来源：有草稿默认看草稿（制作中视角），可切当前修订；说明/原始配置随源。
 * - 流程预览区分定义、已执行路径与未执行分支：选择该来源的运行（新在前），
 *   命中节点高亮、分支标注"走过/未走"，无运行时保持纯定义视图。
 * - 修改标签：业务摘要（workflow 结构变化）+ 文件差异（unified diff 着色），
 *   对照双方可选 草稿/任一修订，缺省为制作中视角。
 * - 校验问题定位到节点：点击问题跳流程预览并高亮该节点。
 * P07-05：试运行——按 inputs_schema 收集输入经同一运行服务执行，轮询展示
 * 模式/命中路径/步骤结果（草稿试运行固定草稿快照，不改已保存修订）。
 * P07-06：footer 保存修订——草稿必过统一校验，通过即新个人修订（本人即可
 * 用，无需上传或管理员发布），成功后清草稿、定义源回落当前修订。
 * 展开后 320～640px 可拖拽调宽（初值 400）；首次生成自动展开由 chat store
 * 驱动（每会话一次）。
 */
import { computed, nextTick, onBeforeUnmount, ref, watch } from 'vue'
import { useViewport } from '@agent-platform/ui'
import type {
  SkillDiff,
  SkillDiffFile,
  SkillRevisionItem,
  SkillRunDetail,
  SkillRunItem,
  SkillSummary,
  SkillValidationIssue,
  WorkflowDefinition,
  WorkflowNode,
} from '@agent-platform/api-client'
import { ApiError } from '@agent-platform/api-client'
import { userApi } from '../../lib/api'
import { useChatStore } from '../../stores/chat'

const chat = useChatStore()
const viewport = useViewport()
const emit = defineEmits<{ (e: 'close'): void }>()
const tab = ref<'flow' | 'changes' | 'checks'>('flow')
/** 流程页子视图：预览 / 说明（SKILL.md）/ 原始配置（workflow.json）。 */
const flowView = ref<'preview' | 'readme' | 'raw'>('preview')

const summary = ref<SkillSummary | null>(null)
/** 定义来源：draft=草稿快照（制作中），current=当前修订。 */
const defSource = ref<'draft' | 'current'>('current')
const workflow = ref<WorkflowDefinition | null>(null)
const revisions = ref<SkillRevisionItem[]>([])
const runs = ref<SkillRunItem[]>([])
const readme = ref<string>('')
const rawConfig = ref<string>('')
const loading = ref(false)
const loadError = ref<string | null>(null)

const diff = ref<SkillDiff | null>(null)
const diffLoading = ref(false)
const diffError = ref<string | null>(null)
const diffFrom = ref<string | null>(null)
const diffTo = ref<string | null>(null)
const expandedFiles = ref<Set<string>>(new Set())
/** 执行对照选中的运行（声明在前：load 会在 immediate watch 中同步触达）。 */
const selectedRunId = ref<string | null>(null)

// ---- 试运行（P07-05）：收集输入 → 同一运行服务 → 轮询步骤结果 ----------

const trialOpen = ref(false)
const trialValues = ref<Record<string, string | boolean>>({})
const trialError = ref<string | null>(null)
const trialStarting = ref(false)
const trialDetail = ref<SkillRunDetail | null>(null)
let pollTimer: ReturnType<typeof setTimeout> | null = null
let pollAttempts = 0
/** 轮询上限（约 5 分钟）：无 Worker 消费时如实停在排队态，不无限轮询。 */
const MAX_POLL_ATTEMPTS = 200
const TERMINAL_STATUSES = new Set(['succeeded', 'failed', 'cancelled'])

function stopPolling(): void {
  if (pollTimer !== null) {
    clearTimeout(pollTimer)
    pollTimer = null
  }
}

function resetTrial(): void {
  stopPolling()
  trialOpen.value = false
  trialValues.value = {}
  trialError.value = null
  trialStarting.value = false
  trialDetail.value = null
  pollAttempts = 0
}

function toggleTrial(): void {
  if (trialOpen.value) {
    resetTrial()
    return
  }
  // 布尔输入默认关闭，其余留空
  const defaults: Record<string, string | boolean> = {}
  for (const field of inputsSummary.value ?? []) {
    if (field.type === 'boolean') defaults[field.name] = false
  }
  trialValues.value = defaults
  trialError.value = null
  trialDetail.value = null
  trialOpen.value = true
}

/** 页面试运行前置：流程含用户交互节点时无回答通道（服务端同样拒绝）。 */
const hasAskUserNode = computed(() =>
  (workflow.value?.nodes ?? []).some((node) => node.type === 'ask_user'))

const trialSourceLabel = computed(() => {
  if (hasDraft.value) return '草稿快照（不改变已保存修订）'
  return summary.value ? `修订 ${summary.value.revision_no}` : ''
})

/** 组装并按 inputs_schema 类型收窄输入；不合法就地报错不发起。 */
function buildTrialInputs(): Record<string, unknown> | null {
  const payload: Record<string, unknown> = {}
  for (const field of inputsSummary.value ?? []) {
    const raw = trialValues.value[field.name]
    if (field.type === 'boolean') {
      payload[field.name] = raw === true
      continue
    }
    const text = typeof raw === 'string' ? raw.trim() : ''
    if (text === '') {
      if (field.required) {
        trialError.value = `请填写必填输入：${field.name}`
        return null
      }
      continue
    }
    if (field.type === 'integer' || field.type === 'number') {
      const num = Number(text)
      if (!Number.isFinite(num)) {
        trialError.value = `输入 ${field.name} 不是合法数字`
        return null
      }
      payload[field.name] = field.type === 'integer' ? Math.trunc(num) : num
    } else {
      payload[field.name] = text
    }
  }
  return payload
}

async function startTrial(): Promise<void> {
  const skillId = chat.activeSkillId
  if (!skillId || trialStarting.value) return
  trialError.value = null
  const inputs = buildTrialInputs()
  if (inputs === null) return
  trialStarting.value = true
  try {
    const created = await userApi.createSkillRun(skillId, inputs, 'trial')
    trialDetail.value = {
      run_id: created.run_id,
      skill_id: skillId,
      skill_name: summary.value?.name ?? null,
      status: created.status,
      mode: created.mode,
      source: created.source,
      revision_no: created.revision_no,
      executed_path: [],
      error_code: null,
      conversation_id: null,
      created_at: null,
      finished_at: null,
      inputs,
      output: null,
      error: null,
      snapshot: {
        skill_id: skillId,
        skill_name: summary.value?.name ?? null,
        source: created.source,
        revision_no: created.revision_no,
        display_version: null,
      },
      open_question: null,
      steps: [],
    }
    pollAttempts = 0
    schedulePoll(skillId, created.run_id)
  } catch (err) {
    trialError.value = err instanceof Error ? err.message : '试运行发起失败'
  } finally {
    trialStarting.value = false
  }
}

function schedulePoll(skillId: string, runId: string): void {
  stopPolling()
  pollTimer = setTimeout(async () => {
    try {
      const detail = await userApi.skillRunDetail(skillId, runId)
      trialDetail.value = detail
      if (TERMINAL_STATUSES.has(detail.status)) {
        // 终态：刷新运行列表并把执行对照切到本次运行（命中路径立即可见）
        const rs = await userApi.skillRuns(skillId)
        runs.value = rs.runs
        selectedRunId.value = runId
        return
      }
    } catch {
      // 网络抖动：继续下一轮轮询，由上限兜底
    }
    pollAttempts += 1
    if (pollAttempts >= MAX_POLL_ATTEMPTS) return
    schedulePoll(skillId, runId)
  }, 1500)
}

// ---- 保存修订（P07-06）：草稿必过统一校验 → 新个人修订，清草稿 ----------

const saving = ref(false)
const saveError = ref<string | null>(null)
/** F5/问题 8：保存失败的结构化问题数组（与独立校验同构），逐条展示原因与修正提示。 */
const saveIssues = ref<SkillValidationIssue[] | null>(null)
const savedNote = ref<string | null>(null)

/** 保存草稿为新个人修订：与对话 save_revision 工具同一服务；未过校验时
 * 展示与独立校验等价的问题清单（节点/配置路径/原因/修正提示），保留草稿
 * 回对话修正。 */
async function saveRevision(): Promise<void> {
  const skillId = chat.activeSkillId
  if (!skillId || !hasDraft.value || saving.value) return
  saving.value = true
  saveError.value = null
  saveIssues.value = null
  savedNote.value = null
  try {
    const result = await userApi.saveSkillRevision(skillId)
    // 全量刷新：徽标回落"个人修订 N"、草稿清空、来源回落当前修订、差异重算
    await load(skillId)
    savedNote.value = `已保存为个人修订 ${result.revision_no}，本人即可使用`
  } catch (err) {
    if (err instanceof ApiError) {
      saveError.value = err.message
      saveIssues.value = err.issues?.length ? err.issues : null
    } else {
      saveError.value = err instanceof Error ? err.message : '保存失败'
    }
  } finally {
    saving.value = false
  }
}

async function load(skillId: string): Promise<void> {
  loading.value = true
  loadError.value = null
  summary.value = null
  workflow.value = null
  revisions.value = []
  runs.value = []
  readme.value = ''
  rawConfig.value = ''
  resetTrial()
  saveError.value = null
  saveIssues.value = null
  savedNote.value = null
  diff.value = null
  diffError.value = null
  diffFrom.value = null
  diffTo.value = null
  expandedFiles.value = new Set()
  flowView.value = 'preview'
  selectedRunId.value = null
  try {
    const s = await userApi.skillSummary(skillId)
    summary.value = s
    defSource.value = s.has_draft ? 'draft' : 'current'
    const draft = defSource.value === 'draft' ? ('draft' as const) : undefined
    const [w, r, rs, md, raw] = await Promise.all([
      userApi.skillWorkflow(skillId, undefined, draft),
      userApi.skillRevisions(skillId),
      userApi.skillRuns(skillId),
      userApi.skillFile(skillId, 'SKILL.md', undefined, draft)
        .catch(() => ({ path: 'SKILL.md', content: '' })),
      userApi.skillFile(skillId, 'workflow.json', undefined, draft)
        .catch(() => ({ path: 'workflow.json', content: '' })),
    ])
    workflow.value = w.workflow
    revisions.value = r.revisions
    runs.value = rs.runs
    readme.value = md.content
    rawConfig.value = raw.content
  } catch (err) {
    loadError.value = err instanceof Error ? err.message : '技能加载失败'
  } finally {
    loading.value = false
  }
}

/** 切换定义来源（草稿/当前修订）：重取该来源的流程与文件；运行对照随之过滤。 */
async function loadDefinition(skillId: string): Promise<void> {
  const draft = defSource.value === 'draft' ? ('draft' as const) : undefined
  workflow.value = null
  try {
    const [w, md, raw] = await Promise.all([
      userApi.skillWorkflow(skillId, undefined, draft),
      userApi.skillFile(skillId, 'SKILL.md', undefined, draft)
        .catch(() => ({ path: 'SKILL.md', content: '' })),
      userApi.skillFile(skillId, 'workflow.json', undefined, draft)
        .catch(() => ({ path: 'workflow.json', content: '' })),
    ])
    workflow.value = w.workflow
    readme.value = md.content
    rawConfig.value = raw.content
  } catch (err) {
    loadError.value = err instanceof Error ? err.message : '技能加载失败'
  }
}

watch(
  () => chat.activeSkillId,
  (skillId) => {
    if (skillId) void load(skillId)
  },
  { immediate: true },
)

watch(() => [chat.activeSkillId, defSource.value], ([skillId, source], prev) => {
  if (!skillId || skillId !== prev?.[0] || source === prev?.[1]) return
  selectedRunId.value = null
  void loadDefinition(skillId)
})

/**
 * 无摘要时的名称兜底：会话成果事件 → 已见技能名。
 *
 * 用「使用」引用一个已有技能时不产生成果事件，只有技能摘要可读；摘要未到达
 * （或加载失败）时标题会退化成「技能」占位。chat.skillNames 记着引用与工具
 * 调用里出现过的名称，作为最后一级兜底。
 */
const artifactName = computed(() => {
  if (summary.value) return summary.value.name
  const all = Object.values(chat.artifactsByRun).flat()
  const skillId = chat.activeSkillId
  const fromArtifact = all.find((a) => a.skill_id === skillId)?.name
  if (fromArtifact) return fromArtifact
  if (skillId !== null && chat.skillNames[skillId]) return chat.skillNames[skillId]
  return '技能'
})

const hasDraft = computed(() => summary.value?.has_draft === true)
const savedLabel = computed(() =>
  summary.value ? `个人修订 ${summary.value.revision_no}` : '')

// ---- 运行对照：该来源的运行 + 选中运行的执行路径 -------------------------

/** 与当前定义来源匹配的运行：草稿来源配 draft 快照试运行；修订来源配同修订号运行。 */
const matchingRuns = computed<SkillRunItem[]>(() => {
  if (defSource.value === 'draft') {
    return runs.value.filter((r) => r.source === 'draft')
  }
  const currentNo = summary.value?.revision_no
  return runs.value.filter(
    (r) => r.source === 'current_revision' && r.revision_no === currentNo)
})

const selectedRun = computed<SkillRunItem | null>(() => {
  const rows = matchingRuns.value
  if (rows.length === 0) return null
  return rows.find((r) => r.run_id === selectedRunId.value) ?? rows[0]
})

/** 兜底：selectedRunId 失效（来源切换后）时恢复选中首行。 */
watch(matchingRuns, (rows) => {
  if (rows.length === 0) {
    selectedRunId.value = null
    return
  }
  if (!rows.some((r) => r.run_id === selectedRunId.value)) {
    selectedRunId.value = rows[0].run_id
  }
})

const executedSet = computed<Set<string>>(() => {
  const path = selectedRun.value?.executed_path ?? []
  return new Set(path)
})

const RUN_STATUS_LABELS: Record<string, string> = {
  queued: '排队中',
  running: '运行中',
  waiting_user: '等待用户',
  succeeded: '成功',
  failed: '失败',
  cancelled: '已取消',
}

function runLabel(run: SkillRunItem): string {
  const mode = run.mode === 'trial' ? '试运行' : '正式'
  const status = RUN_STATUS_LABELS[run.status] ?? run.status
  const at = run.created_at ? run.created_at.slice(5, 16).replace('T', ' ') : ''
  return `${mode} · ${status}${at ? ` · ${at}` : ''}`
}

// ---- 流程预览：四类节点 + 输入规范 + 分支目标 + 执行标注 -----------------

const NODE_TYPE_LABELS: Record<WorkflowNode['type'], string> = {
  tool: '查询',
  condition: '条件',
  ask_user: '用户交互',
  output: '输出',
}

interface FlowRow {
  id: string
  type: WorkflowNode['type']
  typeLabel: string
  tool?: string
  isEntry: boolean
  branches: Array<{ label: string; target: string; taken: boolean }>
}

const flowRows = computed<FlowRow[]>(() => {
  const wf = workflow.value
  if (!wf) return []
  const pathIndex = new Map<string, number>()
  ;(selectedRun.value?.executed_path ?? []).forEach((id, index) => {
    if (!pathIndex.has(id)) pathIndex.set(id, index)
  })
  return wf.nodes.map((node) => {
    const branches: FlowRow['branches'] = []
    const fromIndex = pathIndex.get(node.id)
    const push = (label: string, target: string | undefined): void => {
      if (!target) return
      // 分支"走过"= 该分支目标正是执行路径上出发节点的下一跳
      branches.push({
        label,
        target,
        taken: fromIndex !== undefined && pathIndex.get(target) === fromIndex + 1,
      })
    }
    push('下一步', node.next)
    push('成立', node.true)
    push('不成立', node.false)
    push('同意', node.on_accept)
    push('拒绝', node.on_reject)
    return {
      id: node.id,
      type: node.type,
      typeLabel: NODE_TYPE_LABELS[node.type] ?? node.type,
      tool: node.tool,
      isEntry: node.id === wf.entry,
      branches,
    }
  })
})

function nodeState(id: string): 'hit' | 'miss' | null {
  if (!selectedRun.value) return null
  return executedSet.value.has(id) ? 'hit' : 'miss'
}

/** 输入规范摘要：必填/全部字段（受限 JSON Schema 的首层属性）。 */
const inputsSummary = computed(() => {
  const schema = workflow.value?.inputs_schema as
    | { properties?: Record<string, { type?: string }>; required?: string[] }
    | undefined
  if (!schema?.properties) return null
  const required = new Set(schema.required ?? [])
  return Object.entries(schema.properties).map(([name, prop]) => ({
    name,
    type: prop?.type ?? 'unknown',
    required: required.has(name),
  }))
})

// ---- 校验：最新结果 + 问题定位到节点 -------------------------------------

/** 最新校验结果（会话内时间正序，取末位）；校验针对当前制作的文件集。 */
const latestCheck = computed(() => {
  const rows = chat.checkResults
  return rows.length > 0 ? rows[rows.length - 1] : null
})

const checkCount = computed(() => chat.checkResults.length)

const highlightNodeId = ref<string | null>(null)
let highlightTimer: ReturnType<typeof setTimeout> | null = null

/** 校验问题定位：跳到流程预览并滚动高亮该节点（节点在定义中才有效）。 */
function locateNode(nodeId: string | undefined): void {
  if (!nodeId) return
  tab.value = 'flow'
  flowView.value = 'preview'
  highlightNodeId.value = nodeId
  void nextTick(() => {
    const el = document.querySelector(`[data-node-id="${CSS.escape(nodeId)}"]`)
    el?.scrollIntoView({ block: 'center', behavior: 'smooth' })
  })
  if (highlightTimer !== null) clearTimeout(highlightTimer)
  highlightTimer = setTimeout(() => {
    highlightNodeId.value = null
    highlightTimer = null
  }, 2400)
}

onBeforeUnmount(() => {
  if (highlightTimer !== null) clearTimeout(highlightTimer)
  stopPolling()
})

// ---- 修改：业务摘要 + 文件差异 -------------------------------------------

async function loadDiff(skillId: string, from?: string, to?: string): Promise<void> {
  diffLoading.value = true
  diffError.value = null
  try {
    diff.value = await userApi.skillDiff(skillId, from, to)
    diffFrom.value = diff.value.from.ref
    diffTo.value = diff.value.to.ref
    const firstModified = diff.value.files.find((f) => f.path === 'workflow.json')
      ?? diff.value.files[0]
    expandedFiles.value = firstModified ? new Set([firstModified.path]) : new Set()
  } catch (err) {
    diffError.value = err instanceof Error ? err.message : '差异加载失败'
  } finally {
    diffLoading.value = false
  }
}

/** 修改标签首次进入或技能切换后加载差异（缺省=制作中视角）。 */
watch([() => tab.value, () => chat.activeSkillId], ([currentTab, skillId]) => {
  if (currentTab !== 'changes' || !skillId || diffLoading.value) return
  if (diff.value === null && diffError.value === null) void loadDiff(skillId)
}, { immediate: true })

function applyDiffRefs(): void {
  const skillId = chat.activeSkillId
  if (!skillId || diffLoading.value) return
  if (diffFrom.value === null || diffTo.value === null) return
  void loadDiff(skillId, diffFrom.value, diffTo.value)
}

/** 对照双方选项：草稿（若有）+ 全部修订（新在前）。 */
const refOptions = computed<Array<{ value: string; label: string }>>(() => {
  const options: Array<{ value: string; label: string }> = []
  if (hasDraft.value) options.push({ value: 'draft', label: '草稿' })
  for (const rev of revisions.value) {
    options.push({
      value: rev.revision_id,
      label: `修订 ${rev.revision_no}${rev.is_current ? '（当前）' : ''}`,
    })
  }
  return options
})

const CHANGE_LABELS: Record<SkillDiffFile['change'], string> = {
  added: '新增',
  removed: '删除',
  modified: '修改',
}

/** 业务摘要非空行（顺序展示；空差异自然无行）。 */
const summaryRows = computed<Array<{ kind: 'add' | 'remove' | 'modify' | 'info'; text: string }>>(() => {
  const s = diff.value?.summary
  if (!s || !s.available) return []
  const rows: Array<{ kind: 'add' | 'remove' | 'modify' | 'info'; text: string }> = []
  if (s.nodes_added.length > 0) rows.push({ kind: 'add', text: `新增节点：${s.nodes_added.join('、')}` })
  if (s.nodes_removed.length > 0) rows.push({ kind: 'remove', text: `移除节点：${s.nodes_removed.join('、')}` })
  if (s.nodes_modified.length > 0) rows.push({ kind: 'modify', text: `调整节点：${s.nodes_modified.join('、')}` })
  if (s.entry) rows.push({ kind: 'info', text: `入口变更：${s.entry.from ?? '无'} → ${s.entry.to ?? '无'}` })
  if (s.inputs_added.length > 0) rows.push({ kind: 'add', text: `新增输入：${s.inputs_added.join('、')}` })
  if (s.inputs_removed.length > 0) rows.push({ kind: 'remove', text: `移除输入：${s.inputs_removed.join('、')}` })
  if (s.inputs_modified.length > 0) rows.push({ kind: 'modify', text: `调整输入：${s.inputs_modified.join('、')}` })
  if (s.required_added.length > 0) rows.push({ kind: 'info', text: `转为必填：${s.required_added.join('、')}` })
  if (s.required_removed.length > 0) rows.push({ kind: 'info', text: `转为可选：${s.required_removed.join('、')}` })
  if (s.dependencies_added.length > 0) rows.push({ kind: 'add', text: `新增工具依赖：${s.dependencies_added.join('、')}` })
  if (s.dependencies_removed.length > 0) rows.push({ kind: 'remove', text: `移除工具依赖：${s.dependencies_removed.join('、')}` })
  return rows
})

function toggleFile(path: string): void {
  const next = new Set(expandedFiles.value)
  if (next.has(path)) next.delete(path)
  else next.add(path)
  expandedFiles.value = next
}

function diffLineClass(line: string): string {
  if (line.startsWith('+++') || line.startsWith('---')) return 'diff-line__head'
  if (line.startsWith('@@')) return 'diff-line__meta'
  if (line.startsWith('+')) return 'diff-line__add'
  if (line.startsWith('-')) return 'diff-line__del'
  return 'diff-line__ctx'
}

// ---- 拖拽调宽 -----------------------------------------------------------

const widthStyle = computed(() => ({
  width: `${chat.workspaceWidth}px`,
  flex: 'none',
}))

let dragging = false

function onPointerMove(event: PointerEvent): void {
  if (!dragging) return
  // 面板在右侧：向左拖增宽
  const next = window.innerWidth - event.clientX
  chat.workspaceWidth = Math.min(640, Math.max(320, next))
}

function onPointerUp(): void {
  dragging = false
  document.body.style.cursor = ''
  document.body.style.userSelect = ''
}

function startResize(event: PointerEvent): void {
  dragging = true
  // 指针捕获：快速拖动移出把手时仍持续收到 move/up
  ;(event.currentTarget as HTMLElement).setPointerCapture(event.pointerId)
  document.body.style.cursor = 'col-resize'
  document.body.style.userSelect = 'none'
  event.preventDefault()
}

function onClose(): void {
  // 覆盖视图档（<768）关闭交由父级统一处理：回原会话位置并回收焦点
  if (viewport.isMobile.value) {
    emit('close')
    return
  }
  chat.workspaceOpen = false
}

onBeforeUnmount(onPointerUp)
</script>

<template>
  <aside class="workspace" :style="widthStyle" aria-label="工作区">
    <div
      class="workspace__resizer"
      role="separator"
      aria-orientation="vertical"
      aria-label="调整工作区宽度"
      tabindex="0"
      @pointerdown="startResize"
      @pointermove="onPointerMove"
      @pointerup="onPointerUp"
      @pointercancel="onPointerUp"
      @keydown.prevent.arrow-left="chat.workspaceWidth = Math.min(640, chat.workspaceWidth + 16)"
      @keydown.prevent.arrow-right="chat.workspaceWidth = Math.max(320, chat.workspaceWidth - 16)"
    ></div>
    <header class="workspace__header">
      <span class="workspace__eyebrow">技能工作区</span>
      <button type="button" class="workspace__close" title="收起工作区" aria-label="收起工作区" @click="onClose">
        <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.9" stroke-linecap="round" aria-hidden="true">
          <path d="M6 6l12 12M18 6 6 18" />
        </svg>
      </button>
    </header>
    <div class="workspace__intro">
      <h2 class="workspace__title" :title="artifactName">{{ artifactName }}</h2>
      <p class="workspace__subtitle">
        <template v-if="hasDraft">未保存草稿 · 仅自己可见</template>
        <template v-else-if="savedLabel">{{ savedLabel }} · 仅自己可见</template>
        <template v-else>尚未生成修订 · 仅自己可见</template>
      </p>
    </div>
    <nav class="workspace__tabs" role="tablist" aria-label="工作区视图">
      <button
        v-for="item in [{ key: 'flow', label: '流程' }, { key: 'changes', label: '修改' }, { key: 'checks', label: '校验' }] as const"
        :key="item.key"
        type="button"
        role="tab"
        class="workspace__tab"
        :class="{ 'workspace__tab--active': tab === item.key }"
        :aria-selected="tab === item.key"
        @click="tab = item.key"
      >
        {{ item.label }}
      </button>
    </nav>

    <div class="workspace__body">
      <div v-if="!chat.activeSkillId" class="workspace__placeholder">
        <p class="workspace__hint-title">暂无技能成果</p>
        <p class="workspace__hint-text">在对话中让助手制作或修改技能后，这里会展示流程预览、修改与校验结果。</p>
      </div>
      <div v-else-if="loading" class="workspace__placeholder">
        <p class="workspace__hint-text">正在加载技能内容…</p>
      </div>
      <div v-else-if="loadError" class="workspace__placeholder">
        <p class="workspace__hint-title">技能加载失败</p>
        <p class="workspace__hint-text">{{ loadError }}</p>
      </div>

      <!-- 流程：预览（定义 + 执行对照）/ 说明 / 原始配置（详情入口） -->
      <div v-else-if="tab === 'flow'" class="pane">
        <div class="pane__subviews" role="group" aria-label="流程视图">
          <button
            v-for="item in [{ key: 'preview', label: '预览' }, { key: 'readme', label: '说明' }, { key: 'raw', label: '原始配置' }] as const"
            :key="item.key"
            type="button"
            class="pane__subview"
            :class="{ 'pane__subview--active': flowView === item.key }"
            :aria-pressed="flowView === item.key"
            @click="flowView = item.key"
          >
            {{ item.label }}
          </button>
          <div v-if="hasDraft" class="pane__source-toggle" role="group" aria-label="定义来源">
            <button
              v-for="item in [{ key: 'draft', label: '草稿' }, { key: 'current', label: '已保存' }] as const"
              :key="item.key"
              type="button"
              class="pane__source"
              :class="{ 'pane__source--active': defSource === item.key }"
              :aria-pressed="defSource === item.key"
              @click="defSource = item.key"
            >
              {{ item.label }}
            </button>
          </div>
        </div>

        <template v-if="flowView === 'preview'">
          <!-- 试运行（P07-05）：收集输入 → 同一运行服务 → 步骤结果 -->
          <section v-if="trialOpen" class="pane__section trial" aria-label="试运行">
            <div class="pane__section-head">
              <h3 class="pane__section-title">试运行</h3>
              <button type="button" class="trial__dismiss" title="收起试运行" aria-label="收起试运行" @click="resetTrial">
                <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.9" stroke-linecap="round" aria-hidden="true">
                  <path d="M6 6l12 12M18 6 6 18" />
                </svg>
              </button>
            </div>
            <p class="pane__note trial__note">
              按{{ trialSourceLabel }}执行，收集以下输入后发起；结果与命中路径同步到下方执行对照。
            </p>

            <form v-if="!trialDetail" class="trial__form" @submit.prevent="startTrial">
              <p v-if="!inputsSummary || inputsSummary.length === 0" class="pane__note">该流程没有输入字段。</p>
              <label v-for="field in inputsSummary" :key="field.name" class="trial__field">
                <span class="trial__field-label">
                  {{ field.name }}
                  <span v-if="field.required" class="pane__input-required">必填</span>
                </span>
                <input
                  v-if="field.type === 'boolean'"
                  v-model="trialValues[field.name]"
                  type="checkbox"
                  class="trial__checkbox"
                />
                <input
                  v-else-if="field.type === 'integer' || field.type === 'number'"
                  v-model="trialValues[field.name]"
                  type="number"
                  :step="field.type === 'integer' ? 1 : 'any'"
                  class="trial__input"
                  :aria-label="field.name"
                />
                <input
                  v-else
                  v-model="trialValues[field.name]"
                  type="text"
                  class="trial__input"
                  :aria-label="field.name"
                />
              </label>
              <p v-if="trialError" class="trial__error" role="alert">{{ trialError }}</p>
              <button type="submit" class="trial__start" :disabled="trialStarting || hasAskUserNode">
                {{ trialStarting ? '正在发起…' : '发起试运行' }}
              </button>
              <p v-if="hasAskUserNode" class="pane__note">流程包含用户交互节点，请在对话中试运行。</p>
            </form>

            <div v-else class="trial__result">
              <div class="trial__result-head">
                <span class="trial__mode">{{ trialDetail.mode === 'trial' ? '试运行' : '正式' }}</span>
                <span
                  class="trial__status"
                  :class="trialDetail.status === 'succeeded' ? 'trial__status--ok' : (trialDetail.status === 'failed' ? 'trial__status--fail' : 'trial__status--live')"
                >
                  {{ RUN_STATUS_LABELS[trialDetail.status] ?? trialDetail.status }}
                </span>
                <span v-if="trialDetail.source === 'draft'" class="trial__source">草稿快照</span>
              </div>
              <ol v-if="trialDetail.steps.length > 0" class="trial__steps">
                <li
                  v-for="(step, index) in trialDetail.steps"
                  :key="index"
                  class="trial__step"
                  :class="{ 'trial__step--failed': step.status === 'failed' }"
                >
                  <span class="trial__step-type">{{ NODE_TYPE_LABELS[step.node_type as WorkflowNode['type']] ?? step.node_type }}</span>
                  <code class="pane__code">{{ step.node_id }}</code>
                  <span class="trial__step-status">{{ RUN_STATUS_LABELS[step.status] ?? step.status }}</span>
                  <p v-if="step.output_summary" class="trial__step-summary">{{ step.output_summary }}</p>
                  <p v-if="step.input_summary" class="trial__step-summary trial__step-summary--dim">{{ step.input_summary }}</p>
                  <p v-if="step.error" class="trial__error">{{ step.error.code }}{{ step.error.message ? `：${step.error.message}` : '' }}</p>
                </li>
              </ol>
              <p v-else class="pane__note">等待执行…（含排队与运行时间；长时间无进展请确认后台 Worker 是否在运行）</p>
              <p v-if="trialDetail.error" class="trial__error" role="alert">
                运行失败：{{ trialDetail.error.code }}{{ trialDetail.error.message ? `：${trialDetail.error.message}` : '' }}
              </p>
              <dl v-if="trialDetail.output && Object.keys(trialDetail.output).length > 0" class="trial__output">
                <dt>输出</dt>
                <dd><code class="pane__code">{{ JSON.stringify(trialDetail.output) }}</code></dd>
              </dl>
            </div>
          </section>

          <!-- 执行对照：该来源的运行选择（新在前），区分定义/已执行/未执行 -->
          <section v-if="matchingRuns.length > 0" class="pane__section" aria-label="执行对照">
            <div class="pane__section-head">
              <h3 class="pane__section-title">执行对照</h3>
              <select v-model="selectedRunId" class="pane__run-select" aria-label="选择运行">
                <option v-for="run in matchingRuns" :key="run.run_id" :value="run.run_id">
                  {{ runLabel(run) }}
                </option>
              </select>
            </div>
            <p class="pane__legend">
              <span class="pane__legend-dot pane__legend-dot--hit" aria-hidden="true"></span>已执行路径
              <span class="pane__legend-dot pane__legend-dot--miss" aria-hidden="true"></span>未执行分支
            </p>
          </section>
          <p v-else class="pane__note pane__note--lead">
            {{ defSource === 'draft' ? '草稿还没有试运行记录。' : '该修订还没有运行记录。' }}
          </p>

          <section v-if="inputsSummary" class="pane__section" aria-label="输入规范">
            <h3 class="pane__section-title">输入</h3>
            <ul class="pane__inputs">
              <li v-for="field in inputsSummary" :key="field.name" class="pane__input">
                <code class="pane__code">{{ field.name }}</code>
                <span class="pane__input-type">{{ field.type }}</span>
                <span v-if="field.required" class="pane__input-required">必填</span>
              </li>
            </ul>
          </section>
          <section class="pane__section" aria-label="执行步骤">
            <h3 class="pane__section-title">步骤</h3>
            <ol class="pane__flow">
              <li
                v-for="row in flowRows"
                :key="row.id"
                class="flow-row"
                :class="[
                  `flow-row--${row.type}`,
                  nodeState(row.id) === 'hit' ? 'flow-row--hit' : null,
                  nodeState(row.id) === 'miss' ? 'flow-row--miss' : null,
                  highlightNodeId === row.id ? 'flow-row--highlight' : null,
                ]"
                :data-node-id="row.id"
              >
                <span class="flow-row__dot" aria-hidden="true"></span>
                <div class="flow-row__main">
                  <div class="flow-row__head">
                    <span class="flow-row__type">{{ row.typeLabel }}</span>
                    <code class="pane__code" :title="row.id">{{ row.id }}</code>
                    <span v-if="row.isEntry" class="flow-row__entry">入口</span>
                    <span v-if="row.tool" class="flow-row__tool">{{ row.tool }}</span>
                  </div>
                  <div v-if="row.branches.length > 0" class="flow-row__branches">
                    <span
                      v-for="branch in row.branches"
                      :key="branch.label"
                      class="flow-row__branch"
                      :class="{ 'flow-row__branch--taken': branch.taken }"
                    >
                      {{ branch.label }} → <code class="pane__code">{{ branch.target }}</code>
                    </span>
                  </div>
                </div>
              </li>
            </ol>
            <p class="pane__note">预览为只读定义视图{{ selectedRun ? '；高亮为所选运行的已执行路径，淡化节点属未执行分支。' : '。' }}</p>
          </section>
        </template>

        <pre v-else-if="flowView === 'readme'" class="pane__doc">{{ readme || '（无说明内容）' }}</pre>
        <pre v-else class="pane__doc pane__doc--code">{{ rawConfig || '（无配置内容）' }}</pre>
      </div>

      <!-- 修改：业务摘要 + 文件差异（对照可选 草稿/任一修订） -->
      <div v-else-if="tab === 'changes'" class="pane">
        <div class="pane__diff-refs" role="group" aria-label="差异对照">
          <label class="pane__ref-field">
            <span>从</span>
            <select v-model="diffFrom" :disabled="diffLoading" @change="applyDiffRefs">
              <option v-for="opt in refOptions" :key="opt.value" :value="opt.value">{{ opt.label }}</option>
            </select>
          </label>
          <span class="pane__ref-arrow" aria-hidden="true">→</span>
          <label class="pane__ref-field">
            <span>到</span>
            <select v-model="diffTo" :disabled="diffLoading" @change="applyDiffRefs">
              <option v-for="opt in refOptions" :key="opt.value" :value="opt.value">{{ opt.label }}</option>
            </select>
          </label>
        </div>

        <div v-if="diffLoading" class="workspace__placeholder">
          <p class="workspace__hint-text">正在计算差异…</p>
        </div>
        <div v-else-if="diffError" class="workspace__placeholder">
          <p class="workspace__hint-title">差异加载失败</p>
          <p class="workspace__hint-text">{{ diffError }}</p>
        </div>
        <template v-else-if="diff">
          <section class="pane__section" aria-label="业务摘要">
            <h3 class="pane__section-title">业务摘要</h3>
            <ul v-if="summaryRows.length > 0" class="pane__summary">
              <li v-for="(row, index) in summaryRows" :key="index" class="summary-row" :class="`summary-row--${row.kind}`">
                {{ row.text }}
              </li>
            </ul>
            <p v-else-if="diff.files.length === 0" class="pane__note">两个版本内容一致{{ diff.from.ref === diff.to.ref ? '（无前序修订可对照）' : '' }}。</p>
            <p v-else class="pane__note">流程结构无变化（仅文件内容调整）。</p>
          </section>
          <section class="pane__section" aria-label="文件差异">
            <h3 class="pane__section-title">文件差异</h3>
            <ul class="pane__files">
              <li v-for="file in diff.files" :key="file.path" class="file-diff">
                <button
                  type="button"
                  class="file-diff__head"
                  :aria-expanded="expandedFiles.has(file.path)"
                  @click="toggleFile(file.path)"
                >
                  <span class="file-diff__change" :class="`file-diff__change--${file.change}`">{{ CHANGE_LABELS[file.change] }}</span>
                  <code class="pane__code">{{ file.path }}</code>
                  <span class="file-diff__counts">+{{ file.lines_added }} −{{ file.lines_removed }}</span>
                  <svg
                    class="file-diff__chevron"
                    :class="{ 'file-diff__chevron--open': expandedFiles.has(file.path) }"
                    viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" aria-hidden="true"
                  >
                    <path d="m9 6 6 6-6 6" />
                  </svg>
                </button>
                <pre v-if="expandedFiles.has(file.path)" class="diff-pre"><span
                  v-for="(line, index) in file.diff.split('\n')"
                  :key="index"
                  :class="diffLineClass(line)"
                >{{ line }}</span></pre>
                <p v-if="file.truncated && expandedFiles.has(file.path)" class="pane__note">差异超长已截断，完整内容可查看原始配置。</p>
              </li>
            </ul>
          </section>
        </template>
      </div>

      <!-- 校验：最新校验结果 + 问题定位到节点 -->
      <div v-else class="pane">
        <div v-if="!latestCheck" class="workspace__placeholder">
          <p class="workspace__hint-title">暂无校验结果</p>
          <p class="workspace__hint-text">助手在对话中校验技能文件后，这里会展示每个问题对应的节点与原因。</p>
        </div>
        <template v-else>
          <section class="pane__section" aria-label="最新校验">
            <h3 class="pane__section-title">最新校验</h3>
            <p :class="latestCheck.valid ? 'check-banner check-banner--ok' : 'check-banner check-banner--fail'">
              {{ latestCheck.valid ? '校验通过：可保存为个人修订。' : `校验未通过：${latestCheck.issues.length} 个问题。` }}
              <span v-if="latestCheck.truncated">（问题较多，仅显示前 {{ latestCheck.issues.length }} 项）</span>
            </p>
            <ul v-if="!latestCheck.valid" class="pane__issues">
              <li v-for="(issue, index) in latestCheck.issues" :key="index" class="issue">
                <div class="issue__head">
                  <span class="issue__code">{{ issue.code }}</span>
                  <code v-if="issue.node_id" class="pane__code">{{ issue.node_id }}</code>
                  <button
                    v-if="issue.node_id"
                    type="button"
                    class="issue__locate"
                    title="在流程预览中定位该节点"
                    @click="locateNode(issue.node_id)"
                  >
                    定位节点
                  </button>
                </div>
                <p class="issue__reason">{{ issue.reason }}</p>
                <p v-if="issue.fix_hint" class="issue__hint">修正提示：{{ issue.fix_hint }}</p>
              </li>
            </ul>
          </section>
          <p class="pane__note">共 {{ checkCount }} 次校验，显示最新一次；校验针对当前制作的文件集，不含运行验证。</p>
        </template>
      </div>
    </div>
    <footer class="workspace__footer">
      <button
        type="button"
        class="workspace__action"
        :disabled="!chat.activeSkillId || loading || !hasDraft || saving"
        :title="hasDraft ? '草稿过统一校验后保存为新个人修订，本人即可使用' : '没有未保存草稿（在对话中修改产生草稿后可保存）'"
        @click="saveRevision"
      >
        <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">
          <path d="M5 12.5 10 17.5 19 7" />
        </svg>
        {{ saving ? '保存中…' : '保存修订' }}
      </button>
      <button
        type="button"
        class="workspace__action workspace__action--ghost"
        :class="{ 'workspace__action--active': trialOpen }"
        :disabled="!chat.activeSkillId || loading || !workflow || hasAskUserNode"
        :title="hasAskUserNode ? '流程包含用户交互节点，请在对话中试运行' : '按当前制作内容发起试运行'"
        @click="toggleTrial"
      >
        <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">
          <path d="M8 5.5v13l11-6.5-11-6.5Z" />
        </svg>
        试运行
      </button>
      <span v-if="savedNote" class="workspace__footer-note workspace__footer-note--ok">{{ savedNote }}</span>
      <span v-else-if="saveError" class="workspace__footer-note workspace__footer-note--error">{{ saveError }}——请在对话中继续修正后重试</span>
      <ul v-if="saveIssues?.length" class="pane__issues workspace__save-issues" aria-label="校验问题清单">
        <li v-for="(issue, index) in saveIssues" :key="index" class="issue">
          <div class="issue__head">
            <span class="issue__code">{{ issue.code }}</span>
            <code v-if="issue.node_id" class="pane__code">{{ issue.node_id }}</code>
            <code class="pane__code">{{ issue.config_path }}</code>
          </div>
          <p class="issue__reason">{{ issue.reason }}</p>
          <p v-if="issue.fix_hint" class="issue__hint">修正提示：{{ issue.fix_hint }}</p>
        </li>
      </ul>
    </footer>
  </aside>
</template>

<style scoped>
.workspace {
  display: flex;
  flex-direction: column;
  background: var(--panel-bg);
  border-left: 1px solid var(--border);
  position: relative;
  min-width: 320px;
  min-height: 0;
}
.workspace__resizer {
  position: absolute;
  left: -3px;
  top: 0;
  bottom: 0;
  width: 7px;
  cursor: col-resize;
  z-index: 5;
}
.workspace__resizer:focus-visible {
  outline: 2px solid var(--accent);
  outline-offset: 1px;
  border-radius: 4px;
}
.workspace__header {
  flex: none;
  height: 48px;
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
  padding: 0 10px 0 16px;
  border-bottom: 1px solid var(--border);
}
.workspace__eyebrow {
  font-size: 13px;
  color: var(--text-secondary);
}
.workspace__intro {
  flex: none;
  padding: 16px 16px 10px;
}
.workspace__title {
  margin: 0 0 4px;
  font-size: 16px;
  font-weight: 600;
  color: var(--text);
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}
.workspace__subtitle {
  margin: 0;
  font-size: 12px;
  color: var(--text-secondary);
}
.workspace__close {
  width: 28px;
  height: 28px;
  display: grid;
  place-items: center;
  border: none;
  border-radius: 7px;
  background: transparent;
  color: var(--text-secondary);
  cursor: pointer;
}
.workspace__close svg {
  width: 16px;
  height: 16px;
}
.workspace__close:hover {
  background: var(--hover-bg);
}
.workspace__tabs {
  flex: none;
  display: flex;
  gap: 2px;
  padding: 6px 12px 0;
  border-bottom: 1px solid var(--border);
}
.workspace__tab {
  border: none;
  background: transparent;
  font-size: 13px;
  color: var(--text-secondary);
  padding: 7px 10px 9px;
  cursor: pointer;
  border-bottom: 2px solid transparent;
  margin-bottom: -1px;
}
.workspace__tab--active {
  color: var(--text);
  font-weight: 500;
  border-bottom-color: var(--text);
}
.workspace__body {
  flex: 1;
  overflow-y: auto;
  min-height: 0;
}
.workspace__placeholder {
  padding: 56px 28px;
  text-align: center;
}
.workspace__hint-title {
  margin: 0 0 8px;
  font-size: 14px;
  font-weight: 500;
  color: var(--text);
}
.workspace__hint-text {
  margin: 0;
  font-size: 13px;
  line-height: 1.7;
  color: var(--text-faint);
}
.workspace__footer {
  flex: none;
  padding: 10px 16px;
  border-top: 1px solid var(--border);
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 10px;
}
.workspace__footer-note {
  flex: 1 1 100%;
  font-size: 12px;
  line-height: 1.5;
  word-break: break-all;
}
.workspace__footer-note--ok {
  color: var(--success);
}
.workspace__footer-note--error {
  color: var(--danger);
}
/* F5/问题 8：保存失败的问题清单与校验标签同构，整行铺开可滚动 */
.workspace__save-issues {
  flex: 1 1 100%;
  max-height: 200px;
  overflow: auto;
  margin: 0;
}
.workspace__action--ghost {
  border-color: var(--accent);
  background: var(--card-bg);
  color: var(--accent);
}
.workspace__action--ghost:hover:not(:disabled) {
  background: var(--accent-bg);
}
.workspace__action {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  border: 1px solid var(--accent);
  border-radius: 8px;
  background: var(--accent-solid);
  color: var(--text-on-accent);
  font-size: 13px;
  padding: 7px 14px;
  cursor: pointer;
}
.workspace__action svg {
  width: 13px;
  height: 13px;
}
.workspace__action:hover:not(:disabled) {
  background: var(--accent-solid-hover);
}
.workspace__action:disabled {
  border-color: var(--border);
  background: var(--hover-bg);
  color: var(--text-faint);
  cursor: not-allowed;
}
.workspace__action--active {
  background: var(--accent-bg);
  color: var(--accent);
}

.trial {
  border: 1px solid var(--border);
  border-radius: 10px;
  padding: 12px;
  background: var(--panel-bg);
}
.trial__dismiss {
  width: 24px;
  height: 24px;
  display: grid;
  place-items: center;
  border: none;
  border-radius: 6px;
  background: transparent;
  color: var(--text-secondary);
  cursor: pointer;
}
.trial__dismiss svg {
  width: 13px;
  height: 13px;
}
.trial__dismiss:hover {
  background: var(--hover-bg-strong);
}
.trial__note {
  margin: 0 0 10px;
}
.trial__form {
  display: flex;
  flex-direction: column;
  gap: 8px;
}
.trial__field {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 10px;
}
.trial__field-label {
  display: flex;
  align-items: center;
  gap: 6px;
  font-size: 13px;
  color: var(--text);
  min-width: 0;
}
.trial__input {
  width: 150px;
  border: 1px solid var(--border);
  border-radius: 8px;
  padding: 6px 8px;
  font-size: 13px;
  color: var(--text);
  background: var(--card-bg);
}
.trial__input:focus-visible {
  outline: 2px solid var(--accent);
  outline-offset: 1px;
}
.trial__checkbox {
  width: 16px;
  height: 16px;
  accent-color: var(--accent);
}
.trial__error {
  margin: 0;
  font-size: 12.5px;
  line-height: 1.6;
  color: var(--danger-text);
}
.trial__start {
  align-self: flex-start;
  border: 1px solid var(--accent);
  border-radius: 8px;
  background: var(--accent-solid);
  color: var(--text-on-accent);
  font-size: 13px;
  padding: 7px 14px;
  cursor: pointer;
}
.trial__start:hover:not(:disabled) {
  background: var(--accent-solid-hover);
}
.trial__start:disabled {
  border-color: var(--border);
  background: var(--hover-bg);
  color: var(--text-faint);
  cursor: not-allowed;
}
.trial__result-head {
  display: flex;
  align-items: center;
  gap: 8px;
  flex-wrap: wrap;
  margin-bottom: 8px;
}
.trial__mode {
  font-size: 12.5px;
  font-weight: 500;
  color: var(--text);
}
.trial__status {
  font-size: 11.5px;
  border-radius: 999px;
  padding: 1px 9px;
}
.trial__status--ok {
  background: var(--success-bg);
  color: var(--success-text);
}
.trial__status--fail {
  background: var(--danger-bg);
  color: var(--danger-text);
}
.trial__status--live {
  background: var(--accent-bg);
  color: var(--accent);
}
.trial__source {
  font-size: 11.5px;
  color: var(--warn-badge-text);
  background: var(--warn-badge-bg);
  border-radius: 999px;
  padding: 1px 9px;
}
.trial__steps {
  list-style: none;
  margin: 0;
  padding: 0;
  display: flex;
  flex-direction: column;
  gap: 6px;
}
.trial__step {
  border: 1px solid var(--border);
  border-radius: 8px;
  background: var(--card-bg);
  padding: 7px 9px;
  display: flex;
  align-items: center;
  gap: 7px;
  flex-wrap: wrap;
}
.trial__step--failed {
  border-color: var(--danger-border);
}
.trial__step-type {
  font-size: 12px;
  font-weight: 500;
  color: var(--text);
}
.trial__step-status {
  margin-left: auto;
  font-size: 12px;
  color: var(--text-secondary);
}
.trial__step-summary {
  margin: 0;
  width: 100%;
  font-size: 12px;
  line-height: 1.5;
  color: var(--text-secondary);
  word-break: break-all;
}
.trial__step-summary--dim {
  color: var(--text-faint);
}
.trial__output {
  margin: 10px 0 0;
  display: flex;
  flex-direction: column;
  gap: 4px;
}
.trial__output dt {
  font-size: 12px;
  color: var(--text-faint);
}
.trial__output dd {
  margin: 0;
  font-size: 12px;
  word-break: break-all;
}

.pane {
  padding: 14px 16px 20px;
}
.pane__subviews {
  display: flex;
  align-items: center;
  gap: 4px;
  margin-bottom: 14px;
}
.pane__source-toggle {
  margin-left: auto;
  display: flex;
  border: 1px solid var(--border);
  border-radius: 999px;
  overflow: hidden;
}
.pane__source {
  border: none;
  background: var(--card-bg);
  color: var(--text-secondary);
  font-size: 12px;
  padding: 4px 10px;
  cursor: pointer;
}
.pane__source--active {
  background: var(--btn-primary-bg);
  color: var(--btn-primary-text);
}
.pane__subview {
  border: 1px solid var(--border);
  border-radius: 999px;
  background: var(--card-bg);
  color: var(--text-secondary);
  font-size: 12.5px;
  padding: 5px 12px;
  cursor: pointer;
}
.pane__subview--active {
  border-color: var(--accent);
  background: var(--accent-bg);
  color: var(--accent);
}
.pane__section {
  margin-bottom: 18px;
}
.pane__section-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
}
.pane__section-title {
  margin: 0 0 8px;
  font-size: 12px;
  font-weight: 600;
  letter-spacing: 0.02em;
  color: var(--text-faint);
  text-transform: uppercase;
}
.pane__section-head .pane__section-title {
  margin: 0;
}
.pane__run-select {
  max-width: 190px;
  border: 1px solid var(--border);
  border-radius: 8px;
  background: var(--card-bg);
  color: var(--text);
  font-size: 12.5px;
  padding: 4px 6px;
  cursor: pointer;
}
.pane__legend {
  margin: 8px 0 0;
  font-size: 12px;
  color: var(--text-secondary);
  display: flex;
  align-items: center;
  gap: 6px;
  flex-wrap: wrap;
}
.pane__legend-dot {
  width: 8px;
  height: 8px;
  border-radius: 50%;
  display: inline-block;
  margin-left: 6px;
}
.pane__legend-dot--hit {
  background: var(--success);
}
.pane__legend-dot--miss {
  background: var(--card-bg);
  border: 1.5px solid var(--border-strong);
}
.pane__inputs {
  list-style: none;
  margin: 0;
  padding: 0;
  display: flex;
  flex-direction: column;
  gap: 6px;
}
.pane__input {
  display: flex;
  align-items: center;
  gap: 8px;
  font-size: 13px;
  color: var(--text);
}
.pane__input-type {
  font-size: 12px;
  color: var(--text-faint);
}
.pane__input-required {
  font-size: 11.5px;
  color: var(--warn-badge-text);
  background: var(--notice-bg);
  border-radius: 999px;
  padding: 1px 8px;
}
.pane__code {
  font-family: ui-monospace, SFMono-Regular, Consolas, monospace;
  font-size: 12px;
  color: var(--text-secondary);
  background: var(--hover-bg);
  border-radius: 4px;
  padding: 1px 5px;
}
.pane__flow {
  list-style: none;
  margin: 0;
  padding: 0;
  display: flex;
  flex-direction: column;
}
.pane__note {
  margin: 8px 0 0;
  font-size: 12px;
  line-height: 1.6;
  color: var(--text-faint);
}
.pane__note--lead {
  margin: 0 0 14px;
}
.pane__doc {
  margin: 0;
  padding: 12px;
  border: 1px solid var(--border);
  border-radius: 10px;
  background: var(--panel-bg);
  font-size: 12.5px;
  line-height: 1.7;
  color: var(--text);
  white-space: pre-wrap;
  word-break: break-word;
}
.pane__doc--code {
  font-family: ui-monospace, SFMono-Regular, Consolas, monospace;
  font-size: 12px;
  color: var(--text);
}
.pane__diff-refs {
  display: flex;
  align-items: center;
  gap: 8px;
  margin-bottom: 14px;
  flex-wrap: wrap;
}
.pane__ref-field {
  display: flex;
  align-items: center;
  gap: 5px;
  font-size: 12.5px;
  color: var(--text-secondary);
}
.pane__ref-field select {
  border: 1px solid var(--border);
  border-radius: 8px;
  background: var(--card-bg);
  color: var(--text);
  font-size: 12.5px;
  padding: 4px 6px;
  cursor: pointer;
}
.pane__ref-arrow {
  color: var(--text-faint);
}
.pane__summary {
  list-style: none;
  margin: 0;
  padding: 0;
  display: flex;
  flex-direction: column;
  gap: 5px;
}
.summary-row {
  font-size: 13px;
  line-height: 1.6;
  color: var(--text);
  padding-left: 10px;
  border-left: 2.5px solid var(--border);
}
.summary-row--add {
  border-left-color: var(--success);
}
.summary-row--remove {
  border-left-color: var(--danger);
}
.summary-row--modify {
  border-left-color: var(--warn);
}
.summary-row--info {
  border-left-color: var(--accent);
}
.pane__files {
  list-style: none;
  margin: 0;
  padding: 0;
  display: flex;
  flex-direction: column;
  gap: 8px;
}
.file-diff {
  border: 1px solid var(--border);
  border-radius: 10px;
  overflow: hidden;
}
.file-diff__head {
  width: 100%;
  display: flex;
  align-items: center;
  gap: 8px;
  border: none;
  background: var(--panel-bg);
  padding: 8px 10px;
  cursor: pointer;
  text-align: left;
}
.file-diff__head:hover {
  background: var(--hover-bg);
}
.file-diff__change {
  flex: none;
  font-size: 11.5px;
  border-radius: 999px;
  padding: 1px 8px;
}
.file-diff__change--added {
  background: var(--success-bg);
  color: var(--success-text);
}
.file-diff__change--removed {
  background: var(--danger-bg);
  color: var(--danger-text);
}
.file-diff__change--modified {
  background: var(--warn-badge-bg);
  color: var(--warn-badge-text);
}
.file-diff__head .pane__code {
  background: transparent;
  padding: 0;
}
.file-diff__counts {
  margin-left: auto;
  font-size: 12px;
  color: var(--text-secondary);
  font-variant-numeric: tabular-nums;
}
.file-diff__chevron {
  width: 13px;
  height: 13px;
  color: var(--text-faint);
  transition: transform 0.15s ease;
}
.file-diff__chevron--open {
  transform: rotate(90deg);
}
.diff-pre {
  margin: 0;
  padding: 8px 0;
  background: var(--card-bg);
  font-family: ui-monospace, SFMono-Regular, Consolas, monospace;
  font-size: 11.5px;
  line-height: 1.55;
  overflow-x: auto;
  border-top: 1px solid var(--divider);
}
.diff-pre span {
  display: block;
  padding: 0 10px;
  white-space: pre;
  color: var(--text-secondary);
}
.diff-line__head {
  color: var(--text-faint);
}
.diff-line__meta {
  color: var(--accent);
}
.diff-line__add {
  background: var(--success-bg);
  color: var(--success-text);
}
.diff-line__del {
  background: var(--danger-bg);
  color: var(--danger-text);
}
.check-banner {
  margin: 0;
  border-radius: 10px;
  padding: 10px 12px;
  font-size: 13px;
  line-height: 1.6;
}
.check-banner--ok {
  background: var(--success-bg);
  color: var(--success-text);
}
.check-banner--fail {
  background: var(--danger-bg);
  color: var(--danger-text);
}
.pane__issues {
  list-style: none;
  margin: 10px 0 0;
  padding: 0;
  display: flex;
  flex-direction: column;
  gap: 10px;
}
.issue {
  border: 1px solid var(--danger-border);
  border-radius: 10px;
  padding: 10px 12px;
}
.issue__head {
  display: flex;
  align-items: center;
  gap: 8px;
  flex-wrap: wrap;
}
.issue__code {
  font-size: 12px;
  font-weight: 500;
  color: var(--danger-text);
}
.issue__locate {
  margin-left: auto;
  border: 1px solid var(--border);
  border-radius: 7px;
  background: var(--card-bg);
  color: var(--accent);
  font-size: 12px;
  padding: 3px 9px;
  cursor: pointer;
}
.issue__locate:hover {
  border-color: var(--accent);
  background: var(--accent-bg);
}
.issue__reason {
  margin: 6px 0 0;
  font-size: 13px;
  line-height: 1.6;
  color: var(--text);
}
.issue__hint {
  margin: 4px 0 0;
  font-size: 12px;
  line-height: 1.6;
  color: var(--notice-text);
}

.flow-row {
  display: flex;
  gap: 10px;
  padding: 8px 8px;
  margin: 0 -8px;
  border-radius: 8px;
  border-bottom: 1px dashed var(--divider);
  transition: background 0.15s ease;
}
.flow-row:last-child {
  border-bottom: none;
}
.flow-row__dot {
  flex: none;
  width: 9px;
  height: 9px;
  margin-top: 5px;
  border-radius: 50%;
  background: var(--text-faint);
}
.flow-row--tool .flow-row__dot {
  background: var(--accent-solid);
}
.flow-row--condition .flow-row__dot {
  background: var(--warn);
}
.flow-row--ask_user .flow-row__dot {
  background: var(--violet);
}
.flow-row--output .flow-row__dot {
  background: var(--success);
}
/* 执行对照：命中=绿底；未执行=整体淡化（定义仍在，属未走分支） */
.flow-row--hit {
  background: var(--success-bg);
}
.flow-row--hit .flow-row__dot {
  box-shadow: 0 0 0 3px var(--success-border);
}
.flow-row--miss {
  opacity: 0.45;
}
.flow-row--miss .flow-row__dot {
  background: var(--border-strong) !important;
}
/* 校验定位：短暂高亮后回落 */
.flow-row--highlight {
  animation: flow-highlight 2.4s ease;
}
@keyframes flow-highlight {
  0% { background: var(--highlight-bg); box-shadow: inset 0 0 0 2px var(--notice-border); }
  60% { background: var(--highlight-bg); box-shadow: inset 0 0 0 2px var(--notice-border); }
  100% { background: transparent; box-shadow: none; }
}
.flow-row__main {
  flex: 1;
  min-width: 0;
}
.flow-row__head {
  display: flex;
  align-items: center;
  gap: 7px;
  flex-wrap: wrap;
}
.flow-row__type {
  font-size: 12.5px;
  font-weight: 500;
  color: var(--text);
}
.flow-row__entry {
  font-size: 11.5px;
  color: var(--accent);
  background: var(--accent-bg);
  border-radius: 999px;
  padding: 1px 8px;
}
.flow-row__tool {
  font-size: 11.5px;
  color: var(--text-secondary);
}
.flow-row__branches {
  margin-top: 4px;
  display: flex;
  flex-direction: column;
  gap: 2px;
}
.flow-row__branch {
  font-size: 12px;
  color: var(--text-faint);
}
.flow-row__branch--taken {
  color: var(--success-text);
  font-weight: 500;
}

/* ---- 窄屏覆盖视图（P10-06）：<768 全宽，操作目标放大到触屏尺寸 ---- */
@media (max-width: 767px) {
  .workspace__header {
    height: 52px;
    padding: 0 8px 0 16px;
  }
  .workspace__close {
    width: var(--touch-target);
    height: var(--touch-target);
  }
  .workspace__tab {
    padding: 12px 12px;
    min-height: var(--touch-target);
  }
  .workspace__action,
  .trial__start {
    min-height: var(--touch-target);
  }
  .workspace__footer {
    padding: 8px 12px 12px;
  }
  .pane {
    padding: 12px 12px 28px;
  }
  .pane__subview,
  .pane__source {
    padding: 8px 12px;
    min-height: 36px;
  }
  .pane__run-select {
    max-width: 150px;
  }
  /* 输入行与试运行字段在窄屏改为纵向，避免标签被压成多行 */
  .trial__field {
    flex-direction: column;
    align-items: stretch;
    gap: 4px;
  }
  .trial__input {
    width: 100%;
  }
  .issue__locate,
  .file-diff__head {
    min-height: 36px;
  }
}
</style>
