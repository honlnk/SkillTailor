<script setup lang="ts">
/**
 * 右侧工作区（P07-03）：技能成果详情——流程/修改/校验三个标签 + 说明与
 * 原始配置入口（流程页内切换预览/说明/原始配置）。展开后 320～640px 可拖拽
 * 调宽（初值 400）；首次生成自动展开由 chat store 驱动（每会话一次），
 * 用户主动关闭后不因状态更新自动打开。保存与试运行操作在 P07-05/06 接入。
 */
import { computed, onBeforeUnmount, ref, watch } from 'vue'
import type { SkillRevisionItem, SkillSummary, WorkflowDefinition, WorkflowNode } from '@agent-platform/api-client'
import { userApi } from '../../lib/api'
import { useChatStore } from '../../stores/chat'

const chat = useChatStore()
const tab = ref<'flow' | 'changes' | 'checks'>('flow')
/** 流程页子视图：预览 / 说明（SKILL.md）/ 原始配置（workflow.json）。 */
const flowView = ref<'preview' | 'readme' | 'raw'>('preview')

const summary = ref<SkillSummary | null>(null)
const workflow = ref<WorkflowDefinition | null>(null)
const revisions = ref<SkillRevisionItem[]>([])
const readme = ref<string>('')
const rawConfig = ref<string>('')
const loading = ref(false)
const loadError = ref<string | null>(null)

async function load(skillId: string): Promise<void> {
  loading.value = true
  loadError.value = null
  summary.value = null
  workflow.value = null
  revisions.value = []
  readme.value = ''
  rawConfig.value = ''
  flowView.value = 'preview'
  try {
    const [s, w, r, md, raw] = await Promise.all([
      userApi.skillSummary(skillId),
      userApi.skillWorkflow(skillId),
      userApi.skillRevisions(skillId),
      userApi.skillFile(skillId, 'SKILL.md').catch(() => ({ path: 'SKILL.md', content: '' })),
      userApi.skillFile(skillId, 'workflow.json').catch(() => ({ path: 'workflow.json', content: '' })),
    ])
    summary.value = s
    workflow.value = w.workflow
    revisions.value = r.revisions
    readme.value = md.content
    rawConfig.value = raw.content
  } catch (err) {
    loadError.value = err instanceof Error ? err.message : '技能加载失败'
  } finally {
    loading.value = false
  }
}

watch(
  () => chat.activeSkillId,
  (skillId) => {
    if (skillId) void load(skillId)
  },
  { immediate: true },
)

/** 无摘要时的名称兜底：从会话成果事件取。 */
const artifactName = computed(() => {
  if (summary.value) return summary.value.name
  const all = Object.values(chat.artifactsByRun).flat()
  return all.find((a) => a.skill_id === chat.activeSkillId)?.name ?? '技能'
})

const hasDraft = computed(() => summary.value?.has_draft === true)
const savedLabel = computed(() =>
  summary.value ? `个人修订 ${summary.value.revision_no}` : '')

/** 最新校验结果（会话内时间正序，取末位）；校验针对当前制作的文件集。 */
const latestCheck = computed(() => {
  const rows = chat.checkResults
  return rows.length > 0 ? rows[rows.length - 1] : null
})

const checkCount = computed(() => chat.checkResults.length)

// ---- 流程预览：四类节点 + 输入规范 + 分支目标 ---------------------------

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
  branches: Array<{ label: string; target: string }>
}

