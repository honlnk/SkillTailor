<script setup lang="ts">
/**
 * 中间对话区：标题栏 + 居中正文（最大 760px）+ 输入区。滚动策略（P05-08）：
 * 底部时自动跟随新内容；向上阅读暂停跟随，新内容点亮"回到最新"浮动入口，
 * 点击回底并恢复跟随；切换会话从底部开始。
 * 正文条目：用户气泡（右，约 80% 宽）/ AI 正文（左） / 运行过程组 /
 * 问题卡片（历史位置，含已回答）；新会话显示开始示例。过程组回答
 * “做了什么”，完成后收起为一行摘要（组件内部），AI 最终回复与问题
 * 保持可见。当前待处理问题的唯一可提交表单在输入区上方（QuestionForm）。
 */
import { computed, nextTick, onMounted, ref, watch } from 'vue'
import type { ConversationMessageView, RunStatus, UserQuestion } from '@agent-platform/api-client'
import { useChatStore } from '../../stores/chat'
import Composer from './Composer.vue'
import MarkdownContent from './MarkdownContent.vue'
import ProcessGroup from './ProcessGroup.vue'
import QuestionCard from './QuestionCard.vue'
import QuestionForm from './QuestionForm.vue'
import SkillArtifactCard from './SkillArtifactCard.vue'

const chat = useChatStore()
const scroller = ref<HTMLElement | null>(null)
const composer = ref<InstanceType<typeof Composer> | null>(null)
const listToggle = ref<HTMLButtonElement | null>(null)
const workspaceToggle = ref<HTMLButtonElement | null>(null)
const emit = defineEmits<{ (e: 'toggle-list'): void }>()

/** 抽屉关闭后把焦点还给入口（P10-06 键盘可操作/焦点可恢复）。 */
function focusListToggle(): void {
  listToggle.value?.focus()
}

/** 工作区关闭后把焦点还给头部的工作区入口。 */
function focusWorkspaceToggle(): void {
  workspaceToggle.value?.focus()
}
defineExpose({ focusListToggle, focusWorkspaceToggle })

interface TimelineItem {
  key: string
  kind: 'user' | 'assistant' | 'process' | 'question' | 'artifact'
  message?: ConversationMessageView
  runId?: string
  question?: { question_id: string; question: string; choices: string[]; answer: string | null }
  artifact?: { skill_id: string; name: string; action: 'create' | 'save_draft' | 'save_revision'; revision_no?: number; run_id: string; sequence: number }
}

const timeline = computed<TimelineItem[]>(() => {
  const snap = chat.snapshot
  if (!snap) return []
  const items: TimelineItem[] = []
  const knownRuns = new Set<string>(Object.keys(chat.eventsByRun))
  if (snap.active_run) knownRuns.add(snap.active_run.run_id)
  for (const message of snap.messages) {
    items.push({ key: message.id, kind: message.role, message })
    if (message.role === 'user' && message.run_id && knownRuns.has(message.run_id)) {
      items.push({ key: `process:${message.run_id}`, kind: 'process', runId: message.run_id })
      // 技能成果入口（P07-03）：该运行创建/修改的技能，过程组后展示
      for (const artifact of chat.artifactsByRun[message.run_id] ?? []) {
        items.push({ key: `artifact:${message.run_id}:${artifact.skill_id}`, kind: 'artifact', artifact, runId: message.run_id })
      }
      // 问题保留正文历史位置（事件推导，含答案；刷新恢复与实时同源）
      for (const q of chat.questionHistoryOf(message.run_id)) {
        items.push({ key: `question:${q.question_id}`, kind: 'question', question: q, runId: message.run_id })
      }
    }
  }
  return items
})

/** 当前操作表单的目标问题：活动运行的首个 open 问题（唯一提交入口）。 */
const activeQuestion = computed<UserQuestion | null>(() => {
  const snap = chat.snapshot
  if (!snap || snap.active_run?.status !== 'waiting_user') return null
  return snap.open_questions[0] ?? null
})

