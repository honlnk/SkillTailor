<script setup lang="ts">
/**
 * 技能仓库页面（P08-08）：浏览搜索、版本详情、兼容检查、下载与安装。
 * - 列表 = GET /repository/skills（只列对本人有可见版本的技能；名称/简介
 *   服务端搜索）；
 * - 详情 = 技能头（作者/简介/推荐指针）+ 可见版本表（他人只见已发布）；
 * - 版本详情 = 输入 Schema/依赖/示例/节点/文件清单（安装前数据源）；
 * - 兼容检查 = 以当前工具契约重校验（上传通过≠今天仍兼容）；
 * - 下载 = 文件全集 + 内容哈希（完整性核对）；
 * - 安装 = 已发布版本复制为个人技能（修订 1 + 同内容草稿，同「复制修改」
 *   语义）；同名自动「共享副本」后缀；同版本/其它版本 409（升级在 P08-09）；
 *   安装不增加业务权限。
 */
import { computed, onMounted, ref, watch } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { ApiError } from '@agent-platform/api-client'
import type {
  RepositoryCompatibilityReport,
  RepositorySkillView,
  RepositoryVersionDetail,
  RepositoryVersionDownload,
  RepositoryVersionItem,
} from '@agent-platform/api-client'
import IconNav from '../components/workspace/IconNav.vue'
import { userApi } from '../lib/api'
import { useListDrawer } from '../lib/listDrawer'
import { useChatStore } from '../stores/chat'

const STATUS_LABELS: Record<RepositoryVersionItem['status'], string> = {
  pending: '待验证',
  draft: '已退回',
  published: '已发布',
  deprecated: '已废弃',
}

const chat = useChatStore()
const route = useRoute()
const router = useRouter()

const skills = ref<RepositorySkillView[]>([])
const loading = ref(false)
const listError = ref<string | null>(null)
const search = ref('')
const searching = ref(false)

const selectedId = ref<string | null>(null)
const detail = ref<RepositorySkillView | null>(null)
const detailLoading = ref(false)
const detailError = ref<string | null>(null)

const selectedVersionId = ref<string | null>(null)
const versionDetail = ref<RepositoryVersionDetail | null>(null)
const versionLoading = ref(false)
const versionError = ref<string | null>(null)

const compat = ref<RepositoryCompatibilityReport | null>(null)
const compatLoading = ref(false)

const download = ref<RepositoryVersionDownload | null>(null)
const downloadLoading = ref(false)

const actionError = ref<string | null>(null)
const actionNote = ref<string | null>(null)
const busyVersionId = ref<string | null>(null)

const requiredInputs = computed<string[]>(() => {
  const schema = versionDetail.value?.inputs_schema
  if (!schema || typeof schema !== 'object') return []
  const required = (schema as { required?: unknown }).required
  return Array.isArray(required) ? required.map(String) : []
})

const inputFields = computed<string[]>(() => {
  const schema = versionDetail.value?.inputs_schema
  if (!schema || typeof schema !== 'object') return []
  const props = (schema as { properties?: unknown }).properties
  if (!props || typeof props !== 'object') return []
  return Object.keys(props as Record<string, unknown>)
})

async function loadList(keyword = search.value): Promise<void> {
  loading.value = true
  listError.value = null
  try {
    const trimmed = keyword.trim()
    const result = await userApi.browseRepositorySkills(trimmed === '' ? undefined : trimmed)
    skills.value = result.skills
  } catch (err) {
    listError.value = err instanceof ApiError ? err.message : '仓库清单加载失败'
  } finally {
    loading.value = false
  }
}

let searchTimer: ReturnType<typeof setTimeout> | null = null
watch(search, (value) => {
  if (searchTimer !== null) clearTimeout(searchTimer)
  // 防抖：服务端搜索（名称/简介模糊匹配）
  searchTimer = setTimeout(() => {
    searching.value = true
    void loadList(value).finally(() => {
      searching.value = false
    })
  }, 300)
})

function resetVersionState(): void {
  selectedVersionId.value = null
  versionDetail.value = null
  versionError.value = null
  compat.value = null
  download.value = null
  actionError.value = null
  actionNote.value = null
}

