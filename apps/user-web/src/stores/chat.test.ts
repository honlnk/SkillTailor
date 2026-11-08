import { createPinia, setActivePinia } from 'pinia'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import type {
  ConversationSnapshot,
  EventEnvelope,
  EventType,
  RunEventsPage,
  RunStatus,
} from '@agent-platform/api-client'
import { userApi } from '../lib/api'
import { useChatStore } from './chat'

vi.mock('../lib/api', () => ({
  userApi: {
    conversationSnapshot: vi.fn(),
    runEvents: vi.fn(),
    streamRunEvents: vi.fn(),
    listConversations: vi.fn(),
  },
}))

const api = vi.mocked(userApi)
const streamListeners = new Map<string, (event: EventEnvelope) => void>()
let streamRequests: Array<{ runId: string; after: number }> = []

function deferred<T>(): { promise: Promise<T>; resolve: (value: T) => void } {
  let resolve!: (value: T) => void
  const promise = new Promise<T>((done) => { resolve = done })
  return { promise, resolve }
}

interface SnapshotOptions {
  marker?: string
  runId?: string | null
  status?: RunStatus
  lastSequence?: number
  question?: string
}

function snapshot(conversationId: string, options: SnapshotOptions = {}): ConversationSnapshot {
  const runId = options.runId === undefined ? 'run-active' : options.runId
  const status = options.status ?? 'waiting_user'
  return {
    conversation_id: conversationId,
    title: options.marker ?? conversationId,
    updated_at: options.marker ?? null,
    messages: [{
      id: `message-${options.marker ?? conversationId}`,
      role: 'user',
      content: options.marker ?? conversationId,
      run_id: runId,
      created_at: null,
    }],
    active_run: runId === null ? null : {
      run_id: runId,
      conversation_id: conversationId,
      kind: 'conversation',
      status,
      error: status === 'cancelled' ? { code: 'cancelled' } : null,
      output: null,
      created_at: null,
      finished_at: status === 'cancelled' ? '2026-01-01T00:00:00Z' : null,
      last_sequence: options.lastSequence ?? 0,
    },
    open_questions: options.question && runId !== null ? [{
      question_id: `question-${options.marker ?? conversationId}`,
      run_id: runId,
      kind: 'confirmation',
      question: options.question,
      action: { name: 'save_revision', params: {}, content_hash: 'a'.repeat(64) },
      status: 'open',
    }] : [],
  }
}

function event(
  runId: string,
  sequence: number,
  type: EventType = 'skill_updated',
  payload: Record<string, unknown> = {
    skill_id: 'skill-saved',
    name: `Saved skill ${sequence}`,
    action: 'save_revision',
    revision_no: sequence,
  },
): EventEnvelope {
  return {
    event_id: `${runId}-${sequence}`,
    run_id: runId,
    task_id: runId,
    sequence,
    type,
    occurred_at: `2026-01-01T00:00:${String(sequence).padStart(2, '0')}Z`,
    payload,
  }
}

function questionEvent(runId: string, sequence: number): EventEnvelope {
  return event(runId, sequence, 'user_question', {
    question_id: 'question-history',
    kind: 'confirmation',
    question: 'Save this revision?',
    action: { name: 'save_revision', params: {}, content_hash: 'b'.repeat(64) },
  })
}

function page(runId: string, events: EventEnvelope[], hasMore = false): RunEventsPage {
  return {
    run: {
      run_id: runId,
      conversation_id: 'conversation',
      kind: 'conversation',
      status: 'waiting_user',
      error: null,
      output: null,
      created_at: null,
      finished_at: null,
    },
    events,
    last_sequence: events.at(-1)?.sequence ?? 0,
    has_more: hasMore,
  }
}

async function waitForHydration(): Promise<void> {
  await vi.waitFor(() => expect(api.runEvents.mock.results.every((result) => result.type === 'return')).toBe(true))
  await new Promise<void>((resolve) => { setTimeout(resolve, 0) })
}

