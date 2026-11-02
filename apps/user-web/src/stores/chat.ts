/**
 * 对话工作区状态：会话列表 + 当前会话快照 + 运行事件流（P05-05）。
 *
 * 恢复模型（与后端 P05-04 对齐）：快照是基线，事件流只消费快照之后的部分
 * （active_run.last_sequence 为游标）；本地不推进流程，终态/问题都以
 * 服务端落库结果为准——run_finished/error 后重取快照拿 assistant 消息，
 * user_question 后重取快照拿 open_questions。
 */
import { defineStore } from 'pinia'
import { computed, reactive, ref } from 'vue'
import type {
  ConversationListItem,
  ConversationSnapshot,
  EventEnvelope,
  RunStatus,
} from '@agent-platform/api-client'
import { userApi } from '../lib/api'

export type NavEntry = 'chat' | 'skills' | 'repository' | 'runs'

/** 运行的收敛结果（终态或等待回答），从事件流累积；离开页面即丢弃。 */
interface RunOutcome {
  status: RunStatus
  error?: { code: string; message?: string }
}

/** 模块级：EventSource 不需要响应式。 */
let stream: EventSource | null = null
let streamRunId: string | null = null

export const useChatStore = defineStore('chat-workspace', () => {
  // ---- 工作区结构 ------------------------------------------------------
  const nav = ref<NavEntry>('chat')
  const categoryCollapsed = ref(false)
  const workspaceOpen = ref(false)
  const workspaceWidth = ref(400)

  // ---- 会话列表 --------------------------------------------------------
  const conversations = ref<ConversationListItem[]>([])
  const conversationsError = ref<string | null>(null)
  const conversationsLoaded = ref(false)

  // ---- 当前会话 --------------------------------------------------------
  const activeId = ref<string | null>(null)
  const snapshot = ref<ConversationSnapshot | null>(null)
  const snapshotLoading = ref(false)
  const snapshotError = ref<string | null>(null)

  /** 当前会话内已见的运行事件（按 run 分组）；用于过程行与完成摘要。 */
  const eventsByRun = reactive<Record<string, EventEnvelope[]>>({})
  /** 事件流给出的运行收敛状态（终态/waiting_user），快照之外的前端记忆。 */
  const outcomeByRun = reactive<Record<string, RunOutcome>>({})

  const sending = ref(false)
  const sendError = ref<string | null>(null)

  const activeRun = computed(() => snapshot.value?.active_run ?? null)
  /** 输入区状态：空闲 / 执行中 / 等待回答（对齐 ui-design 输入区行为表）。 */
  const composerState = computed<'idle' | 'busy' | 'waiting'>(() => {
    const run = activeRun.value
    if (run && run.status === 'waiting_user') return 'waiting'
    if (run && (run.status === 'queued' || run.status === 'running')) return 'busy'
    return 'idle'
  })

  // ---- 事件流 ----------------------------------------------------------
  function closeStream(): void {
    if (stream) stream.close()
    stream = null
    streamRunId = null
  }

  function openStream(runId: string, after: number): void {
    if (streamRunId === runId) return
    closeStream()
    streamRunId = runId
    stream = userApi.streamRunEvents(runId, onEvent, { after })
  }

  function onEvent(envelope: EventEnvelope): void {
    const runId = envelope.run_id
    if (!runId) return
    if (!eventsByRun[runId]) eventsByRun[runId] = []
    const list = eventsByRun[runId]
    if (list.length === 0 || list[list.length - 1].sequence < envelope.sequence) {
      list.push(envelope)
    }
    if (envelope.type === 'run_finished') {
      const status = (envelope.payload as { status?: RunStatus }).status ?? 'succeeded'
      outcomeByRun[runId] = { status }
    } else if (envelope.type === 'error') {
      const payload = envelope.payload as { code?: string; message?: string }
      outcomeByRun[runId] = {
        status: 'failed',
        error: { code: payload.code ?? 'error', message: payload.message },
      }
    } else if (envelope.type === 'user_question') {
      outcomeByRun[runId] = { status: 'waiting_user' }
    }
    // 状态以服务端落库为准：开始/问题/终态都重取快照（运行状态、assistant 消息、问题行）
    if (
      envelope.type === 'run_started'
      || envelope.type === 'user_question'
      || envelope.type === 'run_finished'
      || envelope.type === 'error'
      || envelope.type === 'task_finished'
    ) {
      void refreshAfterEvent()
    }
  }

  async function refreshAfterEvent(): Promise<void> {
    if (activeId.value === null) return
    await loadSnapshot({ quiet: true })
    await loadConversations()
  }

  // ---- 读取 ------------------------------------------------------------
  async function loadConversations(): Promise<void> {
    try {
      conversations.value = await userApi.listConversations()
      conversationsError.value = null
    } catch (err) {
      conversationsError.value = err instanceof Error ? err.message : '会话列表加载失败'
    } finally {
      conversationsLoaded.value = true
    }
  }

  async function loadSnapshot(options: { quiet?: boolean } = {}): Promise<void> {
    if (activeId.value === null) return
    if (!options.quiet) snapshotLoading.value = true
    try {
      const snap = await userApi.conversationSnapshot(activeId.value)
      // 会话可能已被切换：仅当仍是当前会话时应用
      if (snap.conversation_id === activeId.value) {
        snapshot.value = snap
        snapshotError.value = null
        void hydrateRunEvents(snap)
        const run = snap.active_run
        if (run) openStream(run.run_id, run.last_sequence)
      }
    } catch (err) {
      if (!options.quiet) snapshotError.value = err instanceof Error ? err.message : '会话加载失败'
    } finally {
      snapshotLoading.value = false
    }
  }

  /**
   * 补拉历史运行的事件（刷新恢复）：快照只带 active_run 游标，终态后
   * active_run 为 null——过程组没有事件行就会消失。按消息里的 run_id
   * 逐个拉全量事件（服务端分页，终态后事件不再增长）；已在流的运行
   * （active_run）跳过。重复事件按 sequence 去重，刷新不产生重复过程行。
   */
  async function hydrateRunEvents(snap: ConversationSnapshot): Promise<void> {
    const activeRunId = snap.active_run?.run_id ?? null
    const runIds = new Set<string>()
    for (const message of snap.messages) {
      if (message.run_id && message.run_id !== activeRunId) runIds.add(message.run_id)
    }
    for (const runId of runIds) {
      try {
        let after = 0
        const known = eventsByRun[runId]
        if (known && known.length > 0) after = known[known.length - 1].sequence
        for (;;) {
          const page = await userApi.runEvents(runId, after)
          for (const envelope of page.events) {
            onEvent(envelope)
          }
          if (!page.has_more || page.events.length === 0) break
          after = page.last_sequence
        }
      } catch {
        // 单个历史运行补拉失败不阻塞会话展示
      }
    }
  }

  function resetRunMemory(): void {
    for (const key of Object.keys(eventsByRun)) delete eventsByRun[key]
    for (const key of Object.keys(outcomeByRun)) delete outcomeByRun[key]
  }

  async function selectConversation(conversationId: string): Promise<void> {
    if (activeId.value === conversationId) return
    closeStream()
    resetRunMemory()
    activeId.value = conversationId
    snapshot.value = null
    snapshotError.value = null
    await loadSnapshot()
  }

  async function newConversation(): Promise<string | null> {
    const created = await userApi.createConversation()
    await loadConversations()
    await selectConversation(created.conversation_id)
    return created.conversation_id
  }

  // ---- 写入 ------------------------------------------------------------
  async function sendMessage(content: string): Promise<boolean> {
    const conversationId = activeId.value
    if (conversationId === null || composerState.value !== 'idle' || sending.value) return false
    sending.value = true
    sendError.value = null
    try {
      const submitted = await userApi.submitMessage(conversationId, content)
      // 用户消息与 active_run 已同事务落库：重取快照回显（不留本地乐观副本）
      await loadSnapshot({ quiet: true })
      const run = snapshot.value?.active_run
      openStream(run?.run_id ?? submitted.run_id, run?.last_sequence ?? 0)
      void loadConversations()
      return true
    } catch (err) {
      sendError.value = err instanceof Error ? err.message : '发送失败'
      return false
    } finally {
      sending.value = false
    }
  }

  /** 当前会话某运行的已知状态（事件流优先，其次快照）。 */
  function runState(runId: string): RunOutcome | null {
    return outcomeByRun[runId] ?? null
  }

  return {
    nav,
    categoryCollapsed,
    workspaceOpen,
    workspaceWidth,
    conversations,
    conversationsError,
    conversationsLoaded,
    activeId,
    snapshot,
    snapshotLoading,
    snapshotError,
    eventsByRun,
    sending,
    sendError,
    activeRun,
    composerState,
    loadConversations,
    loadSnapshot,
    selectConversation,
    newConversation,
    sendMessage,
    runState,
    closeStream,
  }
})
