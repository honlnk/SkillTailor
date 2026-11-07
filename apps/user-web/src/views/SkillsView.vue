<script setup lang="ts">
/**
 * 我的技能页面（P07-07）：搜索、来源筛选、详情、使用、对话修改、复制
 * 修改、启停、删除、历史修订。
 * - 列表 = GET /skills（本人技能，名称/状态/草稿标记/当前修订摘要）；
 *   搜索按名称本地过滤，来源筛选（全部/有草稿/已保存/已停用）；
 * - 详情 = 摘要（文件清单）+ 修订历史 + 文件内容查看（SKILL.md /
 *   workflow.json，当前修订）；
 * - 使用 → 预选技能引用（P07-09：默认当前修订，无修订则草稿）并回到
 *   对话输入区，不自动运行、不切换会话；
 * - 对话修改 → 同上预选（有草稿选草稿，否则当前修订），修改诉求由
 *   用户在输入区补充；
 * - 复制修改 → 当前修订文件集复制为本人新技能（草稿起步）；
 * - 启停/删除 → 与工具同一服务；删除需确认（级联修订/文件/草稿）。
 */
import { computed, onMounted, ref, watch } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { ApiError } from '@agent-platform/api-client'
import type { RepositorySkillView, SkillListItem, SkillRevisionItem, SkillSummary } from '@agent-platform/api-client'
import IconNav from '../components/workspace/IconNav.vue'
import { userApi } from '../lib/api'
import { useListDrawer } from '../lib/listDrawer'
import { useChatStore, skillVersionLabel } from '../stores/chat'

type SourceFilter = 'all' | 'draft' | 'saved' | 'disabled'

const chat = useChatStore()
const route = useRoute()
const router = useRouter()

const skills = ref<SkillListItem[]>([])
const loading = ref(false)
const listError = ref<string | null>(null)
const search = ref('')
const sourceFilter = ref<SourceFilter>('all')
const selectedId = ref<string | null>(null)

const detail = ref<SkillSummary | null>(null)
const revisions = ref<SkillRevisionItem[]>([])
const detailLoading = ref(false)
const detailError = ref<string | null>(null)
const readme = ref('')
const rawConfig = ref('')
const fileView = ref<'readme' | 'raw'>('readme')

const actionError = ref<string | null>(null)
const actionNote = ref<string | null>(null)
const busySkillId = ref<string | null>(null)
const deletingId = ref<string | null>(null)
const renamingId = ref<string | null>(null)
const renameValue = ref('')

// ---- 共享到仓库（F4/问题 19：页面直传与 Agent 工具共用归属/筛查/版本规则）----
const shareOpen = ref(false)
const shareMode = ref<'create' | 'continue'>('create')
const shareRevisionId = ref('')
const shareName = ref('')
const shareSummary = ref('')
const shareTargetId = ref('')
const shareVersion = ref('')
const shareBusy = ref(false)
const mySharedSkills = ref<RepositorySkillView[]>([])
const mySharedLoading = ref(false)

const filtered = computed(() => {
  const keyword = search.value.trim().toLowerCase()
  return skills.value.filter((item) => {
    if (keyword && !item.name.toLowerCase().includes(keyword)) return false
    if (sourceFilter.value === 'draft' && !item.has_draft) return false
    if (sourceFilter.value === 'saved' && (item.current_revision_no === null || item.has_draft)) return false
    if (sourceFilter.value === 'disabled' && item.status !== 'disabled') return false
    return true
  })
})

async function loadList(): Promise<void> {
  loading.value = true
  listError.value = null
  try {
    const result = await userApi.listSkills()
    skills.value = result.skills
  } catch (err) {
    listError.value = err instanceof ApiError ? err.message : '技能清单加载失败'
  } finally {
    loading.value = false
  }
}

async function loadDetail(skillId: string): Promise<void> {
  selectedId.value = skillId
  detail.value = null
  revisions.value = []
  readme.value = ''
  rawConfig.value = ''
  detailError.value = null
  actionError.value = null
  actionNote.value = null
  fileView.value = 'readme'
  detailLoading.value = true
  try {
    const [summary, revs, md, raw] = await Promise.all([
      userApi.skillSummary(skillId),
      userApi.skillRevisions(skillId),
      userApi.skillFile(skillId, 'SKILL.md').catch(() => ({ path: 'SKILL.md', content: '' })),
      userApi.skillFile(skillId, 'workflow.json').catch(() => ({ path: 'workflow.json', content: '' })),
    ])
    detail.value = summary
    revisions.value = revs.revisions
    readme.value = md.content
    rawConfig.value = raw.content
  } catch (err) {
    detailError.value = err instanceof ApiError ? err.message : '技能详情加载失败'
  } finally {
    detailLoading.value = false
  }
}

function select(skillId: string): void {
  if (skillId === selectedId.value) return
  void router.replace({ name: 'skills', params: { skillId } })
  void loadDetail(skillId)
}

function clearAction(): void {
  actionError.value = null
  actionNote.value = null
}