function runStatusOf(runId: string): RunStatus | null {
  const outcome = chat.runState(runId)
  if (outcome) return outcome.status
  if (chat.activeRun && chat.activeRun.run_id === runId) return chat.activeRun.status
  return null
}

function eventsOf(runId: string) {
  return chat.eventsByRun[runId] ?? []
}

/**
 * 未回答的问题是否已失效（P05-07）：所在运行已终态（取消/失败）后，
 * 该问题不再可作答——历史卡片如实标记，不保留“等待回答”的误导。
 */
function questionInvalidated(runId: string, answer: string | null): boolean {
  if (answer !== null) return false
  const status = runStatusOf(runId)
  return status === 'cancelled' || status === 'failed'
}

const title = computed(() => chat.snapshot?.title || '新对话')

const showHero = computed(() => {
  const snap = chat.snapshot
  return snap !== null && snap.messages.length === 0 && snap.active_run === null
})

const EXAMPLES = ['查询 30 号订单', '制作一个订单查询技能', '统计客户 Company AA 的订单数']

function useExample(text: string): void {
  composer.value?.fill(text)
}

// 底部跟随（P05-08）：用户在底部时跟随新增内容；向上阅读暂停跟随，新内容
// 只点亮"回到最新"入口不强拉滚动；回到底部（含点击入口）恢复跟随。
const stickyBottom = ref(true)
const hasNewContent = ref(false)

function onScroll(): void {
  const el = scroller.value
  if (!el) return
  const atBottom = el.scrollHeight - el.scrollTop - el.clientHeight < 80
  stickyBottom.value = atBottom
  if (atBottom) hasNewContent.value = false
}

const timelineSize = computed(
  () => timeline.value.length + Object.keys(chat.eventsByRun).reduce(
    (sum, runId) => sum + (chat.eventsByRun[runId]?.length ?? 0), 0))

watch([timelineSize, chat.snapshotLoading], async () => {
  if (!stickyBottom.value) {
    if (timelineSize.value > 0) hasNewContent.value = true
    return
  }
  await nextTick()
  const el = scroller.value
  if (el) el.scrollTop = el.scrollHeight
})

// 切换会话从底部开始并恢复跟随（旧会话的阅读位置不带入新会话）
watch(
  () => chat.activeId,
  async () => {
    stickyBottom.value = true
    hasNewContent.value = false
    await nextTick()
    const el = scroller.value
    if (el) el.scrollTop = el.scrollHeight
  },
)

function jumpToLatest(): void {
  const el = scroller.value
  if (el) el.scrollTop = el.scrollHeight
  stickyBottom.value = true
  hasNewContent.value = false
}

onMounted(() => {
  const el = scroller.value
  if (el) el.scrollTop = el.scrollHeight
})

function toggleCategory(): void {
  emit('toggle-list')
}

function toggleWorkspace(): void {
  chat.workspaceOpen = !chat.workspaceOpen
  if (chat.workspaceOpen) chat.pickLatestArtifact()  // P10-05：展开即跟随最新成果
}
</script>