async function loadDetail(skillId: string): Promise<void> {
  selectedId.value = skillId
  detail.value = null
  resetVersionState()
  detailError.value = null
  detailLoading.value = true
  try {
    detail.value = await userApi.repositorySkillDetail(skillId)
    // 默认选中推荐版本，否则最新可见版本
    const target = detail.value.versions.find(
      (v) => v.version_id === detail.value?.recommended_version_id,
    ) ?? detail.value.versions[0]
    if (target) void selectVersion(target.version_id)
  } catch (err) {
    detailError.value = err instanceof ApiError ? err.message : '技能详情加载失败'
  } finally {
    detailLoading.value = false
  }
}

function select(skillId: string): void {
  if (skillId === selectedId.value) return
  void router.replace({ name: 'repository', params: { skillId } })
  void loadDetail(skillId)
}

// ---- 响应式（P10-06）：<1024 列表转抽屉；选中后详情全宽并可回列表 ----
const { viewport, listOpen, navOpen, openList, closeList, openNav, closeOverlay } =
  useListDrawer()

const listVisible = computed(() =>
  !viewport.isNarrow.value || selectedId.value === null || listOpen.value)

function selectFromList(skillId: string): void {
  select(skillId)
  closeList()
}

async function selectVersion(versionId: string): Promise<void> {
  selectedVersionId.value = versionId
  versionDetail.value = null
  compat.value = null
  download.value = null
  versionError.value = null
  actionError.value = null
  actionNote.value = null
  versionLoading.value = true
  try {
    versionDetail.value = await userApi.repositoryVersionDetail(versionId)
  } catch (err) {
    versionError.value = err instanceof ApiError ? err.message : '版本详情加载失败'
  } finally {
    versionLoading.value = false
  }
}

async function runCompatibility(versionId: string): Promise<void> {
  if (busyVersionId.value) return
  busyVersionId.value = versionId
  compatLoading.value = true
  actionError.value = null
  try {
    compat.value = await userApi.repositoryVersionCompatibility(versionId)
  } catch (err) {
    actionError.value = err instanceof ApiError ? err.message : '兼容检查失败'
  } finally {
    compatLoading.value = false
    busyVersionId.value = null
  }
}

async function loadDownload(versionId: string): Promise<void> {
  if (busyVersionId.value) return
  busyVersionId.value = versionId
  downloadLoading.value = true
  actionError.value = null
  try {
    download.value = await userApi.repositoryVersionDownload(versionId)
  } catch (err) {
    actionError.value = err instanceof ApiError ? err.message : '下载信息加载失败'
  } finally {
    downloadLoading.value = false
    busyVersionId.value = null
  }
}

async function installVersion(versionId: string): Promise<void> {
  if (busyVersionId.value) return
  busyVersionId.value = versionId
  actionError.value = null
  actionNote.value = null
  try {
    const result = await userApi.installRepositoryVersion(versionId)
    actionNote.value =
      `已安装「${result.name}」（修订 ${result.revision_no}，内容哈希 ${result.content_hash.slice(0, 8)}…）`
      + '：副本在「我的技能」中，可启停/对话修改；安装不增加数据权限'
    await refreshDetail()
  } catch (err) {
    actionError.value = err instanceof ApiError ? err.message : '安装失败'
  } finally {
    busyVersionId.value = null
  }
}

/** 升级到目标已发布版本（P08-09）：同一份副本追加修订，旧运行不受影响。 */
async function upgradeVersion(versionId: string): Promise<void> {
  if (busyVersionId.value) return
  busyVersionId.value = versionId
  actionError.value = null
  actionNote.value = null
  try {
    const result = await userApi.upgradeRepositoryVersion(versionId)
    actionNote.value =
      `已升级到 v${result.version_no}（副本修订 ${result.revision_no}，内容哈希 `
      + `${result.content_hash.slice(0, 8)}…）：旧运行和等待中的问题继续用原快照，新运行使用新版本`
    await refreshDetail()
  } catch (err) {
    actionError.value = err instanceof ApiError ? err.message : '升级失败'
  } finally {
    busyVersionId.value = null
  }
}

/** 安装/升级后刷新技能详情（my_installation 与版本操作位随之更新）。 */
async function refreshDetail(): Promise<void> {
  if (!selectedId.value) return
  try {
    detail.value = await userApi.repositorySkillDetail(selectedId.value)
  } catch {
    // 刷新失败不覆盖操作结果提示
  }
}