async function withBusy(skillId: string, fn: () => Promise<void>): Promise<void> {
  if (busySkillId.value) return
  busySkillId.value = skillId
  clearAction()
  try {
    await fn()
  } catch (err) {
    actionError.value = err instanceof ApiError ? err.message : '操作失败'
  } finally {
    busySkillId.value = null
  }
}

async function toggleStatus(item: SkillListItem): Promise<void> {
  await withBusy(item.skill_id, async () => {
    const target = item.status === 'enabled' ? 'disabled' : 'enabled'
    await userApi.updateSkill(item.skill_id, { status: target })
    await loadList()
    if (selectedId.value === item.skill_id && detail.value) {
      detail.value = { ...detail.value, status: target }
    }
    actionNote.value = target === 'disabled'
      ? `已停用「${item.name}」：不影响历史运行，新运行不再可用`
      : `已启用「${item.name}」`
  })
}

async function submitRename(): Promise<void> {
  const skillId = renamingId.value
  if (!skillId) return
  const name = renameValue.value.trim()
  if (!name) {
    actionError.value = '技能名称不能为空白'
    return
  }
  renamingId.value = null
  await withBusy(skillId, async () => {
    await userApi.updateSkill(skillId, { name })
    await loadList()
    if (detail.value && detail.value.skill_id === skillId) {
      detail.value = { ...detail.value, name }
    }
    actionNote.value = `已改名为「${name}」`
  })
}

async function copyForEdit(item: SkillListItem): Promise<void> {
  await withBusy(item.skill_id, async () => {
    const created = await userApi.copySkill(item.skill_id)
    actionNote.value = `已复制为「${created.name}」（草稿起步，修订 1 = 复制内容）`
    await loadList()
    select(created.skill_id)
  })
}

// ---- 共享到仓库（F4/问题 19）：选定修订 + 共享信息 + 明确确认上传 ----

/** 展开共享表单：默认选定当前修订，并拉取本人的共享技能作续传目标。 */
function openShare(): void {
  shareOpen.value = true
  actionError.value = null
  actionNote.value = null
  const current = revisions.value.find((rev) => rev.is_current)
  shareRevisionId.value = current?.revision_id ?? revisions.value[0]?.revision_id ?? ''
  if (mySharedSkills.value.length === 0) void loadMySharedSkills()
}

async function loadMySharedSkills(): Promise<void> {
  mySharedLoading.value = true
  try {
    const result = await userApi.browseRepositorySkills()
    mySharedSkills.value = result.skills.filter((skill) => skill.is_mine)
  } catch {
    mySharedSkills.value = [] // 续传目标拉取失败不阻塞新建共享
  } finally {
    mySharedLoading.value = false
  }
}

/** 确认上传：页面确认按钮即用户真实共享意图（confirm_share=true）。
 * 与 Agent 工具共用同一服务端规则：归属/修订/名称唯一/续传仅本人/内容筛查。 */
async function submitShare(): Promise<void> {
  const skillId = detail.value?.skill_id
  if (!skillId || shareBusy.value) return
  if (!shareRevisionId.value) {
    actionError.value = '请选定要共享的修订'
    return
  }
  const displayVersion = shareVersion.value.trim()
  if (!displayVersion) {
    actionError.value = '请填写共享版本号'
    return
  }
  if (shareMode.value === 'create' && !shareName.value.trim()) {
    actionError.value = '新建共享技能需填写共享名称'
    return
  }
  if (shareMode.value === 'continue' && !shareTargetId.value) {
    actionError.value = '请选择续传目标'
    return
  }
  shareBusy.value = true
  actionError.value = null
  actionNote.value = null
  try {
    const result = await userApi.uploadToRepository({
      skill_id: skillId,
      revision_id: shareRevisionId.value,
      display_version: displayVersion,
      ...(shareMode.value === 'create'
        ? { name: shareName.value.trim(), summary: shareSummary.value.trim() || undefined }
        : { repository_skill_id: shareTargetId.value }),
    })
    actionNote.value = `已提交共享：${result.repository_skill_name} v${result.display_version}` +
      `（版本 ${result.version_no}，待管理员发布）`
    shareOpen.value = false
    shareName.value = ''
    shareSummary.value = ''
    shareVersion.value = ''
    shareTargetId.value = ''
  } catch (err) {
    actionError.value = err instanceof ApiError ? err.message : '共享上传失败'
  } finally {
    shareBusy.value = false
  }
}

async function removeSkill(item: SkillListItem): Promise<void> {
  await withBusy(item.skill_id, async () => {
    await userApi.deleteSkill(item.skill_id)
    if (selectedId.value === item.skill_id) {
      selectedId.value = null
      detail.value = null
      revisions.value = []
      void router.replace({ name: 'skills' })
    }
    await loadList()
    actionNote.value = `已删除「${item.name}」`
  })
}

/**
 * 使用/对话修改（P07-09）：预选技能引用后回到对话输入区。不新开对话、
 * 不切换会话、不自动运行——用户在输入区确认/补充诉求后手动发送。
 */