<template>
  <section class="chat" aria-label="对话">
    <header class="chat__header">
      <button
        v-if="chat.categoryCollapsed"
        ref="listToggle"
        type="button"
        class="chat__icon-btn"
        title="展开列表"
        aria-label="展开列表"
        aria-controls="category-panel"
        :aria-expanded="false"
        @click="toggleCategory"
      >
        <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" aria-hidden="true">
          <path d="M4 6h16M4 12h10M4 18h16" />
        </svg>
      </button>
      <h1 class="chat__title" :title="title">{{ title }}</h1>
      <div class="chat__actions">
        <button
          ref="workspaceToggle"
          type="button"
          class="chat__icon-btn"
          :class="{ 'chat__icon-btn--active': chat.workspaceOpen }"
          title="工作区"
          aria-label="工作区"
          :aria-pressed="chat.workspaceOpen"
          @click="toggleWorkspace"
        >
          <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">
            <rect x="3" y="4" width="18" height="16" rx="2" />
            <path d="M14 4v16" />
          </svg>
        </button>
      </div>
    </header>

    <div class="chat__scroll-wrap">
      <div ref="scroller" class="chat__scroll" @scroll="onScroll">
        <div class="chat__body">
          <p v-if="chat.snapshotError" class="chat__error" role="alert">{{ chat.snapshotError }}</p>

          <div v-if="showHero" class="hero">
            <h2 class="hero__title">你好，我是工作助手</h2>
            <p class="hero__text">可以直接提出数据查询任务，也可以在对话中制作技能。</p>
            <div class="hero__examples">
              <button v-for="example in EXAMPLES" :key="example" type="button" class="hero__chip" @click="useExample(example)">
                {{ example }}
              </button>
            </div>
          </div>

          <template v-for="item in timeline" :key="item.key">
            <div v-if="item.kind === 'user'" class="bubble-row bubble-row--user">
              <div class="bubble bubble--user">{{ item.message?.content }}</div>
            </div>
            <div v-else-if="item.kind === 'assistant'" class="bubble-row bubble-row--assistant">
              <div class="assistant">
                <header class="assistant__head">
                  <span class="assistant__avatar" aria-hidden="true">
                    <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.6" stroke-linecap="round" stroke-linejoin="round">
                      <path d="m12 3 1.9 3.9L18 8l-3 3 .7 4.3L12 13.6l-3.7 1.7.7-4.3-3-3 4.1-1.1L12 3Z" />
                    </svg>
                  </span>
                  <span class="assistant__name">工作助手</span>
                </header>
                <div class="assistant__content"><MarkdownContent :source="item.message?.content ?? ''" /></div>
              </div>
            </div>
            <ProcessGroup
              v-else-if="item.kind === 'process'"
              :events="eventsOf(item.runId ?? '')"
              :status="runStatusOf(item.runId ?? '')"
            />
            <QuestionCard
              v-else-if="item.kind === 'question' && item.question"
              :question="item.question.question"
              :choices="item.question.choices"
              :answer="item.question.answer"
              :invalidated="questionInvalidated(item.runId ?? '', item.question.answer)"
            />
            <SkillArtifactCard v-else-if="item.kind === 'artifact' && item.artifact" :artifact="item.artifact" />
          </template>
        </div>
      </div>
      <button
        v-if="!stickyBottom"
        type="button"
        class="chat__jump"
        :class="{ 'chat__jump--fresh': hasNewContent }"
        :aria-label="hasNewContent ? '有新内容，回到最新' : '回到最新'"
        @click="jumpToLatest"
      >
        <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">
          <path d="M12 5v14M5 12l7 7 7-7" />
        </svg>
        <span>{{ hasNewContent ? '新内容' : '回到最新' }}</span>
      </button>
    </div>

    <div class="chat__dock">
      <QuestionForm v-if="activeQuestion" :question="activeQuestion" />
      <Composer ref="composer" />
    </div>
  </section>
</template>

<style scoped>
.chat {
  flex: 1;
  min-width: 400px;
  display: flex;
  flex-direction: column;
  background: var(--main-bg);
  min-height: 0;
}
.chat__header {
  flex: none;
  height: 48px;
  display: flex;
  align-items: center;
  gap: 10px;
  padding: 0 16px;
  border-bottom: 1px solid var(--border);
}
.chat__icon-btn {
  width: 30px;
  height: 30px;
  display: grid;
  place-items: center;
  border: none;
  border-radius: 8px;
  background: transparent;
  color: var(--text-secondary);
  cursor: pointer;
}
.chat__icon-btn svg {
  width: 17px;
  height: 17px;
}
.chat__icon-btn:hover {
  background: var(--hover-bg);
  color: var(--text);
}
.chat__icon-btn--active {
  background: var(--accent-bg);
  color: var(--accent);
}
.chat__title {
  flex: 1;
  min-width: 0;
  font-size: 16px;
  font-weight: 500;
  color: var(--text);
  margin: 0;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}