/** 当前版本是否已是本人安装版本（P08-09）。 */
function isInstalledVersion(versionId: string): boolean {
  return detail.value?.my_installation?.version_id === versionId
}

function goMySkills(): void {
  void router.push({ name: 'skills' })
}

function timeText(iso: string | null): string {
  if (!iso) return ''
  const date = new Date(iso.endsWith('Z') || iso.includes('+') ? iso : `${iso}Z`)
  if (Number.isNaN(date.getTime())) return ''
  return date.toLocaleDateString('zh-CN', { year: 'numeric', month: 'numeric', day: 'numeric' })
}

onMounted(async () => {
  chat.nav = 'repository'
  await loadList()
  const target = route.params.skillId
  if (typeof target === 'string' && target.length > 0) {
    void loadDetail(target)
  }
})

watch(
  () => route.params.skillId,
  (target) => {
    if (route.name !== 'repository') return
    const id = typeof target === 'string' && target.length > 0 ? target : null
    if (id === null && selectedId.value !== null) {
      selectedId.value = null
      detail.value = null
      resetVersionState()
    } else if (id !== null && id !== selectedId.value) {
      void loadDetail(id)
    }
  },
)
</script>

<template>
  <div
    class="repo-page"
    :class="{
      'repo-page--narrow': viewport.isNarrow.value,
      'repo-page--list-open': listVisible && viewport.isNarrow.value,
      'repo-page--nav-open': navOpen,
    }"
  >
    <IconNav v-model="chat.nav" />
    <div
      v-if="(listOpen || navOpen) && viewport.isNarrow.value && (navOpen || selectedId !== null)"
      class="repo-page__backdrop"
      aria-hidden="true"
      @click="closeOverlay"
    ></div>
    <aside v-show="listVisible" class="repo-side" :class="{ 'repo-side--drawer': viewport.isNarrow.value && listOpen }">
      <header class="repo-side__header">
        <button
          v-if="viewport.isMobile.value"
          type="button"
          class="repo-side__nav"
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
        <span class="repo-side__title">技能仓库</span>
        <span class="repo-side__count">{{ skills.length }}</span>
      </header>
      <div class="repo-side__tools">
        <input
          v-model="search"
          class="repo-side__search"
          type="search"
          placeholder="搜索名称/简介"
          aria-label="搜索共享技能"
        />
      </div>
      <div class="repo-side__list" role="list">
        <button
          v-for="item in skills"
          :key="item.repository_skill_id"
          type="button"
          role="listitem"
          class="repo-side__item"
          :class="{ 'repo-side__item--active': item.repository_skill_id === selectedId }"
          @click="selectFromList(item.repository_skill_id)"
        >
          <div class="repo-side__item-row">
            <span class="repo-side__item-name">{{ item.name }}</span>
            <span class="repo-side__badge">{{ item.published_count }} 个已发布</span>
          </div>
          <div class="repo-side__item-row repo-side__item-sub">
            <span class="repo-side__author">{{ item.author_name ?? '—' }}</span>
            <span v-if="item.latest_published !== null" class="repo-side__time">最新 v{{ item.latest_published }}</span>
          </div>
        </button>
        <p v-if="!loading && listError" class="repo-side__error">{{ listError }}</p>
        <p v-else-if="searching" class="repo-side__empty">搜索中…</p>
        <p v-else-if="!loading && skills.length === 0" class="repo-side__empty">
          {{ search.trim() === '' ? '仓库还没有可见的共享技能' : '没有匹配的共享技能' }}
        </p>
      </div>
    </aside>

    <section class="repo-main" aria-label="共享技能详情">
      <div v-if="viewport.isNarrow.value" class="repo-main__mobile-bar">
        <button type="button" class="repo-main__back" @click="openList">
          <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">
            <path d="m15 6-6 6 6 6" />
          </svg>
          列表
        </button>
      </div>
      <div v-if="!selectedId" class="repo-main__placeholder">
        <p class="repo-main__hint">选择左侧共享技能查看版本、兼容性与安装</p>
      </div>
      <div v-else-if="detailLoading" class="repo-main__placeholder">
        <p class="repo-main__hint">正在加载技能详情…</p>
      </div>
      <div v-else-if="detailError" class="repo-main__placeholder">
        <p class="repo-main__hint">{{ detailError }}</p>
      </div>
      <div v-else-if="detail" class="repo-main__content">
        <header class="repo-main__header">
          <h1 class="repo-main__name">{{ detail.name }}</h1>
          <span class="repo-main__meta">作者 {{ detail.author_name ?? '—' }}</span>
        </header>
        <p v-if="detail.summary" class="repo-main__summary">{{ detail.summary }}</p>
        <p v-else class="repo-main__summary repo-main__summary--empty">（作者未填简介）</p>

        <section class="repo-main__section" aria-label="版本清单">
          <h2 class="repo-main__section-title">版本</h2>
          <div class="ui-table-scroll">
            <table class="repo-main__versions">
            <thead>
              <tr>
                <th>版本</th><th>状态</th><th>文件</th><th>大小</th><th>上传</th><th>日期</th><th></th>
              </tr>
            </thead>
            <tbody>
              <tr
                v-for="v in detail.versions"
                :key="v.version_id"
                :class="{ 'repo-main__version--selected': v.version_id === selectedVersionId }"
                @click="selectVersion(v.version_id)"
              >
                <td class="repo-main__version-label">
                  v{{ v.version_no }} {{ v.display_version }}
                  <span
                    v-if="v.version_id === detail.recommended_version_id"
                    class="repo-main__recommend"
                  >推荐</span>
                </td>
                <td>
                  <span class="repo-main__status" :class="`repo-main__status--${v.status}`">
                    {{ STATUS_LABELS[v.status] }}
                  </span>
                </td>
                <td>{{ v.file_count }}</td>
                <td>{{ v.total_bytes }} B</td>
                <td>{{ v.uploaded_by_name ?? '—' }}</td>
                <td>{{ timeText(v.created_at) }}</td>
                <td>
                  <button
                    v-if="v.status === 'published' && isInstalledVersion(v.version_id)"
                    type="button"
                    class="repo-main__installed"
                    disabled
                    title="当前安装版本（副本在「我的技能」中）"
                  >已安装</button>
                  <button
                    v-else-if="v.status === 'published' && detail.my_installation"
                    type="button"
                    class="repo-main__action"
                    :disabled="busyVersionId !== null"
                    title="同一份副本追加修订：旧运行不受影响，新运行用新版本"
                    @click.stop="upgradeVersion(v.version_id)"
                  >升级</button>
                  <button
                    v-else-if="v.status === 'published'"
                    type="button"
                    class="repo-main__action repo-main__action--primary"
                    :disabled="busyVersionId !== null"
                    @click.stop="installVersion(v.version_id)"
                  >安装</button>
                  <span v-else class="repo-main__not-installable">不可安装</span>
                </td>
              </tr>
            </tbody>
          </table>
          </div>
          <p class="repo-main__tip">非已发布版本仅作者可见；只有已发布版本可安装</p>
        </section>

        <p v-if="actionNote" class="repo-main__note repo-main__note--ok">
          {{ actionNote }}
          <button type="button" class="repo-main__link" @click="goMySkills">去「我的技能」查看</button>
        </p>
        <p v-if="actionError" class="repo-main__note repo-main__note--error">{{ actionError }}</p>

        <div v-if="selectedVersionId" class="repo-main__body">
          <div v-if="versionLoading" class="repo-main__placeholder">
            <p class="repo-main__hint">正在加载版本详情…</p>
          </div>
          <div v-else-if="versionError" class="repo-main__placeholder">
            <p class="repo-main__hint">{{ versionError }}</p>
          </div>
          <template v-else-if="versionDetail">
            <header class="repo-main__version-head">
              <div class="repo-main__version-heading">
                <h3 class="repo-main__version-title">
                  v{{ versionDetail.version_no }} {{ versionDetail.display_version }}
                </h3>
                <span class="repo-main__hash" :title="versionDetail.content_hash">
                  哈希 {{ versionDetail.content_hash.slice(0, 12) }}…
                </span>
              </div>
              <div class="repo-main__version-actions">
                <button
                  type="button"
                  class="repo-main__action"
                  :disabled="busyVersionId !== null || compatLoading"
                  @click="runCompatibility(versionDetail.version_id)"
                >{{ compatLoading ? '检查中…' : '兼容检查' }}</button>
                <button
                  type="button"
                  class="repo-main__action"
                  :disabled="busyVersionId !== null || downloadLoading"
                  @click="loadDownload(versionDetail.version_id)"
                >{{ downloadLoading ? '获取中…' : '下载信息' }}</button>
                <button
                  v-if="versionDetail.status === 'published' && detail.my_installation && !isInstalledVersion(versionDetail.version_id)"
                  type="button"
                  class="repo-main__action repo-main__action--primary"
                  :disabled="busyVersionId !== null"
                  title="同一份副本追加修订：旧运行不受影响，新运行用新版本"
                  @click="upgradeVersion(versionDetail.version_id)"
                >升级到此版本</button>
                <button
                  v-else-if="versionDetail.status === 'published' && !detail.my_installation"
                  type="button"
                  class="repo-main__action repo-main__action--primary"
                  :disabled="busyVersionId !== null"
                  @click="installVersion(versionDetail.version_id)"
                >安装此版本</button>
                <span
                  v-else-if="versionDetail.status === 'published' && isInstalledVersion(versionDetail.version_id)"
                  class="repo-main__installed"
                >当前安装版本</span>
              </div>
            </header>

            <section class="repo-main__section" aria-label="输入与依赖">
              <h2 class="repo-main__section-title">输入与依赖</h2>
              <dl class="repo-main__facts">
                <div class="repo-main__fact">
                  <dt>输入字段</dt>
                  <dd>
                    <template v-if="inputFields.length > 0">
                      <span
                        v-for="field in inputFields"
                        :key="field"
                        class="repo-main__chip"
                        :class="{ 'repo-main__chip--required': requiredInputs.includes(field) }"
                      >{{ field }}{{ requiredInputs.includes(field) ? ' *' : '' }}</span>
                    </template>
                    <span v-else>（流程未声明输入）</span>
                  </dd>
                </div>
                <div class="repo-main__fact">
                  <dt>依赖工具</dt>
                  <dd>
                    <template v-if="versionDetail.dependencies.length > 0">
                      <span
                        v-for="dep in versionDetail.dependencies"
                        :key="dep.tool"
                        class="repo-main__chip"
                      >{{ dep.tool }}（契约 v{{ dep.contract_version }}）</span>
                    </template>
                    <span v-else>（无）</span>
                  </dd>
                </div>
                <div class="repo-main__fact">
                  <dt>示例</dt>
                  <dd>
                    <pre v-if="versionDetail.examples" class="repo-main__code">{{ JSON.stringify(versionDetail.examples, null, 2) }}</pre>
                    <span v-else>（无 examples.json）</span>
                  </dd>
                </div>
                <div class="repo-main__fact">
                  <dt>节点</dt>
                  <dd>
                    <span
                      v-for="node in versionDetail.nodes"
                      :key="`${node.id}-${node.type}`"
                      class="repo-main__chip"
                    >{{ node.id }}（{{ node.type }}）</span>
                  </dd>
                </div>
                <div class="repo-main__fact">
                  <dt>文件</dt>
                  <dd>
                    <span v-for="file in versionDetail.files" :key="file.path" class="repo-main__chip">
                      {{ file.path }} · {{ file.bytes }} B
                    </span>
                  </dd>
                </div>
              </dl>
            </section>

            <section v-if="compat" class="repo-main__section" aria-label="兼容检查">
              <h2 class="repo-main__section-title">兼容检查（当前工具契约）</h2>
              <p
                class="repo-main__compat"
                :class="compat.compatible ? 'repo-main__compat--ok' : 'repo-main__compat--bad'"
              >
                {{ compat.compatible ? '兼容：流程以当前工具契约重校验通过' : '不兼容：按当前契约存在以下问题' }}
              </p>
              <ul v-if="!compat.compatible" class="repo-main__issues">
                <li v-for="(issue, index) in compat.issues" :key="index">
                  <span class="repo-main__issue-code">{{ issue.code }}</span>
                  {{ issue.node_id ? `节点 ${issue.node_id}：` : '' }}{{ issue.reason }}
                </li>
              </ul>
            </section>

            <section v-if="download" class="repo-main__section" aria-label="下载">
              <h2 class="repo-main__section-title">下载（{{ download.files['SKILL.md'] !== undefined ? '含说明' : '无说明文件' }}）</h2>
              <p class="repo-main__hash-full">内容哈希：{{ download.content_hash }}</p>
              <div class="repo-main__files">
                <span v-for="(content, path) in download.files" :key="path" class="repo-main__chip">
                  {{ path }} · {{ content.length }} 字符
                </span>
              </div>
              <pre class="repo-main__code">{{ download.files['SKILL.md'] ?? '（无 SKILL.md）' }}</pre>
            </section>
          </template>
        </div>
      </div>
    </section>
  </div>