function preselectInConversation(item: SkillListItem, mode: 'formal' | 'draft'): void {
  clearAction()
  chat.pendingSkillRef = {
    skill_id: item.skill_id,
    name: item.name,
    mode,
    revision_no: mode === 'formal' ? item.current_revision_no : null,
    version_label: skillVersionLabel(mode, item.current_revision_no),
  }
  // 预选即选中：工作区标题与内容在发送前就应显示这个技能，而不是「技能」占位
  // （用户在这里明确选了一个技能，标题还写泛称等于不给反馈）。
  chat.preselectSkill(item.skill_id, item.name)
  // 保持当前会话（activeId 不变；URL 带上 id 便于刷新恢复）
  void router.push(
    chat.activeId !== null
      ? { name: 'chat', params: { conversationId: chat.activeId } }
      : { name: 'chat' },
  )
}

function useInConversation(item: SkillListItem): void {
  // 默认当前修订；尚无修订的技能只能引用草稿
  preselectInConversation(item, item.current_revision_no !== null ? 'formal' : 'draft')
}

function editInConversation(item: SkillListItem): void {
  // 修改从草稿（工作副本）继续；无草稿则引用当前修订
  preselectInConversation(item, item.has_draft ? 'draft' : 'formal')
}

function versionText(item: SkillListItem): string {
  if (item.current_revision_no === null) return '尚未保存修订'
  return `个人修订 ${item.current_revision_no}`
}

function timeText(iso: string | null): string {
  if (!iso) return ''
  const date = new Date(iso.endsWith('Z') || iso.includes('+') ? iso : `${iso}Z`)
  if (Number.isNaN(date.getTime())) return ''
  return date.toLocaleDateString('zh-CN', { year: 'numeric', month: 'numeric', day: 'numeric' })
}

onMounted(async () => {
  chat.nav = 'skills'
  await loadList()
  const target = route.params.skillId
  if (typeof target === 'string' && target.length > 0) {
    void loadDetail(target)
  }
})

watch(
  () => route.params.skillId,
  (target) => {
    if (route.name !== 'skills') return
    const id = typeof target === 'string' && target.length > 0 ? target : null
    if (id === null && selectedId.value !== null) {
      selectedId.value = null
      detail.value = null
      revisions.value = []
    } else if (id !== null && id !== selectedId.value) {
      void loadDetail(id)
    }
  },
)

// ---- 响应式（P10-06）：<1024 列表转抽屉；选中后详情全宽并可返回列表 ----
const { viewport, listOpen, navOpen, openList, closeList, openNav, closeOverlay } =
  useListDrawer()

/** 列表可见：宽屏常驻；窄屏无选中时直接占满（列表页），有选中则按抽屉开关。 */
const listVisible = computed(() =>
  !viewport.isNarrow.value || selectedId.value === null || listOpen.value)

function selectFromList(skillId: string): void {
  select(skillId)
  closeList()
}

/** 详情页「列表」入口（窄屏）：打开抽屉但不丢选中，可回到原详情。 */
function showListDrawer(): void {
  openList()
}

/** 列表头的导航入口（<768）：导航也是抽屉，避免它长期占掉 56px。 */
function navTarget(event: Event): void {
  openNav(event)
}
</script>

