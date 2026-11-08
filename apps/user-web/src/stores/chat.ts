/**
 * 对话工作区状态：会话列表 + 当前会话快照 + 运行事件流（P05-05）。
 *
 * 恢复模型（与后端 P05-04 对齐）：快照是基线，事件流只消费快照之后的部分
 * （active_run.last_sequence 为游标）；本地不推进流程，终态/问题都以
 * 服务端落库结果为准——run_finished/error 后重取快照拿 assistant 消息，
 * user_question 后重取快照拿 open_questions。
 *
 * R2.3 竞态约束：快照响应按请求代数取最新（旧响应连同其补水/开流整体
 * 丢弃）；事件补水覆盖活动运行与会话切换守卫；事件按 sequence 升序落位，
 * 收敛状态不回退。
 */
import { defineStore } from 'pinia'
import { computed, reactive, ref, watch } from 'vue'
import type {
  ConversationListItem,
  ConversationSnapshot,
  EventEnvelope,
  EventStreamHandle,
  JsonAnswerValue,
  QuestionAction,
  QuestionOptionItem,
  RunStatus,
  SkillUpdatedEventPayload,
  SkillValidatedEventPayload,
} from '@agent-platform/api-client'
import { userApi } from '../lib/api'

export type NavEntry = 'chat' | 'skills' | 'repository' | 'runs'

/** 正文问题历史条目（questionHistoryOf）：答案保留原始类型。 */
export interface QuestionHistoryItem {
  question_id: string
  kind: string
  question: string
  /** 旧数据回退：纯字符串选项。 */
  choices: string[]
  /** F4：值/文案对（items 优先于 choices）。 */
  items: QuestionOptionItem[]
  /** confirmation 的动作摘要（历史问题为 null）。 */
  action: QuestionAction | null
  /** 原始类型答案；未回答为 null。 */
  answer: JsonAnswerValue | null
}

/**
 * 输入区预选的技能引用（P07-09）：显式选择技能与版本后，随下一条消息
 * 以文本引用携带（发送成功即消耗），不自动运行、不切换会话。
 */
export interface PendingSkillRef {
  skill_id: string
  name: string
  /** formal = 已保存修订；draft = 草稿（试运行）。 */
  mode: 'formal' | 'draft'
  /** 修订号（mode === 'formal' 时有值）。 */
  revision_no: number | null
  /** 展示标签（“修订 N” / “草稿（试运行）”）。 */
  version_label: string
}

/** 版本标签（选择器与技能页入口共用同一口径）。 */
export function skillVersionLabel(mode: 'formal' | 'draft', revisionNo: number | null): string {
  if (mode === 'draft') return '草稿（试运行）'
  return revisionNo !== null ? `修订 ${revisionNo}` : '修订'
}

/** 运行的收敛结果（终态或等待回答），从事件流累积；离开页面即丢弃。 */
interface RunOutcome {
  status: RunStatus
  error?: { code: string; message?: string }
}

/** 技能成果（P07-03）：skill_updated 事件的最新视图（每技能一条）。 */
export interface SkillArtifact {
  skill_id: string
  name: string
  action: SkillUpdatedEventPayload['action']
  revision_no?: number
  run_id: string
  /** 事件序（跨运行按时间轴排卡片位置）。 */
  sequence: number
}

/** 校验结果（P07-03 校验标签）：skill_validated 事件视图（时间正序）。 */
export interface SkillCheckResult {
  run_id: string
  sequence: number
  valid: boolean
  issues: SkillValidatedEventPayload['issues']
  truncated: boolean
}