</template>

<style scoped>
.repo-page {
  height: 100vh;
  display: flex;
  overflow: hidden;
  background: var(--main-bg);
}
.repo-side {
  width: 300px;
  flex: none;
  display: flex;
  flex-direction: column;
  border-right: 1px solid var(--border);
  background: var(--panel-bg);
  min-height: 0;
}
.repo-side__header {
  display: flex;
  align-items: center;
  justify-content: space-between;
  padding: 16px 16px 8px;
}
.repo-side__nav {
  display: none;
}
.repo-side__title {
  font-size: 15px;
  font-weight: 600;
  color: var(--text);
}
.repo-side__count {
  font-size: 12px;
  color: var(--text-faint);
}
.repo-side__tools {
  padding: 0 12px 10px;
}
.repo-side__search {
  width: 100%;
  box-sizing: border-box;
  padding: 7px 10px;
  font-size: 13px;
  border: 1px solid var(--border);
  border-radius: 8px;
  background: var(--card-bg);
  color: var(--text);
}
.repo-side__search:focus {
  outline: none;
  border-color: var(--accent);
}
.repo-side__list {
  flex: 1;
  overflow-y: auto;
  padding: 0 8px 8px;
  min-height: 0;
}
.repo-side__item {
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
.repo-side__item:hover {
  background: var(--hover-bg);
}
.repo-side__item--active {
  background: var(--accent-bg);
}
.repo-side__item-row {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
}
.repo-side__item-name {
  font-size: 13px;
  color: var(--text);
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}
.repo-side__item--active .repo-side__item-name {
  color: var(--accent-strong);
}
.repo-side__badge {
  flex: none;
  font-size: 11px;
  padding: 1px 7px;
  border-radius: 999px;
  background: var(--success-bg);
  color: var(--success-text);
}
.repo-side__item-sub {
  margin-top: 3px;
}
.repo-side__author {
  font-size: 12px;
  color: var(--text-faint);
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}
.repo-side__time {
  flex: none;
  font-size: 12px;
  color: var(--text-faint);
}
.repo-side__empty,
.repo-side__error {
  padding: 24px 12px;
  font-size: 13px;
  color: var(--text-faint);
  text-align: center;
}
.repo-side__error {
  color: var(--danger);
}
.repo-main {
  flex: 1;
  min-width: 0;
  display: flex;
  flex-direction: column;
  overflow-y: auto;
}
.repo-main__placeholder {
  flex: 1;
  display: grid;
  place-items: center;
}
.repo-main__hint {
  font-size: 14px;
  color: var(--text-faint);
}
.repo-main__content {
  display: flex;
  flex-direction: column;
  gap: 14px;
  padding: 24px 28px 40px;
  max-width: 920px;
  width: 100%;
  box-sizing: border-box;
}
.repo-main__header {
  display: flex;
  align-items: baseline;
  gap: 12px;
  flex-wrap: wrap;
}
.repo-main__name {
  font-size: 20px;
  font-weight: 600;
  color: var(--text);
  margin: 0;
  /* 仓库技能名同样允许到 200 字符：限制宽度并允许任意位置折行。 */
  max-width: 100%;
  min-width: 0;
  overflow-wrap: anywhere;
}
.repo-main__meta {
  font-size: 13px;
  color: var(--text-secondary);
}
.repo-main__summary {
  margin: 0;
  font-size: 13px;
  color: var(--text);
  line-height: 1.6;
}
.repo-main__summary--empty {
  color: var(--text-faint);
}
.repo-main__body {
  display: flex;
  flex-direction: column;
  gap: 14px;
}
.repo-main__section {
  border: 1px solid var(--border);
  border-radius: 10px;
  padding: 14px 16px;
}
.repo-main__section-title {
  font-size: 14px;
  font-weight: 600;
  color: var(--text);
  margin: 0 0 10px;
}
.repo-main__versions {
  width: 100%;
  border-collapse: collapse;
  font-size: 13px;
}
.repo-main__versions th {
  text-align: left;
  font-weight: 500;
  color: var(--text-secondary);
  padding: 6px 8px;
  border-bottom: 1px solid var(--border);
  /* 窄屏靠 .ui-table-scroll 横向滚动；单元格不折行，避免表头/日期被压成竖排 */
  white-space: nowrap;
}
.repo-main__versions td {
  padding: 7px 8px;
  color: var(--text);
  border-bottom: 1px solid var(--divider);
  white-space: nowrap;
}
.repo-main__versions tbody tr {
  cursor: pointer;
}
.repo-main__versions tbody tr:hover {
  background: var(--panel-bg);
}
.repo-main__version--selected td {
  background: var(--accent-bg);
  color: var(--accent-strong);
}
.repo-main__version-label {
  white-space: nowrap;
}
.repo-main__recommend {
  margin-left: 6px;
  font-size: 11px;
  padding: 1px 7px;
  border-radius: 999px;
  background: var(--warn-badge-bg);
  color: var(--warn-badge-text);
}
.repo-main__status {
  font-size: 11px;
  padding: 1px 7px;
  border-radius: 999px;
  white-space: nowrap;
}
.repo-main__status--published {
  background: var(--success-bg);
  color: var(--success-text);
}
.repo-main__status--pending {
  background: var(--warn-badge-bg);
  color: var(--warn-badge-text);
}
.repo-main__status--draft {
  background: var(--hover-bg);
  color: var(--text-secondary);
}
.repo-main__status--deprecated {
  background: var(--danger-bg);
  color: var(--danger-text);
}
.repo-main__not-installable {
  font-size: 12px;
  color: var(--text-faint);
}
.repo-main__installed {
  padding: 5px 12px;
  font-size: 13px;
  border: 1px solid var(--success-border);
  border-radius: 8px;
  background: var(--success-bg);
  color: var(--success-text);
  cursor: default;
}
.repo-main__tip {
  margin: 8px 0 0;
  font-size: 12px;
  color: var(--text-faint);
}
.repo-main__action {
  padding: 5px 12px;
  font-size: 13px;
  border: 1px solid var(--border-strong);
  border-radius: 8px;
  background: var(--card-bg);
  color: var(--text);
  cursor: pointer;
}
.repo-main__action:hover:not(:disabled) {
  border-color: var(--accent);
  color: var(--accent);
}
.repo-main__action:disabled {
  border-color: var(--border);
  background: var(--hover-bg);
  color: var(--text-faint);
  cursor: not-allowed;
}
.repo-main__action--primary {
  border-color: var(--accent);
  background: var(--accent-solid);
  color: var(--text-on-accent);
}
.repo-main__action--primary:hover:not(:disabled) {
  border-color: var(--accent);
  background: var(--accent-solid-hover);
  color: var(--text-on-accent);
}
.repo-main__note {
  font-size: 12px;
  line-height: 1.5;
  margin: 0;
  word-break: break-all;
}
.repo-main__note--ok {
  color: var(--success);
}
.repo-main__note--error {
  color: var(--danger);
}
.repo-main__link {
  border: none;
  background: transparent;
  padding: 0;
  font-size: 12px;
  color: var(--accent);
  cursor: pointer;
  text-decoration: underline;
}
.repo-main__version-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 10px;
  flex-wrap: wrap;
}
.repo-main__version-heading {
  display: flex;
  align-items: baseline;
  gap: 10px;
  flex-wrap: wrap;
}
.repo-main__version-title {
  font-size: 15px;
  font-weight: 600;
  color: var(--text);
  margin: 0;
}
.repo-main__hash {
  font-size: 12px;
  color: var(--text-faint);
  font-family: ui-monospace, monospace;
}
.repo-main__version-actions {
  display: flex;
  gap: 8px;
  flex-wrap: wrap;
}
.repo-main__facts {
  margin: 0;
  display: flex;
  flex-direction: column;
  gap: 10px;
}
.repo-main__fact {
  display: grid;
  grid-template-columns: 84px 1fr;
  gap: 10px;
  align-items: start;
}
.repo-main__fact dt {
  font-size: 12px;
  color: var(--text-secondary);
  padding-top: 2px;
}
.repo-main__fact dd {
  margin: 0;
  display: flex;
  gap: 6px;
  flex-wrap: wrap;
  align-items: center;
}
.repo-main__chip {
  display: inline-flex;
  align-items: center;
  font-size: 12px;
  padding: 2px 9px;
  border: 1px solid var(--border);
  border-radius: 999px;
  color: var(--text);
  font-family: ui-monospace, monospace;
}
.repo-main__chip--required {
  border-color: var(--accent-border);
  background: var(--accent-bg);
  color: var(--accent-strong);
}
.repo-main__compat {
  margin: 0;
  font-size: 13px;
}
.repo-main__compat--ok {
  color: var(--success);
}
.repo-main__compat--bad {
  color: var(--danger);
}
.repo-main__issues {
  margin: 10px 0 0;
  padding-left: 18px;
  font-size: 12px;
  color: var(--text);
  line-height: 1.7;
}
.repo-main__issue-code {
  font-family: ui-monospace, monospace;
  color: var(--danger);
  margin-right: 4px;
}
.repo-main__hash-full {
  margin: 0 0 10px;
  font-size: 12px;
  color: var(--text-secondary);
  font-family: ui-monospace, monospace;
  word-break: break-all;
}
.repo-main__files {
  display: flex;
  gap: 6px;
  flex-wrap: wrap;
  margin-bottom: 10px;
}
.repo-main__code {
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
  width: 100%;
  box-sizing: border-box;
}