<template>
  <div
    class="skills-page"
    :class="{
      'skills-page--narrow': viewport.isNarrow.value,
      'skills-page--list-open': listVisible && viewport.isNarrow.value,
      'skills-page--nav-open': navOpen,
    }"
  >
    <IconNav v-model="chat.nav" />
    <div
      v-if="(listOpen || navOpen) && viewport.isNarrow.value && (navOpen || selectedId !== null)"
      class="skills-page__backdrop"
      aria-hidden="true"
      @click="closeOverlay"
    ></div>
    <aside
      v-show="listVisible"
      id="skills-list"
      class="skills-side"
      :class="{ 'skills-side--drawer': viewport.isNarrow.value && listOpen }"
    >
      <header class="skills-side__header">
        <button
          v-if="viewport.isMobile.value"
          type="button"
          class="skills-side__nav"
          title="导航"
          aria-label="打开导航"
          aria-controls="main-nav"
          :aria-expanded="navOpen"
          @click="navTarget"
        >
          <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" aria-hidden="true">
            <path d="M4 6h16M4 12h10M4 18h16" />
          </svg>
        </button>
        <span class="skills-side__title">我的技能</span>
        <span class="skills-side__count">{{ filtered.length }}/{{ skills.length }}</span>
      </header>
      <div class="skills-side__tools">
        <input
          v-model="search"
          class="skills-side__search"
          type="search"
          placeholder="搜索技能名称"
          aria-label="搜索技能名称"
        />
        <div class="skills-side__filters" role="group" aria-label="来源筛选">
          <button
            v-for="option in [
              { key: 'all', label: '全部' },
              { key: 'draft', label: '有草稿' },
              { key: 'saved', label: '已保存' },
              { key: 'disabled', label: '已停用' },
            ] as const"
            :key="option.key"
            type="button"
            class="skills-side__filter"
            :class="{ 'skills-side__filter--active': sourceFilter === option.key }"
            :aria-pressed="sourceFilter === option.key"
            @click="sourceFilter = option.key"
          >
            {{ option.label }}
          </button>
        </div>
      </div>
      <div class="skills-side__list" role="list">
        <button
          v-for="item in filtered"
          :key="item.skill_id"
          type="button"
          role="listitem"
          class="skills-side__item"
          :class="{ 'skills-side__item--active': item.skill_id === selectedId }"
          @click="selectFromList(item.skill_id)"
        >
          <div class="skills-side__item-row">
            <span class="skills-side__item-name">{{ item.name }}</span>
            <span
              class="skills-side__badge"
              :class="item.status === 'disabled' ? 'skills-side__badge--off' : 'skills-side__badge--on'"
            >{{ item.status === 'disabled' ? '已停用' : '可用' }}</span>
          </div>
          <div class="skills-side__item-row skills-side__item-sub">
            <span class="skills-side__version">
              {{ item.has_draft ? '未保存草稿 · ' : '' }}{{ versionText(item) }}
            </span>
            <span class="skills-side__time">{{ timeText(item.updated_at) }}</span>
          </div>
        </button>
        <p v-if="!loading && listError" class="skills-side__error">{{ listError }}</p>
        <p v-else-if="!loading && filtered.length === 0" class="skills-side__empty">
          {{ skills.length === 0 ? '还没有个人技能，在对话中让助手制作一个' : '没有符合筛选的技能' }}
        </p>
      </div>
    </aside>

    <section class="skills-main" aria-label="技能详情">
      <div v-if="viewport.isNarrow.value" class="skills-main__mobile-bar">
        <button type="button" class="skills-main__back" @click="showListDrawer">
          <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">
            <path d="m15 6-6 6 6 6" />
          </svg>
          列表
        </button>
      </div>
      <div v-if="!selectedId" class="skills-main__placeholder">
        <p class="skills-main__hint">选择左侧技能查看详情、修订历史与操作</p>
      </div>
      <div v-else-if="detailLoading" class="skills-main__placeholder">
        <p class="skills-main__hint">正在加载技能详情…</p>
      </div>
      <div v-else-if="detailError" class="skills-main__placeholder">
        <p class="skills-main__hint">{{ detailError }}</p>
      </div>
      <div v-else-if="detail" class="skills-main__content">
        <header class="skills-main__header">
          <div class="skills-main__heading">
            <h1 class="skills-main__name">{{ detail.name }}</h1>
            <span
              class="skills-main__state"
              :class="detail.status === 'disabled' ? 'skills-main__state--off' : 'skills-main__state--on'"
            >{{ detail.status === 'disabled' ? '已停用' : '可用' }}</span>
            <span v-if="detail.has_draft" class="skills-main__state skills-main__state--draft">未保存草稿</span>
            <span class="skills-main__rev">个人修订 {{ detail.revision_no }}</span>
            <span v-if="detail.display_version" class="skills-main__version">{{ detail.display_version }}</span>
          </div>
          <div class="skills-main__actions">
            <button type="button" class="skills-main__action" :disabled="busySkillId === detail.skill_id" @click="useInConversation({ ...detail, skill_id: detail.skill_id, has_draft: detail.has_draft, current_revision_no: detail.revision_no, status: detail.status, protocol_version: null, workflow_id: null, content_hash: null, updated_at: null })">使用</button>
            <button type="button" class="skills-main__action" :disabled="busySkillId === detail.skill_id" @click="editInConversation({ ...detail, skill_id: detail.skill_id, has_draft: detail.has_draft, current_revision_no: detail.revision_no, status: detail.status, protocol_version: null, workflow_id: null, content_hash: null, updated_at: null })">对话修改</button>
            <button type="button" class="skills-main__action" :disabled="busySkillId === detail.skill_id" @click="copyForEdit({ ...detail, skill_id: detail.skill_id, has_draft: detail.has_draft, current_revision_no: detail.revision_no, status: detail.status, protocol_version: null, workflow_id: null, content_hash: null, updated_at: null })">复制修改</button>
            <button
              type="button"
              class="skills-main__action"
              :disabled="busySkillId === detail.skill_id"
              @click="toggleStatus({ ...detail, skill_id: detail.skill_id, has_draft: detail.has_draft, current_revision_no: detail.revision_no, status: detail.status, protocol_version: null, workflow_id: null, content_hash: null, updated_at: null })"
            >{{ detail.status === 'enabled' ? '停用' : '启用' }}</button>
            <button
              type="button"
              class="skills-main__action"
              :disabled="busySkillId === detail.skill_id || renamingId !== null"
              @click="renamingId = detail.skill_id; renameValue = detail.name"
            >改名</button>
            <button
              v-if="deletingId !== detail.skill_id"
              type="button"
              class="skills-main__action skills-main__action--danger"
              :disabled="busySkillId === detail.skill_id"
              @click="deletingId = detail.skill_id"
            >删除</button>
            <template v-else>
              <button
                type="button"
                class="skills-main__action skills-main__action--danger"
                :disabled="busySkillId === detail.skill_id"
                @click="deletingId = null; removeSkill({ ...detail, skill_id: detail.skill_id, has_draft: detail.has_draft, current_revision_no: detail.revision_no, status: detail.status, protocol_version: null, workflow_id: null, content_hash: null, updated_at: null })"
              >确认删除</button>
              <button type="button" class="skills-main__action" :disabled="busySkillId === detail.skill_id" @click="deletingId = null">取消</button>
            </template>
          </div>
        </header>

        <form v-if="renamingId === detail.skill_id" class="skills-main__rename" @submit.prevent="submitRename">
          <input
            v-model="renameValue"
            class="skills-main__rename-input"
            type="text"
            maxlength="200"
            aria-label="新技能名称"
            placeholder="新名称（1~200 字符）"
          />
          <button type="submit" class="skills-main__action" :disabled="busySkillId !== null">保存改名</button>
          <button type="button" class="skills-main__action" :disabled="busySkillId !== null" @click="renamingId = null">取消</button>
        </form>

        <p v-if="actionNote" class="skills-main__note skills-main__note--ok">{{ actionNote }}</p>
        <p v-if="actionError" class="skills-main__note skills-main__note--error">{{ actionError }}</p>

        <div class="skills-main__body">
          <section class="skills-main__section" aria-label="修订历史">
            <h2 class="skills-main__section-title">修订历史</h2>
            <div class="ui-table-scroll">
              <table class="skills-main__revisions">
                <thead>
                  <tr>
                    <th>修订</th><th>展示版本</th><th>文件</th><th>大小</th><th>保存时间</th>
                  </tr>
                </thead>
                <tbody>
                  <tr
                    v-for="rev in revisions"
                    :key="rev.revision_id"
                    :class="{ 'skills-main__revision--current': rev.is_current }"
                  >
                    <td>{{ rev.revision_no }}{{ rev.is_current ? '（当前）' : '' }}</td>
                    <td>{{ rev.display_version ?? '—' }}</td>
                    <td>{{ rev.file_count }}</td>
                    <td>{{ rev.total_bytes }} B</td>
                    <td>{{ timeText(rev.created_at) }}</td>
                  </tr>
                </tbody>
              </table>
            </div>
          </section>

          <section class="skills-main__section" aria-label="共享到仓库">
            <div class="skills-main__section-head">
              <h2 class="skills-main__section-title">共享到仓库</h2>
              <button
                v-if="!shareOpen"
                type="button"
                class="skills-main__action"
                :disabled="revisions.length === 0"
                @click="openShare"
              >共享修订…</button>
            </div>
            <form v-if="shareOpen" class="skills-main__share" @submit.prevent="submitShare">
              <div class="skills-main__share-row">
                <label class="skills-main__share-label" for="share-revision">共享修订</label>
                <select id="share-revision" v-model="shareRevisionId" class="skills-main__share-input" :disabled="shareBusy">
                  <option v-for="rev in revisions" :key="rev.revision_id" :value="rev.revision_id">
                    修订 {{ rev.revision_no }}{{ rev.display_version ? `（${rev.display_version}）` : '' }}{{ rev.is_current ? ' · 当前' : '' }}
                  </option>
                </select>
              </div>
              <div class="skills-main__share-row">
                <label class="skills-main__share-label">目标</label>
                <label class="skills-main__share-radio">
                  <input v-model="shareMode" type="radio" value="create" :disabled="shareBusy" />
                  <span>新建共享技能</span>
                </label>
                <label class="skills-main__share-radio">
                  <input v-model="shareMode" type="radio" value="continue" :disabled="shareBusy || mySharedSkills.length === 0" />
                  <span>续传我的共享技能</span>
                </label>
              </div>
              <div v-if="shareMode === 'create'" class="skills-main__share-row">
                <label class="skills-main__share-label" for="share-name">共享名称</label>
                <input
                  id="share-name"
                  v-model="shareName"
                  class="skills-main__share-input"
                  type="text"
                  maxlength="200"
                  placeholder="全局唯一（1~200 字符）"
                  :disabled="shareBusy"
                />
              </div>
              <div v-if="shareMode === 'create'" class="skills-main__share-row">
                <label class="skills-main__share-label" for="share-summary">简介</label>
                <input
                  id="share-summary"
                  v-model="shareSummary"
                  class="skills-main__share-input"
                  type="text"
                  maxlength="500"
                  placeholder="可选"
                  :disabled="shareBusy"
                />
              </div>
              <div v-if="shareMode === 'continue'" class="skills-main__share-row">
                <label class="skills-main__share-label" for="share-target">续传目标</label>
                <select id="share-target" v-model="shareTargetId" class="skills-main__share-input" :disabled="shareBusy">
                  <option value="" disabled>{{ mySharedLoading ? '加载中…' : '请选择本人的共享技能' }}</option>
                  <option v-for="skill in mySharedSkills" :key="skill.repository_skill_id" :value="skill.repository_skill_id">
                    {{ skill.name }}
                  </option>
                </select>
              </div>
              <div class="skills-main__share-row">
                <label class="skills-main__share-label" for="share-version">共享版本号</label>
                <input
                  id="share-version"
                  v-model="shareVersion"
                  class="skills-main__share-input"
                  type="text"
                  maxlength="32"
                  placeholder="如 1.0.0"
                  :disabled="shareBusy"
                />
              </div>
              <p class="skills-main__share-note">
                内容将经过与对话上传同一套安全筛查；版本提交后为待发布，由管理员流转发布。
              </p>
              <div class="skills-main__share-actions">
                <button type="button" class="skills-main__action" :disabled="shareBusy" @click="shareOpen = false">取消</button>
                <button type="submit" class="skills-main__action" :disabled="shareBusy">
                  {{ shareBusy ? '提交中…' : '确认上传' }}
                </button>
              </div>
            </form>
            <p v-else class="skills-main__share-note">
              选定一个修订，填写共享信息后上传；对话内 Agent 发起的共享也走同一套归属与筛查规则。
            </p>
          </section>

          <section class="skills-main__section" aria-label="文件内容">
            <div class="skills-main__section-head">
              <h2 class="skills-main__section-title">文件内容</h2>
              <div class="skills-main__file-views" role="group" aria-label="文件视图">
                <button
                  v-for="option in [{ key: 'readme', label: '说明 SKILL.md' }, { key: 'raw', label: '原始 workflow.json' }] as const"
                  :key="option.key"
                  type="button"
                  class="skills-main__file-view"
                  :class="{ 'skills-main__file-view--active': fileView === option.key }"
                  :aria-pressed="fileView === option.key"
                  @click="fileView = option.key"
                >
                  {{ option.label }}
                </button>
              </div>
            </div>
            <div class="skills-main__files">
              <div
                v-for="file in detail.files"
                :key="file.path"
                class="skills-main__file"
              >
                <span class="skills-main__file-path">{{ file.path }}</span>
                <span class="skills-main__file-bytes">{{ file.bytes }} B</span>
              </div>
            </div>
            <pre class="skills-main__code">{{ fileView === 'readme' ? readme : rawConfig }}</pre>
          </section>
        </div>
      </div>
    </section>
  </div>