/** 模块级：事件流不需要响应式（句柄含自建重连，close 一并释放）。 */
let stream: EventStreamHandle | null = null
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
  /** 各运行已记录收敛状态的最大事件序：补水与实时流并发乱序到达时，
   * 晚到的旧事件不得回退已记录的新终态（R2.3）。 */
  const outcomeSequenceByRun = reactive<Record<string, number>>({})

  // ---- 技能成果（P07-03）-------------------------------------------------
  /** 工作区当前展示的技能（成果卡片/自动展开写入；null = 无选中）。 */
  const activeSkillId = ref<string | null>(null)
  /** 本会话是否已因首次生成自动展开过工作区（每会话一次，刷新不强制）。 */
  let artifactAutoOpened = false
  /** 已做过「刷新恢复工作区目标」的会话：每会话首次恢复快照时从补水事件
   * 恢复成果目标（不展开面板）；再次进入会话不重复恢复，导航不夺回用户
   * 在会话间的选择（R2.3）。跨会话切换保留，不随 resetRunMemory 清空。 */
  const targetRestoredConversations = new Set<string>()

  // ---- 输入区技能引用（P07-09）--------------------------------------------
  /** 预选技能引用：跨页保存（技能页“使用/对话修改”预选后回对话）。 */
  const pendingSkillRef = ref<PendingSkillRef | null>(null)

  const sending = ref(false)
  const sendError = ref<string | null>(null)
  /** 停止请求已受理（running → stopping，等节点边界收敛）；取消失败自动复位。 */
  const stopping = ref(false)
  /** 被请求停止的运行：闩锁只作用于该运行，新运行/终态后自动解除。 */
  const stoppingRunId = ref<string | null>(null)
  const stopError = ref<string | null>(null)
  /** 运行事件流连接中断（等待服务端恢复）；恢复后自动清除。 */
  const streamDisconnected = ref(false)

  /** 已提交答案的问题（前端记忆“答案已提交，正在继续”窗口，终态后由事件/快照接管）。 */
  const submittedQuestions = reactive<Record<string, { answer: JsonAnswerValue; at: number }>>({})

  const activeRun = computed(() => snapshot.value?.active_run ?? null)

  /** 每个运行产出的技能成果（P07-03）：每技能取最新事件，按事件序排列。 */
  const artifactsByRun = computed<Record<string, SkillArtifact[]>>(() => {
    const byRun: Record<string, SkillArtifact[]> = {}
    for (const [runId, envelopes] of Object.entries(eventsByRun)) {
      const latest = new Map<string, SkillArtifact>()
      for (const envelope of envelopes) {
        if (envelope.type !== 'skill_updated') continue
        const payload = envelope.payload as unknown as SkillUpdatedEventPayload
        if (!payload.skill_id) continue
        latest.set(payload.skill_id, {
          skill_id: payload.skill_id,
          name: payload.name || payload.skill_id,
          action: payload.action,
          revision_no: payload.revision_no,
          run_id: runId,
          sequence: envelope.sequence,
        })
      }
      if (latest.size > 0) {
        byRun[runId] = [...latest.values()].sort((a, b) => a.sequence - b.sequence)
      }
    }
    return byRun
  })

  /**
   * 会话内出现过的技能名（技能 ID → 名称）。
   *
   * 工作区标题原来只认「技能成果事件」与技能摘要，而用「使用」引用一个已有技能
   * 时既不产生 skill_updated，也没有摘要可读，标题就退化成一个「技能」占位。
   * 这里记下引用与工具调用里出现过的名称，作为标题的最后兜底。
   */
  const skillNames = reactive<Record<string, string>>({})

  /** 会话内校验结果（P07-03 校验标签）：按发生时间正序，最新在末尾。 */
  const checkResults = computed<SkillCheckResult[]>(() => {
    const rows: Array<SkillCheckResult & { at: string }> = []
    for (const [runId, envelopes] of Object.entries(eventsByRun)) {
      for (const envelope of envelopes) {
        if (envelope.type !== 'skill_validated') continue
        const payload = envelope.payload as unknown as SkillValidatedEventPayload
        rows.push({
          run_id: runId,
          sequence: envelope.sequence,
          valid: payload.valid === true,
          issues: Array.isArray(payload.issues) ? payload.issues : [],
          truncated: payload.truncated === true,
          at: envelope.occurred_at,
        })
      }
    }
    rows.sort((a, b) => a.at.localeCompare(b.at) || a.sequence - b.sequence)
    return rows
  })

  /** 成果卡片/工作区入口：选中技能并展开右侧（用户主动动作）。 */
  function openSkillWorkspace(skillId: string): void {
    activeSkillId.value = skillId
    workspaceOpen.value = true
  }

  /**
   * 预选引用即选中（技能页「使用/对话修改」）：记下名称并设为当前技能。
   *
   * 不展开工作区——用户此行的目的是在输入区补充诉求，不是审阅技能。但标题与
   * 内容要能立刻对上他刚点的那个技能，避免发送前显示「技能」占位。
   */
  function preselectSkill(skillId: string, name: string): void {
    if (name) skillNames[skillId] = name
    activeSkillId.value = skillId
  }

  /**
   * 展开工作区时若还没选中技能，跟随本会话最新的成果（P10-05）。
   *
   * 刷新恢复路径只在「面板此前是打开的」时才自动选成果；用户刷新后手动点
   * 工作区按钮会得到空白面板，尽管本会话明明产出过技能——这里补上同一
   * 语义：没有选中就选最新的，已有选中则不改（不夺走用户的选择）。
   */
  function pickLatestArtifact(): void {
    if (activeSkillId.value !== null) return
    const all = Object.values(artifactsByRun.value).flat()
    if (all.length === 0) return
    const latest = [...all].sort((a, b) => a.sequence - b.sequence)
    activeSkillId.value = latest[latest.length - 1].skill_id
  }
  /**
   * 输入区状态：空闲 / 执行中 / 等待回答 / 正在停止（对齐 ui-design 输入区行为表）。
   * 正在停止不新增对外运行状态——是停止请求已落库、节点边界收敛前的窗口。
   */
  const composerState = computed<'idle' | 'busy' | 'waiting' | 'stopping'>(() => {
    const run = activeRun.value
    if (!run) return 'idle'
    if (run.status === 'waiting_user') return 'waiting'
    if (run.status === 'queued' || run.status === 'running') {
      return stopping.value ? 'stopping' : 'busy'
    }
    return 'idle'
  })

  // 停止闩锁的生命周期跟随目标运行：该运行已取消落库（active_run 清空）或
  // 已被新运行替换时自动解除——否则上一轮的停止会让下一轮运行误显示“停止中”。
  watch(() => {
    if (!stopping.value) return false
    const run = activeRun.value
    return run === null || run.run_id !== stoppingRunId.value
  }, (gone) => {
    if (gone) {
      stopping.value = false
      stoppingRunId.value = null
    }
  })

  // ---- 事件流 ----------------------------------------------------------
  function closeStream(): void {
    stopWaitingPoll()
    if (stream) stream.close()
    stream = null
    streamRunId = null
  }

  function openStream(runId: string, after: number): void {
    if (streamRunId === runId) return
    closeStream()
    streamRunId = runId
    stream = userApi.streamRunEvents(runId, onEvent, {
      after,
      onOpen: onStreamOpen,
      onDisconnect: onStreamDrop,
      onServerClose,
    })
  }

  /**
   * 答案提交后强制重开运行的事件流（P05-06）。
   *
   * 提问时服务端在 waiting_user 且排空后收线（浏览器侧 settled 后
   * close）；接受答案后运行仍处 waiting_user（执行器稍后置 running），
   * openStream 按 runId 去重会跳过——不强制重开就收不到 resolved/
   * run_finished，界面停在等待态。重开以快照 last_sequence 为游标，
   * 旧事件按 sequence 去重不重复入列。
   */
  function reopenStream(runId: string, after: number): void {
    closeStream()
    streamRunId = runId
    stream = userApi.streamRunEvents(runId, onEvent, {
      after,
      onOpen: onStreamOpen,
      onDisconnect: onStreamDrop,
      onServerClose,
    })
  }

  /** 流（重）连成功：连接中断提示解除。 */
  function onStreamOpen(): void {
    streamDisconnected.value = false
  }

  /**
   * 事件流断开分流：等待用户期间服务端收线是设计行为（问题事件排空
   * 即断）。问题挂子运行时父运行流里没有 user_question 收线标记（api-client
   * 的 settled 判定失效），收线会被当成网络断线——按快照状态识别该场景：
   * 关闭循环重连、转等待轮询跟随，不误报"连接中断"（R4.5 应用栈走查实测）。
   */
  function onStreamDrop(): void {
    const run = snapshot.value?.active_run
    if (run && run.status === 'waiting_user') {
      closeStream()
      onServerClose()
      return
    }
    streamDisconnected.value = true
  }

  /**
   * 等待用户期间服务端会收线（问题事件已排空即断）；答案可能随时提交、
   * 恢复随即开始。此时以短轮询跟随（每秒取快照，直到运行离开 waiting_user
   * ——状态翻转后 openStream 去重解除不了旧 id，故用 reopenStream）。
   * 离开等待态后事件流接管实时推进。
   *
   * 轮询在运行仍处 waiting_user 期间持续（1s×10 后退避到 5s）：停泊可能
   * 跨越子运行执行（首问作答→子试运行→唤醒后浮出第二问，全程远超 20s），
   * 固定上限会让第二问浮出时既无事件流也无轮询，表单不实时呈现
   * （P10-01 实测、P10-02 修复）。会话切换/运行离开等待态即停表。
   */
  let waitingPollTimer: ReturnType<typeof setTimeout> | null = null

  function stopWaitingPoll(): void {
    if (waitingPollTimer !== null) {
      clearTimeout(waitingPollTimer)
      waitingPollTimer = null
    }
  }

  function startWaitingPoll(runId: string): void {
    stopWaitingPoll()
    let ticks = 0
    const tick = async (): Promise<void> => {
      if (activeId.value === null) return  // 停表：会话已切换
      await loadSnapshot({ quiet: true })
      const run = snapshot.value?.active_run
      if (!run || run.status !== 'waiting_user') {
        if (run) reopenStream(run.run_id, run.last_sequence)
        return  // 停表：离开等待态，事件流接管
      }
      if (run.run_id !== runId) return  // 停表：活动运行已切换
      ticks += 1
      waitingPollTimer = setTimeout(tick, ticks <= 10 ? 1000 : 5000)
    }
    waitingPollTimer = setTimeout(tick, 1000)
  }

  function onServerClose(): void {
    const run = snapshot.value?.active_run
    if (run && run.status === 'waiting_user') startWaitingPoll(run.run_id)
  }

  /** 收敛状态按事件序防回退：晚到的旧补水事件不覆盖已记录的新终态（R2.3）。 */
  function recordOutcome(runId: string, sequence: number, outcome: RunOutcome): void {
    const knownSeq = outcomeSequenceByRun[runId]
    if (knownSeq !== undefined && sequence < knownSeq) return
    outcomeSequenceByRun[runId] = sequence
    outcomeByRun[runId] = outcome
  }

  function onEvent(envelope: EventEnvelope, opts: { fromHydration?: boolean } = {}): void {
    const runId = envelope.run_id
    if (!runId) return
    if (!eventsByRun[runId]) eventsByRun[runId] = []
    const list = eventsByRun[runId]
    // 按 sequence 升序落位（R2.3）：补水与实时流可并发乱序到达，旧事件不得
    // 被整段丢弃（刷新恢复依赖完整时间轴）；同序号（服务端每运行内唯一）
    // 去重，重复交付不产生重复过程行、不重复触发副作用。
    let at = list.length
    while (at > 0 && list[at - 1].sequence > envelope.sequence) at -= 1
    if ((at > 0 && list[at - 1].sequence === envelope.sequence)
      || (at < list.length && list[at].sequence === envelope.sequence)) return
    list.splice(at, 0, envelope)
    // 首次生成自动展开右侧（P07-03）：仅实时流触发——补水只恢复工作区目标、
    // 不展开面板（尊重用户关闭状态）；每会话只自动展开一次，后续修改只更新内容。
    if (envelope.type === 'skill_updated') {
      const payload = envelope.payload as unknown as SkillUpdatedEventPayload
      if (payload.skill_id && payload.name) skillNames[payload.skill_id] = payload.name
      if (payload.skill_id && !opts.fromHydration) {
        if (!artifactAutoOpened) {
          artifactAutoOpened = true
          activeSkillId.value = payload.skill_id
          workspaceOpen.value = true
        } else if (activeSkillId.value === null) {
          activeSkillId.value = payload.skill_id // 面板未选中时跟随最新成果
        }
      }
    }
    // 引用已有技能运行时，事件里只有工具调用（没有 skill_updated）：
    // 名称与选中在 sendMessage 里就已写入，这里不再重复处理。
    if (envelope.type === 'run_finished') {
      const status = (envelope.payload as { status?: RunStatus }).status ?? 'succeeded'
      recordOutcome(runId, envelope.sequence, { status })
    } else if (envelope.type === 'error') {
      const payload = envelope.payload as { code?: string; message?: string }
      recordOutcome(runId, envelope.sequence, {
        status: 'failed',
        error: { code: payload.code ?? 'error', message: payload.message },
      })
    } else if (envelope.type === 'user_question') {
      recordOutcome(runId, envelope.sequence, { status: 'waiting_user' })
    }
    // 状态以服务端落库为准：开始/问题/终态都重取快照（运行状态、assistant
    // 消息、问题行）。补水重放的是快照已含的历史，重取只会空转——仅实时
    // 事件触发（R2.3）。
    if (
      !opts.fromHydration
      && (
        envelope.type === 'run_started'
        || envelope.type === 'user_question'
        || envelope.type === 'run_finished'
        || envelope.type === 'error'
        || envelope.type === 'task_finished'
      )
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

  /** 快照请求代数：仅最新一次请求的响应可落状态，旧响应整体丢弃（R2.3）。 */
  let snapshotRequestSeq = 0

  async function loadSnapshot(options: { quiet?: boolean } = {}): Promise<void> {
    if (activeId.value === null) return
    const requestId = ++snapshotRequestSeq
    if (!options.quiet) snapshotLoading.value = true
    try {
      const snap = await userApi.conversationSnapshot(activeId.value)
      // 会话可能已被切换、或已有更新的快照请求在先：旧响应连同其事件补水、
      // 事件流开流整体丢弃——「B 先返回，A 后返回」时 A 不得回退新状态
      // （问题、确认、取消、终态一律以最新请求为准，R2.3）。
      if (requestId !== snapshotRequestSeq || snap.conversation_id !== activeId.value) return
      snapshot.value = snap
      snapshotError.value = null
      void hydrateRunEvents(snap)
      const run = snap.active_run
      if (run) openStream(run.run_id, run.last_sequence)
    } catch (err) {
      if (!options.quiet && requestId === snapshotRequestSeq) {
        snapshotError.value = err instanceof Error ? err.message : '会话加载失败'
      }
    } finally {
      // 旧响应不复位加载态：复位权属于最新请求，避免盖掉在途加载的指示
      if (requestId === snapshotRequestSeq) snapshotLoading.value = false
    }
  }

  /**
   * 补拉运行的事件（刷新恢复）：快照只带 active_run 游标，终态后 active_run
   * 为 null——过程组没有事件行就会消失；活动运行也一样，只靠流游标之后的
   * 事件，问题历史、成果卡与工作区目标会缺前半段（R2.3）。因此按消息里的
   * run_id 逐个拉事件（服务端分页），活动运行从已知游标增量补齐，与事件流
   * 重叠部分按 sequence 去重。会话切换后未落库的补水整体丢弃——旧会话不得
   * 污染新会话的过程行与工作区目标。
   */
  async function hydrateRunEvents(snap: ConversationSnapshot): Promise<void> {
    const conversationId = activeId.value
    if (conversationId !== snap.conversation_id) return
    const restoring = !targetRestoredConversations.has(conversationId)
    targetRestoredConversations.add(conversationId)
    const runIds = new Set<string>()
    for (const message of snap.messages) {
      if (message.run_id) runIds.add(message.run_id)
    }
    for (const runId of runIds) {
      try {
        let after = 0
        const known = eventsByRun[runId]
        if (known && known.length > 0) after = known[known.length - 1].sequence
        for (;;) {
          if (activeId.value !== conversationId) return // 会话已切换：后续补水丢弃
          const page = await userApi.runEvents(runId, after)
          if (activeId.value !== conversationId) return
          for (const envelope of page.events) {
            onEvent(envelope, { fromHydration: true })
          }
          if (!page.has_more || page.events.length === 0) break
          after = page.last_sequence
        }
      } catch {
        // 单个历史运行补拉失败不阻塞会话展示
      }
    }
    if (activeId.value !== conversationId) return
    // 工作区目标恢复（R2.3）：本会话首次恢复快照时跟随最新成果（不展开面板，
    // 尊重用户上次的关闭状态）；面板已打开且无选中时同样跟随（导航语义）。
    if (activeSkillId.value === null && (restoring || workspaceOpen.value)) {
      const all = Object.values(artifactsByRun.value).flat()
      if (all.length > 0) activeSkillId.value = all[all.length - 1].skill_id
    }
  }

  function resetRunMemory(): void {
    for (const key of Object.keys(eventsByRun)) delete eventsByRun[key]
    for (const key of Object.keys(outcomeByRun)) delete outcomeByRun[key]
    for (const key of Object.keys(outcomeSequenceByRun)) delete outcomeSequenceByRun[key]
    for (const key of Object.keys(submittedQuestions)) delete submittedQuestions[key]
    activeSkillId.value = null
    artifactAutoOpened = false
    stopping.value = false
    stoppingRunId.value = null
    stopError.value = null
    streamDisconnected.value = false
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
  /** 首条消息建会话的进行中请求：双击/连按 Enter 时共用同一行，不重复建。 */
  let conversationPending: Promise<string | null> | null = null

  async function sendMessage(content: string): Promise<boolean> {
    if (composerState.value !== 'idle' || sending.value) return false
    // 标记必须在任何 await 之前置位：「新对话」首条消息要先建会话（一次网络
    // 往返），若等 await 之后才置位，连点/连按 Enter 的多次调用都会穿过上面的
    // idle 守卫，后几次被后端 409 驳回并把「任务仍在进行中」显示在已发出消息
    // 的下方（实测踩中）。置位后所有退出路径都必须复位，否则发送按钮永久禁用
    // ——所以整段包在同一个 try/finally 里。
    sending.value = true
    sendError.value = null
    try {
      // 「新对话」默认没有会话行：首条消息就地建会话，而不是静默吞掉
      // （原先 activeId===null 直接 return false，按钮可点却毫无反馈）
      if (activeId.value === null) {
        try {
          conversationPending ??= newConversation()
          await conversationPending
        } catch {
          sendError.value = '新建对话失败，请重试'
          return false
        } finally {
          conversationPending = null
        }
      }
      const conversationId = activeId.value
      if (conversationId === null) {
        sendError.value = '新建对话失败，请重试'
        return false
      }
      // 预选技能引用（P07-09）随消息文本携带：助手看到显式引用，历史自解释
      const reference = pendingSkillRef.value
      if (reference) {
        // 名称先记下：引用运行不产生成果事件，工作区标题全靠这里兜底
        skillNames[reference.skill_id] = reference.name
        if (activeSkillId.value === null) activeSkillId.value = reference.skill_id
      }
      const outgoing = reference
        ? `（引用技能：${reference.name} · ${reference.version_label}）\n${content}`
        : content
      const submitted = await userApi.submitMessage(conversationId, outgoing)
      if (reference) pendingSkillRef.value = null // 发送成功即消耗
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

  /**
   * 正文的问题历史（P05-06）：从运行事件推导 user_question 及其答案，
   * 保留时间轴历史位置。事件补拉（刷新恢复）与 SSE 实时同源，不重复。
   * F4：问题携带 kind/选项 items（值文案对）/确认动作摘要，答案保留
   * 原始类型（布尔≠数字），选项答案以内部值回查显示文案。
   */
  function questionHistoryOf(runId: string): QuestionHistoryItem[] {
    const events = eventsByRun[runId] ?? []
    const questions: QuestionHistoryItem[] = []
    for (const envelope of events) {
      const payload = envelope.payload as Record<string, unknown>
      if (envelope.type === 'user_question') {
        const options = payload.options as { choices?: string[]; items?: QuestionOptionItem[] } | null | undefined
        questions.push({
          question_id: String(payload.question_id ?? ''),
          kind: typeof payload.kind === 'string' ? payload.kind : 'text',
          question: String(payload.question ?? ''),
          choices: Array.isArray(options?.choices) ? options.choices : [],
          items: Array.isArray(options?.items) ? options.items : [],
          action: (payload.action as QuestionAction | null | undefined) ?? null,
          answer: null,
        })
      } else if (envelope.type === 'user_question_resolved') {
        const qid = String(payload.question_id ?? '')
        const value = (payload.answer as { value?: JsonAnswerValue | null } | undefined)?.value
        const row = questions.find((q) => q.question_id === qid)
        if (row) row.answer = value === undefined || value === null ? null : value
      }
    }
    return questions
  }

  /**
   * 经答案端点提交当前问题的回答（P05-06）。
   *
   * 只在 composerState === 'waiting' 时可用；重复同答案幂等（后端 duplicate
   * 也算提交成功）。提交后记录前端记忆并重取快照——运行随即离开 waiting_user
   * （恢复任务入队），操作表单随快照消失；重复响应与取消冲突由后端裁决。
   */
  async function submitAnswer(questionId: string, answer: JsonAnswerValue): Promise<boolean> {
    const conversationId = activeId.value
    if (conversationId === null || composerState.value !== 'waiting') return false
    try {
      await userApi.submitAnswer(conversationId, questionId, answer)
      submittedQuestions[questionId] = { answer, at: Date.now() }
      await loadSnapshot({ quiet: true })
      // 运行恢复的实时跟随：强制重开该运行的事件流（见 reopenStream 注释）
      const run = snapshot.value?.active_run
      if (run) reopenStream(run.run_id, run.last_sequence)
      void loadConversations()
      return true
    } catch {
      // 后端裁决（冲突/失效）：重取快照如实呈现，本地不推进
      await loadSnapshot({ quiet: true })
      return false
    }
  }

  /**
   * 停止当前任务（P05-07）。
   *
   * 后端裁决一切：queued/waiting_user → 即时终态取消；running → 受理为
   * stopping（节点边界收敛，事件流带来 run_finished(cancelled) 后解除）；
   * 答案已提交/无进行中任务 → 400，如实提示不重试。
   */
  async function stopConversation(): Promise<void> {
    const conversationId = activeId.value
    if (conversationId === null || stopping.value) return
    if (composerState.value !== 'busy' && composerState.value !== 'waiting') return
    stopping.value = true
    stoppingRunId.value = activeRun.value?.run_id ?? null
    stopError.value = null
    try {
      await userApi.stopConversation(conversationId)
      await loadSnapshot({ quiet: true })
      // running → stopping：事件流继续跟随收敛；queued/waiting_user 已终态，
      // 快照 active_run 为空，composerState 自然回 idle。
      const run = snapshot.value?.active_run
      if (run) reopenStream(run.run_id, run.last_sequence)
      void loadConversations()
    } catch (err) {
      stopping.value = false
      stopError.value = err instanceof Error ? err.message : '停止失败'
      await loadSnapshot({ quiet: true })
    }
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
    stopping,
    stopError,
    streamDisconnected,
    activeRun,
    composerState,
    pendingSkillRef,
    loadConversations,
    loadSnapshot,
    selectConversation,
    newConversation,
    sendMessage,
    submitAnswer,
    stopConversation,
    submittedQuestions,
    runState,
    questionHistoryOf,
    activeSkillId,
    artifactsByRun,
    skillNames,
    checkResults,
    openSkillWorkspace,
    preselectSkill,
    pickLatestArtifact,
    closeStream,
  }
})