.chat__actions {
  display: flex;
  gap: 4px;
}
.chat__scroll-wrap {
  flex: 1;
  min-height: 0;
  position: relative;
  display: flex;
}
.chat__scroll {
  flex: 1;
  overflow-y: auto;
  min-height: 0;
}
.chat__jump {
  position: absolute;
  left: 50%;
  bottom: 14px;
  transform: translateX(-50%);
  display: flex;
  align-items: center;
  gap: 6px;
  border: 1px solid var(--border);
  border-radius: 999px;
  background: var(--card-bg);
  color: var(--text-secondary);
  font-size: 12.5px;
  padding: 7px 14px;
  cursor: pointer;
  box-shadow: var(--shadow-card);
}
.chat__jump svg {
  width: 13px;
  height: 13px;
}
.chat__jump:hover {
  border-color: var(--border-strong);
  color: var(--text);
}
.chat__jump--fresh {
  border-color: var(--notice-border);
  background: var(--notice-bg);
  color: var(--notice-text);
}
.chat__dock {
  flex: none;
  max-width: 792px; /* 760 正文轴 + Composer 自带 16px 左右内边距 */
  width: 100%;
  margin: 0 auto;
}
.chat__body {
  max-width: 760px;
  margin: 0 auto;
  padding: 24px 16px 8px;
}
.chat__error {
  margin: 0 0 12px;
  font-size: 13px;
  color: var(--danger-text);
}

.hero {
  padding: 72px 8px 24px;
  text-align: center;
}
.hero__title {
  margin: 0 0 10px;
  font-size: 22px;
  font-weight: 600;
  color: var(--text);
}
.hero__text {
  margin: 0 0 22px;
  font-size: 14.5px;
  color: var(--text-secondary);
  line-height: 1.7;
}
.hero__examples {
  display: flex;
  flex-wrap: wrap;
  justify-content: center;
  gap: 10px;
}
.hero__chip {
  border: 1px solid var(--border);
  background: var(--card-bg);
  border-radius: 999px;
  padding: 8px 16px;
  font-size: 13.5px;
  color: var(--text);
  cursor: pointer;
}
.hero__chip:hover {
  border-color: var(--accent);
  color: var(--accent);
}

.bubble-row {
  display: flex;
  margin: 14px 0;
}
.bubble-row--user {
  justify-content: flex-end;
}
.bubble-row--assistant {
  justify-content: flex-start;
}
.bubble--user {
  max-width: 80%;
  background: var(--hover-bg);
  color: var(--text);
  border-radius: 14px;
  padding: 10px 14px;
  font-size: 15px;
  line-height: 1.7;
  white-space: pre-wrap;
  word-break: break-word;
}

.assistant {
  width: 100%;
}
.assistant__head {
  display: flex;
  align-items: center;
  gap: 8px;
  margin-bottom: 6px;
}
.assistant__avatar {
  width: 26px;
  height: 26px;
  border-radius: 50%;
  display: grid;
  place-items: center;
  background: var(--btn-primary-bg);
  color: var(--btn-primary-text);
}
.assistant__avatar svg {
  width: 15px;
  height: 15px;
}
.assistant__name {
  font-size: 13px;
  font-weight: 500;
  color: var(--text-secondary);
}
.assistant__content {
  font-size: 15px;
  line-height: 1.7;
  color: var(--text);
  white-space: pre-wrap;
  word-break: break-word;
}

/* ---- 窄屏（P10-06）：对话不再强制 400px 最小宽，正文内边距收窄 ---- */
@media (max-width: 1023px) {
  .chat {
    min-width: 0;
  }
}
@media (max-width: 767px) {
  .chat__header {
    padding: 0 10px;
    gap: 6px;
  }
  .chat__icon-btn {
    width: var(--touch-target);
    height: var(--touch-target);
  }
  .chat__body {
    padding: 16px 12px 8px;
  }
  .hero {
    padding: 40px 4px 16px;
  }
  .bubble--user {
    max-width: 92%;
    font-size: 14.5px;
  }
  .chat__jump {
    min-height: 36px;
  }
}
</style>