</template>

<style scoped>
.skills-page {
  height: 100vh;
  display: flex;
  overflow: hidden;
  background: var(--main-bg);
}
.skills-side {
  width: 300px;
  flex: none;
  display: flex;
  flex-direction: column;
  border-right: 1px solid var(--border);
  background: var(--panel-bg);
  min-height: 0;
}
.skills-side__header {
  display: flex;
  align-items: center;
  justify-content: space-between;
  padding: 16px 16px 8px;
}
.skills-side__nav {
  display: none;
}
.skills-side__title {
  font-size: 15px;
  font-weight: 600;
  color: var(--text);
}
.skills-side__count {
  font-size: 12px;
  color: var(--text-faint);
}
.skills-side__tools {
  padding: 0 12px 10px;
  display: flex;
  flex-direction: column;
  gap: 8px;
}
.skills-side__search {
  width: 100%;
  box-sizing: border-box;
  padding: 7px 10px;
  font-size: 13px;
  border: 1px solid var(--border);
  border-radius: 8px;
  background: var(--card-bg);
  color: var(--text);
}
.skills-side__search:focus {
  outline: none;
  border-color: var(--accent);
}
.skills-side__filters {
  display: flex;
  gap: 6px;
  flex-wrap: wrap;
}
.skills-side__filter {
  padding: 4px 10px;
  font-size: 12px;
  border: 1px solid var(--border);
  border-radius: 999px;
  background: var(--card-bg);
  color: var(--text-secondary);
  cursor: pointer;
}
.skills-side__filter:hover {
  border-color: var(--border-strong);
}
.skills-side__filter--active {
  border-color: var(--accent);
  background: var(--accent-bg);
  color: var(--accent);
}
.skills-side__list {
  flex: 1;
  overflow-y: auto;
  padding: 0 8px 8px;
  min-height: 0;
}
.skills-side__item {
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
.skills-side__item:hover {
  background: var(--hover-bg);
}
.skills-side__item--active {
  background: var(--accent-bg);
}
.skills-side__item-row {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
}
.skills-side__item-name {
  font-size: 13px;
  color: var(--text);
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}
.skills-side__item--active .skills-side__item-name {
  color: var(--accent-strong);
}
.skills-side__badge {
  flex: none;
  font-size: 11px;
  padding: 1px 7px;
  border-radius: 999px;
}
.skills-side__badge--on {
  background: var(--success-bg);
  color: var(--success-text);
}
.skills-side__badge--off {
  background: var(--hover-bg);
  color: var(--text-secondary);
}
.skills-side__item-sub {
  margin-top: 3px;
}
.skills-side__version {
  font-size: 12px;
  color: var(--text-faint);
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}
.skills-side__time {
  flex: none;
  font-size: 12px;
  color: var(--text-faint);
}
.skills-side__empty,
.skills-side__error {
  padding: 24px 12px;
  font-size: 13px;
  color: var(--text-faint);
  text-align: center;
}
.skills-side__error {
  color: var(--danger);
}
.skills-main {
  flex: 1;
  min-width: 0;
  display: flex;
  flex-direction: column;
  overflow-y: auto;
}
.skills-main__placeholder {
  flex: 1;
  display: grid;
  place-items: center;
}
.skills-main__hint {
  font-size: 14px;
  color: var(--text-faint);
}
.skills-main__content {
  display: flex;
  flex-direction: column;
  gap: 14px;
  padding: 24px 28px 40px;
  max-width: 920px;
  width: 100%;
  box-sizing: border-box;
}
.skills-main__header {
  display: flex;
  flex-direction: column;
  gap: 10px;
}
.skills-main__heading {
  display: flex;
  align-items: center;
  gap: 10px;
  flex-wrap: wrap;
}
.skills-main__name {
  font-size: 20px;
  font-weight: 600;
  color: var(--text);
  margin: 0;
  /* 技能名可到 200 字符，且可能是 190 个无断点字符。不设上限时标题的
     min-content 宽度会把整行撑到 2500px，被容器裁掉且无法滚动看到。 */
  max-width: 100%;
  min-width: 0;
  overflow-wrap: anywhere;
}
.skills-main__state {
  font-size: 12px;
  padding: 2px 9px;
  border-radius: 999px;
}
.skills-main__state--on {
  background: var(--success-bg);
  color: var(--success-text);
}
.skills-main__state--off {
  background: var(--hover-bg);
  color: var(--text-secondary);
}
.skills-main__state--draft {
  background: var(--warn-badge-bg);
  color: var(--warn-badge-text);
}
.skills-main__rev {
  font-size: 12px;
  color: var(--text-secondary);
}
.skills-main__version {
  font-size: 12px;
  color: var(--text-faint);
}
.skills-main__actions {
  display: flex;
  gap: 8px;
  flex-wrap: wrap;
}
.skills-main__action {
  padding: 6px 13px;
  font-size: 13px;
  border: 1px solid var(--border-strong);
  border-radius: 8px;
  background: var(--card-bg);
  color: var(--text);
  cursor: pointer;
}
.skills-main__action:hover:not(:disabled) {
  border-color: var(--accent);
  color: var(--accent);
}
.skills-main__action:disabled {
  border-color: var(--border);
  background: var(--hover-bg);
  color: var(--text-faint);
  cursor: not-allowed;
}
.skills-main__action--danger {
  border-color: var(--danger-border);
  color: var(--danger);
}
.skills-main__action--danger:hover:not(:disabled) {
  border-color: var(--danger);
  background: var(--danger-bg);
  color: var(--danger);
}
.skills-main__rename {
  display: flex;
  gap: 8px;
  align-items: center;
}
.skills-main__rename-input {
  flex: 1;
  max-width: 360px;
  padding: 6px 10px;
  font-size: 13px;
  border: 1px solid var(--border);
  border-radius: 8px;
  color: var(--text);
}
.skills-main__rename-input:focus {
  outline: none;
  border-color: var(--accent);
}
.skills-main__note {
  font-size: 12px;
  line-height: 1.5;
  margin: 0;
  word-break: break-all;
}
.skills-main__note--ok {
  color: var(--success);
}
.skills-main__note--error {
  color: var(--danger);
}
.skills-main__body {
  display: flex;
  flex-direction: column;
  gap: 18px;
}
.skills-main__section {
  border: 1px solid var(--border);
  border-radius: 10px;
  padding: 14px 16px;
}
.skills-main__section-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 10px;
  flex-wrap: wrap;
}
/* ---- 共享到仓库表单（F4） ---- */
.skills-main__share {
  display: flex;
  flex-direction: column;
  gap: 10px;
  margin-top: 4px;
}
.skills-main__share-row {
  display: flex;
  align-items: center;
  gap: 12px;
  flex-wrap: wrap;
}
.skills-main__share-label {
  flex: none;
  width: 84px;
  font-size: 13px;
  color: var(--text-secondary);
}
.skills-main__share-input {
  flex: 1;
  min-width: 220px;
  max-width: 460px;
  padding: 7px 10px;
  font-size: 13px;
  border: 1px solid var(--border);
  border-radius: 8px;
  background: var(--card-bg);
  color: var(--text);
}
.skills-main__share-input:focus {
  outline: none;
  border-color: var(--accent);
}
.skills-main__share-radio {
  display: flex;
  align-items: center;
  gap: 6px;
  font-size: 13px;
  color: var(--text);
  cursor: pointer;
}
.skills-main__share-radio input {
  accent-color: var(--accent);
  margin: 0;
}
.skills-main__share-note {
  margin: 0;
  font-size: 12.5px;
  line-height: 1.6;
  color: var(--text-faint);
}
.skills-main__share-actions {
  display: flex;
  justify-content: flex-end;
  gap: 10px;
}
.skills-main__section-title {
  font-size: 14px;
  font-weight: 600;
  color: var(--text);
  margin: 0 0 10px;
}
.skills-main__section-head .skills-main__section-title {
  margin: 0;
}
.skills-main__file-views {
  display: flex;
  gap: 6px;
}
.skills-main__file-view {
  padding: 4px 10px;
  font-size: 12px;
  border: 1px solid var(--border);
  border-radius: 999px;
  background: var(--card-bg);
  color: var(--text-secondary);
  cursor: pointer;
}
.skills-main__file-view--active {
  border-color: var(--accent);
  background: var(--accent-bg);
  color: var(--accent);
}
.skills-main__revisions {
  width: 100%;
  border-collapse: collapse;
  font-size: 13px;
}
.skills-main__revisions th {
  text-align: left;
  font-weight: 500;
  color: var(--text-secondary);
  padding: 6px 8px;
  border-bottom: 1px solid var(--border);
  white-space: nowrap;
}
.skills-main__revisions td {
  padding: 7px 8px;
  color: var(--text);
  border-bottom: 1px solid var(--divider);
  /* 窄屏靠 .ui-table-scroll 横向滚动；单元格不折行，避免表头/日期被压成竖排 */
  white-space: nowrap;
}
.skills-main__revision--current td {
  color: var(--accent-strong);
}
.skills-main__files {
  display: flex;
  gap: 8px;
  flex-wrap: wrap;
  margin: 12px 0;
}
.skills-main__file {
  display: inline-flex;
  gap: 6px;
  align-items: center;
  font-size: 12px;
  padding: 3px 9px;
  border: 1px solid var(--border);
  border-radius: 999px;
  color: var(--text-secondary);
}
.skills-main__file-path {
  color: var(--text);
}
.skills-main__file-bytes {
  color: var(--text-faint);
}
.skills-main__code {
  margin: 0;
  padding: 12px;
  font-size: 12px;
  line-height: 1.6;
  background: var(--panel-bg);
  border: 1px solid var(--border);
  border-radius: 8px;
  color: var(--text);
  overflow: auto;
  max-height: 420px;
  white-space: pre-wrap;
  word-break: break-word;
}