/* ---- <1024 主从页转"列表 / 详情"单栏（P10-06） ---- */
@media (max-width: 1023px) {
  .repo-side {
    width: 100%;
    border-right: none;
  }
  .repo-side--drawer {
    position: fixed;
    left: 56px;
    top: 0;
    bottom: 0;
    z-index: 26;
    width: min(320px, 84vw);
    box-shadow: var(--shadow-overlay);
  }
  .repo-page__backdrop {
    position: fixed;
    inset: 0;
    z-index: 24;
    background: rgba(0, 0, 0, 0.32);
  }
  .repo-main__mobile-bar {
    display: flex;
    align-items: center;
    padding: 6px 8px;
    border-bottom: 1px solid var(--border);
  }
  .repo-main__back {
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
  .repo-main__back svg {
    width: 16px;
    height: 16px;
  }
  .repo-main__back:hover {
    background: var(--hover-bg);
  }
  .repo-main__content {
    padding: 12px 14px 28px;
  }
}
@media (max-width: 767px) {
  .repo-side__item {
    min-height: var(--touch-target);
    padding: 10px;
  }
  .repo-side__search {
    min-height: 36px;
  }
  .repo-side--drawer {
    left: 0;
    width: min(300px, 86vw);
  }
  /* <768 导航让位内容：图标导航转抽屉，列表/详情占满整屏 */
  .repo-page :deep(.icon-nav) {
    position: fixed;
    left: 0;
    top: 0;
    bottom: 0;
    z-index: 28;
    transform: translateX(-100%);
    transition: transform 0.18s ease;
  }
  .repo-page--nav-open :deep(.icon-nav) {
    transform: none;
  }
  .repo-page__backdrop {
    z-index: 27;
  }
  .repo-side__nav {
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
  .repo-side__nav svg {
    width: 18px;
    height: 18px;
  }
  .repo-side__nav:hover {
    background: var(--hover-bg);
    color: var(--text);
  }
  .repo-side__header {
    padding: 8px 12px 6px;
  }
  .repo-main__mobile-bar {
    position: sticky;
    top: 0;
    z-index: 10;
    background: var(--main-bg);
  }
  .repo-main__back {
    min-height: var(--touch-target);
    padding: 8px 10px;
  }
  .repo-main__action,
  .repo-main__link,
  .repo-main__file-view {
    min-height: var(--touch-target);
  }
  .repo-main__content {
    padding: 10px 12px 32px;
  }
  .repo-main__section {
    padding: 12px;
  }
}
</style>