const flowRows = computed<FlowRow[]>(() => {
  const wf = workflow.value
  if (!wf) return []
  return wf.nodes.map((node) => {
    const branches: FlowRow['branches'] = []
    if (node.next) branches.push({ label: '下一步', target: node.next })
    if (node.true) branches.push({ label: '成立', target: node.true })
    if (node.false) branches.push({ label: '不成立', target: node.false })
    if (node.on_accept) branches.push({ label: '同意', target: node.on_accept })
    if (node.on_reject) branches.push({ label: '拒绝', target: node.on_reject })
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
  chat.workspaceOpen = false
}

defineExpose({ onPointerMove, onPointerUp })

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
      <div class="workspace__title-group">
        <span class="workspace__title" :title="artifactName">{{ artifactName }}</span>
        <span
          v-if="hasDraft"
          class="workspace__state workspace__state--draft"
        >未保存草稿</span>
        <span
          v-else-if="savedLabel"
          class="workspace__state workspace__state--saved"
        >{{ savedLabel }}</span>
      </div>
      <button type="button" class="workspace__close" title="收起工作区" aria-label="收起工作区" @click="onClose">
        <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.9" stroke-linecap="round" aria-hidden="true">
          <path d="m9 6 6 6-6 6" />
        </svg>
      </button>
    </header>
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

      <!-- 流程：预览 / 说明 / 原始配置（详情入口） -->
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
        </div>

        <template v-if="flowView === 'preview'">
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
              <li v-for="row in flowRows" :key="row.id" class="flow-row" :class="`flow-row--${row.type}`">
                <span class="flow-row__dot" aria-hidden="true"></span>
                <div class="flow-row__main">
                  <div class="flow-row__head">
                    <span class="flow-row__type">{{ row.typeLabel }}</span>
                    <code class="pane__code" :title="row.id">{{ row.id }}</code>
                    <span v-if="row.isEntry" class="flow-row__entry">入口</span>
                    <span v-if="row.tool" class="flow-row__tool">{{ row.tool }}</span>
                  </div>
                  <div v-if="row.branches.length > 0" class="flow-row__branches">
                    <span v-for="branch in row.branches" :key="branch.label" class="flow-row__branch">
                      {{ branch.label }} → <code class="pane__code">{{ branch.target }}</code>
                    </span>
                  </div>
                </div>
              </li>
            </ol>
            <p class="pane__note">预览为只读定义视图，不代表已执行；执行路径标注在后续阶段接入。</p>
          </section>
        </template>

        <pre v-else-if="flowView === 'readme'" class="pane__doc">{{ readme || '（无说明内容）' }}</pre>
        <pre v-else class="pane__doc pane__doc--code">{{ rawConfig || '（无配置内容）' }}</pre>
      </div>

      <!-- 修改：草稿状态 + 修订历史 -->
      <div v-else-if="tab === 'changes'" class="pane">
        <section class="pane__section" aria-label="当前状态">
          <h3 class="pane__section-title">当前状态</h3>
          <div class="pane__statusline">
            <span :class="hasDraft ? 'workspace__state workspace__state--draft' : 'workspace__state workspace__state--saved'">
              {{ hasDraft ? '有未保存草稿（对话修改后更新）' : savedLabel }}
            </span>
          </div>
          <p class="pane__note">保存产生新的个人修订；历史修订与运行不受影响，可继续查看。</p>
        </section>
        <section class="pane__section" aria-label="修订历史">
          <h3 class="pane__section-title">修订历史</h3>
          <ul class="pane__revisions">
            <li v-for="rev in revisions" :key="rev.revision_id" class="revision">
              <div class="revision__head">
                <span class="revision__no">修订 {{ rev.revision_no }}</span>
                <span v-if="rev.display_version" class="revision__version">{{ rev.display_version }}</span>
                <span v-if="rev.is_current" class="revision__current">当前</span>
              </div>
              <span class="revision__meta">{{ rev.file_count }} 个文件 · {{ rev.created_at ?? '' }}</span>
            </li>
          </ul>
          <p class="pane__note">文件级差异对比在下一阶段接入。</p>
        </section>
      </div>

      <!-- 校验：最新校验结果 + 问题定位 -->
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
      <span class="workspace__footer-hint">保存到我的技能与试运行将在后续阶段接入</span>
    </footer>
  </aside>
</template>

<style scoped>
.workspace {
  display: flex;
  flex-direction: column;
  background: #ffffff;
  border-left: 1px solid #ececef;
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
  outline: 2px solid #2563eb;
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
  border-bottom: 1px solid #ececef;
}
.workspace__title-group {
  display: flex;
  align-items: center;
  gap: 8px;
  min-width: 0;
}
.workspace__title {
  font-size: 14px;
  font-weight: 600;
  color: #1f2937;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}
.workspace__state {
  flex: none;
  font-size: 12px;
  border-radius: 999px;
  padding: 2px 9px;
}
.workspace__state--saved {
  background: #dcfce7;
  color: #15803d;
}
.workspace__state--draft {
  background: #fef3c7;
  color: #b45309;
}
.workspace__close {
  width: 28px;
  height: 28px;
  display: grid;
  place-items: center;
  border: none;
  border-radius: 7px;
  background: transparent;
  color: #6b7280;
  cursor: pointer;
}
.workspace__close svg {
  width: 16px;
  height: 16px;
}
.workspace__close:hover {
  background: #f3f4f6;
}
.workspace__tabs {
  flex: none;
  display: flex;
  gap: 2px;
  padding: 6px 12px 0;
  border-bottom: 1px solid #ececef;
}
.workspace__tab {
  border: none;
  background: transparent;
  font-size: 13px;
  color: #6b7280;
  padding: 7px 10px 9px;
  cursor: pointer;
  border-bottom: 2px solid transparent;
  margin-bottom: -1px;
}
.workspace__tab--active {
  color: #111827;
  font-weight: 500;
  border-bottom-color: #111827;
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
  color: #374151;
}
.workspace__hint-text {
  margin: 0;
  font-size: 13px;
  line-height: 1.7;
  color: #9ca3af;
}
.workspace__footer {
  flex: none;
  padding: 10px 16px;
  border-top: 1px solid #ececef;
}
.workspace__footer-hint {
  font-size: 12px;
  color: #9ca3af;
}

.pane {
  padding: 14px 16px 20px;
}
.pane__subviews {
  display: flex;
  gap: 4px;
  margin-bottom: 14px;
}
.pane__subview {
  border: 1px solid #e5e7eb;
  border-radius: 999px;
  background: #ffffff;
  color: #6b7280;
  font-size: 12.5px;
  padding: 5px 12px;
  cursor: pointer;
}
.pane__subview--active {
  border-color: #2563eb;
  background: #eff6ff;
  color: #2563eb;
}
.pane__section {
  margin-bottom: 18px;
}
.pane__section-title {
  margin: 0 0 8px;
  font-size: 12px;
  font-weight: 600;
  letter-spacing: 0.02em;
  color: #9ca3af;
  text-transform: uppercase;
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
  color: #374151;
}
.pane__input-type {
  font-size: 12px;
  color: #9ca3af;
}
.pane__input-required {
  font-size: 11.5px;
  color: #b45309;
  background: #fffbeb;
  border-radius: 999px;
  padding: 1px 8px;
}
.pane__code {
  font-family: ui-monospace, SFMono-Regular, Consolas, monospace;
  font-size: 12px;
  color: #4b5563;
  background: #f3f4f6;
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
.flow-row {
  display: flex;
  gap: 10px;
  padding: 8px 0;
  border-bottom: 1px dashed #f0f0f2;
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
  background: #9ca3af;
}
.flow-row--tool .flow-row__dot {
  background: #2563eb;
}
.flow-row--condition .flow-row__dot {
  background: #d97706;
}
.flow-row--ask_user .flow-row__dot {
  background: #7c3aed;
}
.flow-row--output .flow-row__dot {
  background: #16a34a;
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
  color: #1f2937;
}
.flow-row__entry {
  font-size: 11.5px;
  color: #2563eb;
  background: #eff6ff;
  border-radius: 999px;
  padding: 1px 8px;
}
.flow-row__tool {
  font-size: 11.5px;
  color: #6b7280;
}
.flow-row__branches {
  margin-top: 4px;
  display: flex;
  flex-direction: column;
  gap: 2px;
}
.flow-row__branch {
  font-size: 12px;
  color: #6b7280;
}
.pane__note {
  margin: 8px 0 0;
  font-size: 12px;
  line-height: 1.6;
  color: #9ca3af;
}
.pane__doc {
  margin: 0;
  padding: 12px;
  border: 1px solid #ececef;
  border-radius: 10px;
  background: #f9fafb;
  font-size: 12.5px;
  line-height: 1.7;
  color: #374151;
  white-space: pre-wrap;
  word-break: break-word;
}
.pane__doc--code {
  font-family: ui-monospace, SFMono-Regular, Consolas, monospace;
  font-size: 12px;
  color: #1f2937;
}
.pane__statusline {
  display: flex;
}
.pane__revisions {
  list-style: none;
  margin: 0;
  padding: 0;
  display: flex;
  flex-direction: column;
}
.revision {
  padding: 9px 0;
  border-bottom: 1px dashed #f0f0f2;
  display: flex;
  flex-direction: column;
  gap: 3px;
}
.revision:last-child {
  border-bottom: none;
}
.revision__head {
  display: flex;
  align-items: center;
  gap: 8px;
}
.revision__no {
  font-size: 13px;
  font-weight: 500;
  color: #1f2937;
}
.revision__version {
  font-size: 12px;
  color: #6b7280;
}
.revision__current {
  font-size: 11.5px;
  color: #15803d;
  background: #dcfce7;
  border-radius: 999px;
  padding: 1px 8px;
}
.revision__meta {
  font-size: 12px;
  color: #9ca3af;
}
.check-banner {
  margin: 0;
  border-radius: 10px;
  padding: 10px 12px;
  font-size: 13px;
  line-height: 1.6;
}
.check-banner--ok {
  background: #f0fdf4;
  color: #15803d;
}
.check-banner--fail {
  background: #fef2f2;
  color: #b91c1c;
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
  border: 1px solid #fecaca;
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
  color: #b91c1c;
}
.issue__reason {
  margin: 6px 0 0;
  font-size: 13px;
  line-height: 1.6;
  color: #374151;
}
.issue__hint {
  margin: 4px 0 0;
  font-size: 12px;
  line-height: 1.6;
  color: #92400e;
}
</style>