/* ---- <1024 主从页转"列表 / 详情"单栏（P10-06） ---- */
@media (max-width: 1023px) {
  .skills-side {
    width: 100%;
    border-right: none;
  }
  .skills-side--drawer {
    position: fixed;
    left: 56px;
    top: 0;
    bottom: 0;
    z-index: 26;
    width: min(320px, 84vw);
    box-shadow: var(--shadow-overlay);
  }
  .skills-page__backdrop {
    position: fixed;
    inset: 0;
    z-index: 24;
    background: rgba(0, 0, 0, 0.32);
  }
  .skills-main__mobile-bar {
    display: flex;
    align-items: center;
    padding: 6px 8px;
    border-bottom: 1px solid var(--border);
  }
  .skills-main__back {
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
  .skills-main__back svg {
    width: 16px;
    height: 16px;
  }
  .skills-main__back:hover {
    background: var(--hover-bg);
  }
  .skills-main__content {
    padding: 12px 14px 28px;
  }
}
@media (max-width: 767px) {
  .skills-side__item {
    min-height: var(--touch-target);
    padding: 10px;
  }
  .skills-side__filter {
    min-height: 32px;
  }
  .skills-side__search {
    min-height: 36px;
  }
  .skills-main__mobile-bar {
    position: sticky;
    top: 0;
    z-index: 10;
    background: var(--main-bg);
  }
  .skills-main__back {
    min-height: var(--touch-target);
    padding: 8px 10px;
  }
  .skills-main__actions {
    gap: 6px;
  }
  .skills-main__action {
    min-height: var(--touch-target);
  }
  .skills-main__content {
    padding: 10px 12px 32px;
  }
  .skills-main__section {
    padding: 12px;
  }
  .skills-side--drawer {
    left: 0;
    width: min(300px, 86vw);
  }
  /* <768 导航让位内容：图标导航转抽屉，列表/详情占满整屏 */
  .skills-page :deep(.icon-nav) {
    position: fixed;
    left: 0;
    top: 0;
    bottom: 0;
    z-index: 28;
    transform: translateX(-100%);
    transition: transform 0.18s ease;
  }
  .skills-page--nav-open :deep(.icon-nav) {
    transform: none;
  }
  .skills-page__backdrop {
    z-index: 27;
  }
  .skills-side__nav {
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
  .skills-side__nav svg {
    width: 18px;
    height: 18px;
  }
  .skills-side__nav:hover {
    background: var(--hover-bg);
    color: var(--text);
  }
  .skills-side__header {
    padding: 8px 12px 6px;
  }
}
</style>