describe('chat store snapshot and event recovery', () => {
  beforeEach(() => {
    vi.clearAllMocks()
    setActivePinia(createPinia())
    streamListeners.clear()
    streamRequests = []
    api.listConversations.mockResolvedValue([])
    api.streamRunEvents.mockImplementation((runId, onEvent, options) => {
      streamListeners.set(runId, onEvent)
      streamRequests.push({ runId, after: options?.after ?? 0 })
      return { close: vi.fn() }
    })
  })

  afterEach(() => {
    useChatStore().closeStream()
    vi.useRealTimers()
  })

  it('keeps the newer same-conversation snapshot when request A returns after request B', async () => {
    const store = useChatStore()
    api.conversationSnapshot.mockResolvedValue(snapshot('conversation', { runId: null }))
    api.runEvents.mockResolvedValue(page('run-old', []))
    await store.selectConversation('conversation')

    const requestA = deferred<ConversationSnapshot>()
    const requestB = deferred<ConversationSnapshot>()
    const requestOrder: string[] = []
    api.conversationSnapshot.mockImplementation(() => {
      requestOrder.push(requestOrder.length === 0 ? 'A' : 'B')
      return requestOrder.length === 1 ? requestA.promise : requestB.promise
    })

    const loadingA = store.loadSnapshot()
    const loadingB = store.loadSnapshot()
    expect(requestOrder).toEqual(['A', 'B'])

    // B 是较新的取消终态；A 是旧的待确认快照，最后才返回。
    requestB.resolve(snapshot('conversation', {
      marker: 'B-cancelled',
      runId: null,
      question: undefined,
    }))
    await loadingB
    expect(store.snapshot).toMatchObject({ title: 'B-cancelled', active_run: null, open_questions: [] })
    expect(store.composerState).toBe('idle')
    expect(store.snapshotLoading).toBe(false)

    requestA.resolve(snapshot('conversation', {
      marker: 'A-stale-confirmation',
      runId: 'run-stale',
      status: 'waiting_user',
      lastSequence: 8,
      question: 'Stale confirmation',
    }))
    await loadingA

    expect(requestOrder).toEqual(['A', 'B'])
    expect(store.snapshot).toMatchObject({ title: 'B-cancelled', active_run: null, open_questions: [] })
    expect(store.composerState).toBe('idle')
    expect(store.questionHistoryOf('run-stale')).toEqual([])
    expect(streamRequests.map((request) => request.runId)).not.toContain('run-stale')
    expect(api.runEvents).not.toHaveBeenCalledWith('run-stale', expect.anything())
  })

  it('restores an active waiting run, its saved-skill target and question history without reopening the panel', async () => {
    const store = useChatStore()
    const waiting = snapshot('conversation', {
      marker: 'waiting-after-save',
      runId: 'run-waiting',
      status: 'waiting_user',
      lastSequence: 3,
      question: 'Continue after saving?',
    })
    api.conversationSnapshot.mockResolvedValue(waiting)
    api.runEvents.mockResolvedValue(page('run-waiting', [
      event('run-waiting', 1),
      questionEvent('run-waiting', 2),
      event('run-waiting', 3, 'user_question_resolved', {
        question_id: 'question-history',
        answer: { value: true },
      }),
    ]))

    await store.selectConversation('conversation')
    await vi.waitFor(() => expect(store.eventsByRun['run-waiting']).toHaveLength(3))

    expect(api.conversationSnapshot).toHaveBeenCalledTimes(1) // 补水不递归重取快照
    expect(api.runEvents).toHaveBeenCalledWith('run-waiting', 0)
    expect(store.eventsByRun['run-waiting'].map((item) => item.sequence)).toEqual([1, 2, 3])
    expect(store.artifactsByRun['run-waiting']).toMatchObject([{ skill_id: 'skill-saved', revision_no: 1 }])
    expect(store.questionHistoryOf('run-waiting')).toMatchObject([{ question_id: 'question-history', answer: true }])
    expect(store.activeSkillId).toBe('skill-saved')
    expect(store.workspaceOpen).toBe(false)
    expect(streamRequests).toEqual([{ runId: 'run-waiting', after: 3 }])

    const refreshed = snapshot('conversation', {
      marker: 'waiting-refreshed',
      runId: 'run-waiting',
      status: 'waiting_user',
      lastSequence: 4,
      question: 'Continue after saving?',
    })
    api.conversationSnapshot.mockResolvedValue(refreshed)
    api.runEvents.mockImplementation(async (runId) => page(runId, [
      event(runId, 3, 'user_question_resolved', {
        question_id: 'question-history', answer: { value: true },
      }),
      event(runId, 4, 'skill_updated', {
        skill_id: 'skill-saved', name: 'Saved skill 4', action: 'save_revision', revision_no: 4,
      }),
    ]))
    await store.loadSnapshot()
    await vi.waitFor(() => expect(store.eventsByRun['run-waiting']).toHaveLength(4))

    expect(api.runEvents).toHaveBeenLastCalledWith('run-waiting', 3)
    expect(store.eventsByRun['run-waiting'].map((item) => item.sequence)).toEqual([1, 2, 3, 4])
    expect(store.artifactsByRun['run-waiting']).toHaveLength(1)
    expect(store.activeSkillId).toBe('skill-saved')
    expect(store.workspaceOpen).toBe(false)
    expect(api.conversationSnapshot).toHaveBeenCalledTimes(2)
  })

  it('treats live events as live during overlapping hydrations and merges by sequence', async () => {
    const store = useChatStore()
    const firstPage = deferred<RunEventsPage>()
    const secondPage = deferred<RunEventsPage>()
    api.conversationSnapshot.mockResolvedValue(snapshot('conversation', {
      runId: 'run-active', status: 'running', lastSequence: 1,
    }))
    api.runEvents.mockImplementation(() => firstPage.promise)

    await store.selectConversation('conversation')
    const live2 = event('run-active', 2, 'skill_updated', {
      skill_id: 'skill-live', name: 'Live skill', action: 'create', revision_no: 1,
    })
    streamListeners.get('run-active')?.(live2)

    expect(store.workspaceOpen).toBe(true)
    expect(store.activeSkillId).toBe('skill-live')

    api.conversationSnapshot.mockResolvedValue(snapshot('conversation', {
      marker: 'newer', runId: 'run-active', status: 'running', lastSequence: 2,
    }))
    api.runEvents.mockImplementation(() => secondPage.promise)
    await store.loadSnapshot()
    expect(api.runEvents).toHaveBeenLastCalledWith('run-active', 2)

    // 老补水含实时事件之前的历史，也重发 sequence=2；两次补水可任意顺序完成。
    secondPage.resolve(page('run-active', [live2]))
    await secondPage.promise
    firstPage.resolve(page('run-active', [event('run-active', 1, 'run_started'), live2]))
    await vi.waitFor(() => expect(store.eventsByRun['run-active']).toHaveLength(2))

    expect(store.eventsByRun['run-active'].map((item) => item.sequence)).toEqual([1, 2])
    expect(store.artifactsByRun['run-active']).toMatchObject([{ skill_id: 'skill-live' }])
    expect(store.activeSkillId).toBe('skill-live')
    expect(store.workspaceOpen).toBe(true)
  })

  it('drops an old conversation snapshot and its late hydration after switching conversations', async () => {
    const store = useChatStore()
    const oldHydration = deferred<RunEventsPage>()
    api.conversationSnapshot.mockImplementation(async (conversationId) => {
      if (conversationId === 'old') return snapshot('old', { marker: 'old', runId: 'run-old' })
      return snapshot('new', { marker: 'new', runId: 'run-new' })
    })
    api.runEvents.mockImplementation((runId) => {
      if (runId === 'run-old') return oldHydration.promise
      return Promise.resolve(page(runId, [event(runId, 1)]))
    })

    await store.selectConversation('old')
    await store.selectConversation('new')
    await vi.waitFor(() => expect(store.eventsByRun['run-new']).toHaveLength(1))

    const oldSnapshot = deferred<ConversationSnapshot>()
    const newSnapshot = deferred<ConversationSnapshot>()
    api.conversationSnapshot.mockImplementation((conversationId) => {
      return conversationId === 'old' ? oldSnapshot.promise : newSnapshot.promise
    })
    const selectingOld = store.selectConversation('old')
    const selectingNew = store.selectConversation('new')
    newSnapshot.resolve(snapshot('new', { marker: 'newest', runId: 'run-new' }))
    await selectingNew
    oldSnapshot.resolve(snapshot('old', { marker: 'stale', runId: 'run-old', lastSequence: 9 }))
    await selectingOld

    oldHydration.resolve(page('run-old', [
      event('run-old', 1),
      event('run-old', 2, 'run_finished', { status: 'cancelled' }),
    ]))
    await waitForHydration()

    expect(store.activeId).toBe('new')
    expect(store.snapshot).toMatchObject({ conversation_id: 'new', title: 'newest' })
    expect(store.eventsByRun['run-old']).toBeUndefined()
    expect(store.runState('run-old')).toBeNull()
    expect(store.activeSkillId).not.toBe('skill-saved')
    expect(Object.keys(store.eventsByRun)).toEqual(['run-new'])
  })

  it('does not start a stream for a stale active run after a newer terminal snapshot', async () => {
    const store = useChatStore()
    const stale = deferred<ConversationSnapshot>()
    const terminal = deferred<ConversationSnapshot>()
    api.conversationSnapshot.mockResolvedValueOnce(snapshot('conversation', { runId: null }))
    await store.selectConversation('conversation')
    api.conversationSnapshot.mockImplementationOnce(() => stale.promise)
      .mockImplementationOnce(() => terminal.promise)

    const first = store.loadSnapshot()
    const second = store.loadSnapshot()
    terminal.resolve(snapshot('conversation', {
      marker: 'terminal', runId: null, status: 'succeeded',
    }))
    await second
    stale.resolve(snapshot('conversation', {
      marker: 'still-waiting', runId: 'run-cancelled', status: 'waiting_user', question: 'Cancelled question',
    }))
    await first

    expect(store.activeRun).toBeNull()
    expect(store.snapshot?.open_questions).toEqual([])
    expect(store.composerState).toBe('idle')
    expect(streamRequests).toEqual([])
    expect(api.runEvents).not.toHaveBeenCalledWith('run-cancelled', expect.anything())
  })

  it('treats waiting_user stream drop as server close: no false disconnect banner, close loop, switch to polling', async () => {
    vi.useFakeTimers()
    const store = useChatStore()
    api.conversationSnapshot.mockResolvedValue(snapshot('conversation', {
      runId: 'run-waiting', status: 'waiting_user', lastSequence: 3, question: '选择处理方式',
    }))
    api.runEvents.mockResolvedValue(page('run-waiting', []))
    let lastOptions: { onDisconnect?: () => void } | null = null
    const closeSpy = vi.fn()
    api.streamRunEvents.mockImplementation((_runId, _onEvent, options) => {
      lastOptions = options ?? null
      return { close: closeSpy }
    })
    await store.selectConversation('conversation')
    expect(store.streamDisconnected).toBe(false)

    // 父运行流收线：问题挂子运行时流里没有 user_question 收线标记，
    // onDisconnect 是唯一信号——必须按快照状态识别为服务端收线
    const pollsBefore = api.conversationSnapshot.mock.calls.length
    lastOptions!.onDisconnect!()

    expect(store.streamDisconnected).toBe(false)
    expect(closeSpy).toHaveBeenCalled()
    await vi.advanceTimersByTimeAsync(1100)
    expect(api.conversationSnapshot.mock.calls.length).toBeGreaterThan(pollsBefore)
  })

  it('still shows the disconnect banner when a non-waiting run stream drops', async () => {
    const store = useChatStore()
    api.conversationSnapshot.mockResolvedValue(snapshot('conversation', {
      runId: 'run-running', status: 'running', lastSequence: 2,
    }))
    api.runEvents.mockResolvedValue(page('run-running', []))
    let lastOptions: { onDisconnect?: () => void } | null = null
    api.streamRunEvents.mockImplementation((_runId, _onEvent, options) => {
      lastOptions = options ?? null
      return { close: vi.fn() }
    })
    await store.selectConversation('conversation')

    lastOptions!.onDisconnect!()
    expect(store.streamDisconnected).toBe(true)
  })
})
