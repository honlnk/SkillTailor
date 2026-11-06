<script setup lang="ts">
/**
 * P08-06 共享仓库基础管理页：技能与版本全量清单（含未发布与筛查标记）、
 * 状态流转（发布/退回记原因/重新提交/废弃）与推荐指针（设置/清空）。
 * P09-05 展示完善：校验待复核问题（筛查标记明细）、处理记录（逐条流转
 * 时间/目标状态/原因）、发布内容（文件清单逐个点开复核）、推荐版本
 * （解析到具体版本号）；操作结果定位具体技能 #版本。多版本可同时发布，
 * 推荐是指针不是"最新"；状态机在服务端，非法流转 409 原样展示。
 */
import { onMounted, ref } from 'vue'
import { ApiError } from '@agent-platform/api-client'
import type {
  AdminRepositorySkillView,
  AdminRepositoryVersionItem,
} from '@agent-platform/api-client'
import { adminApi } from '../lib/api'


const skills = ref<AdminRepositorySkillView[]>([])
const loading = ref(true)
const loadError = ref('')
const actionError = ref('')
const actionNote = ref('')
const actionBusy = ref('')
// 退回/废弃的原因输入（内联小表单，提交才流转）
const noteFor = ref('')
const notingVersion = ref('')

const inspectVersion = ref<AdminRepositoryVersionItem | null>(null)
const inspectSkillName = ref('')
const inspectFiles = ref<{ path: string; bytes: number }[]>([])
const inspectContent = ref('')
const inspectContentPath = ref('')

const statusLabels: Record<string, string> = {
  draft: '草稿',
  pending: '待验证',
  published: '已发布',
  deprecated: '已废弃',
}

async function load() {
  loading.value = true
  loadError.value = ''
  try {
    const body = await adminApi.listRepositorySkills()
    skills.value = body.skills
  } catch (exc) {
    loadError.value = exc instanceof ApiError ? `${exc.status} ${exc.code}` : '加载失败'
  } finally {
    loading.value = false
  }
}

function fmtTime(iso?: string | null): string {
  if (!iso) return '—'
  return iso.replace('T', ' ').slice(0, 19)
}

/** 最近一次流转：目标状态 + 原因（来自结构化处理记录，不自行解析原文） */
function lastTransition(version: AdminRepositoryVersionItem): string {
  const last = version.status_history[version.status_history.length - 1]
  if (!last) return '—'
  const label = last.to_status ? (statusLabels[last.to_status] || last.to_status) : ''
  return last.note ? `${label}：${last.note}` : label || '—'
}

/** 推荐版本定位（P09-05）：解析指针到具体版本号展示，不再是泛化徽标 */
function recommendedLabel(skill: AdminRepositorySkillView): string {
  if (!skill.recommended_version_id) return ''
  const v = skill.versions.find((x) => x.version_id === skill.recommended_version_id)
  if (!v) return '推荐版本不存在'
  return `推荐 #${v.version_no}${v.display_version ? `（${v.display_version}）` : ''}`
}

function flagText(version: AdminRepositoryVersionItem): string {
  return version.scan_flags.length
    ? `${version.scan_flags.length} 处待复核`
    : '—'
}

function versionLabel(version: AdminRepositoryVersionItem): string {
  return `#${version.version_no}${version.display_version ? `（${version.display_version}）` : ''}`
}

async function transition(
  skill: AdminRepositorySkillView,
  version: AdminRepositoryVersionItem,
  toStatus: AdminRepositoryVersionItem['status'],
  note?: string,
) {
  actionError.value = ''
  actionNote.value = ''
  actionBusy.value = version.version_id
  const doing: Record<string, string> = {
    published: `已发布 ${skill.name} ${versionLabel(version)}`,
    draft: `已退回 ${skill.name} ${versionLabel(version)}`,
    pending: `已重新提交验证 ${skill.name} ${versionLabel(version)}`,
    deprecated: `已废弃 ${skill.name} ${versionLabel(version)}`,
  }
  try {
    await adminApi.setRepositoryVersionStatus(version.version_id, {
      to_status: toStatus,
      ...(note !== undefined ? { note } : {}),
    })
    notingVersion.value = ''
    noteFor.value = ''
    actionNote.value = doing[toStatus] ?? `已流转 ${skill.name} ${versionLabel(version)}`
    await load()
  } catch (exc) {
    actionError.value = exc instanceof ApiError ? `${exc.status} ${exc.message}` : '操作失败'
  } finally {
    actionBusy.value = ''
  }
}

async function setRecommended(skill: AdminRepositorySkillView, version: AdminRepositoryVersionItem) {
  actionError.value = ''
  actionNote.value = ''
  actionBusy.value = version.version_id
  try {
    await adminApi.setRecommendedVersion(skill.repository_skill_id, version.version_id)
    actionNote.value = `推荐版本已设置：${skill.name} ${versionLabel(version)}`
    await load()
  } catch (exc) {
    actionError.value = exc instanceof ApiError ? `${exc.status} ${exc.message}` : '操作失败'
  } finally {
    actionBusy.value = ''
  }
}

async function clearRecommended(skill: AdminRepositorySkillView) {
  actionError.value = ''
  actionNote.value = ''
  actionBusy.value = skill.repository_skill_id
  try {
    await adminApi.clearRecommendedVersion(skill.repository_skill_id)
    actionNote.value = `推荐指针已清空：${skill.name}`
    await load()
  } catch (exc) {
    actionError.value = exc instanceof ApiError ? `${exc.status} ${exc.message}` : '操作失败'
  } finally {
    actionBusy.value = ''
  }
}

async function inspect(skill: AdminRepositorySkillView, version: AdminRepositoryVersionItem) {
  actionError.value = ''
  try {
    const detail = await adminApi.repositoryVersionDetail(version.version_id)
    inspectVersion.value = version
    inspectSkillName.value = skill.name
    inspectFiles.value = detail.files
    inspectContent.value = ''
    inspectContentPath.value = ''
    const skillMd = detail.files.find((f) => f.path === 'SKILL.md')
    if (skillMd) await loadInspectFile('SKILL.md')
  } catch (exc) {
    actionError.value = exc instanceof ApiError ? `${exc.status} ${exc.message}` : '读取失败'
  }
}

/** 发布内容复核（P09-05）：文件清单任一文件可点开查看（服务端白名单读取） */
async function loadInspectFile(path: string) {
  if (!inspectVersion.value) return
  actionError.value = ''
  try {
    const body = await adminApi.readRepositoryVersionFile(inspectVersion.value.version_id, path)
    inspectContentPath.value = path
    inspectContent.value = body.content
  } catch (exc) {
    actionError.value = exc instanceof ApiError ? `${exc.status} ${exc.message}` : '读取失败'
  }
}

onMounted(load)
</script>

<template>
  <div>
    <PageHeader
      title="共享技能"
      description="技能与版本全量清单（含未发布与筛查标记）；版本校验复核、处理记录、发布内容与推荐版本（P09-05）；多版本可同时发布，推荐是显式指针"
    />
    <p class="repo-toolbar">
      <AppButton :disabled="loading" @click="load">刷新</AppButton>
    </p>
    <p v-if="loading" class="repo-hint">加载中…</p>
    <p v-else-if="loadError" class="repo-error" role="alert">{{ loadError }}</p>
    <p v-else-if="actionError" class="repo-error" role="alert">{{ actionError }}</p>
    <p v-else-if="actionNote" class="repo-done" role="status">{{ actionNote }}</p>
    <EmptyState v-else-if="!skills.length" text="仓库暂无共享技能" />

    <section v-for="skill in skills" :key="skill.repository_skill_id" class="repo-card">
      <header class="repo-card__head">
        <h2 class="repo-card__title">
          {{ skill.name }}
          <span v-if="recommendedLabel(skill)" class="repo-badge">{{ recommendedLabel(skill) }}</span>
        </h2>
        <p class="repo-card__meta">
          作者：{{ skill.created_by_name || '—' }}
          <span v-if="skill.summary"> · {{ skill.summary }}</span>
          <AppButton
            v-if="skill.recommended_version_id"
            class="repo-card__clear"
            :disabled="actionBusy === skill.repository_skill_id"
            @click="clearRecommended(skill)"
          >
            清空推荐指针
          </AppButton>
        </p>
      </header>
      <div class="ui-table-scroll">
      <table class="repo-table">
        <thead>
          <tr>
            <th>版本</th>
            <th>状态</th>
            <th>上传者</th>
            <th>上传时间</th>
            <th>筛查标记</th>
            <th>最近流转</th>
            <th class="repo-table__ops">操作</th>
          </tr>
        </thead>
        <tbody>
          <tr v-for="v in skill.versions" :key="v.version_id">
            <td>
              #{{ v.version_no }}
              <span v-if="v.display_version" class="repo-dim">（{{ v.display_version }}）</span>
              <span
                v-if="skill.recommended_version_id === v.version_id"
                class="repo-badge repo-badge--inline"
                >推荐</span
              >
            </td>
            <td>
              <StatusTag :status="v.status" />
              <span class="repo-dim">{{ statusLabels[v.status] || v.status }}</span>
            </td>
            <td>{{ v.uploaded_by_name || '—' }}</td>
            <td class="repo-dim">{{ fmtTime(v.created_at) }}</td>
            <td :class="{ 'repo-flag': v.scan_flags.length }">{{ flagText(v) }}</td>
            <td class="repo-note">{{ lastTransition(v) }}</td>
            <td class="repo-table__ops">
              <template v-if="notingVersion === v.version_id">
                <input
                  v-model="noteFor"
                  class="repo-input"
                  placeholder="原因（必填）"
                  :data-test="`note-${v.version_id}`"
                />
                <AppButton
                  :disabled="actionBusy === v.version_id || !noteFor.trim()"
                  @click="transition(skill, v, v.status === 'pending' ? 'draft' : 'deprecated', noteFor.trim())"
                >
                  确认{{ v.status === 'pending' ? '退回' : '废弃' }}
                </AppButton>
                <AppButton variant="secondary" @click="notingVersion = ''; noteFor = ''">
                  取消
                </AppButton>
              </template>
              <template v-else>
                <AppButton
                  v-if="v.status === 'pending'"
                  :disabled="actionBusy === v.version_id"
                  @click="transition(skill, v, 'published')"
                >
                  发布
                </AppButton>
                <AppButton
                  v-if="v.status === 'pending'"
                  variant="secondary"
                  @click="notingVersion = v.version_id; noteFor = ''"
                >
                  退回
                </AppButton>
                <AppButton
                  v-if="v.status === 'draft'"
                  variant="secondary"
                  :disabled="actionBusy === v.version_id"
                  @click="transition(skill, v, 'pending', '管理员重新提交验证')"
                >
                  重新提交验证
                </AppButton>
                <AppButton
                  v-if="v.status === 'published'"
                  variant="secondary"
                  @click="notingVersion = v.version_id; noteFor = ''"
                >
                  废弃
                </AppButton>
                <AppButton
                  v-if="v.status === 'published' && skill.recommended_version_id !== v.version_id"
                  variant="secondary"
                  :disabled="actionBusy === v.version_id"
                  @click="setRecommended(skill, v)"
                >
                  设为推荐
                </AppButton>
                <AppButton variant="secondary" @click="inspect(skill, v)">校验查看</AppButton>
              </template>
            </td>
          </tr>
          <tr v-if="inspectVersion && skill.versions.some((v) => v.version_id === inspectVersion?.version_id)">
            <td colspan="7" class="repo-inspect">
              <p class="repo-inspect__title">
                {{ inspectSkillName }} {{ versionLabel(inspectVersion) }} 校验视图（发布内容复核）
              </p>
              <p class="repo-inspect__meta">
                上传 {{ fmtTime(inspectVersion.created_at) }} · 上传者
                {{ inspectVersion.uploaded_by_name || '—' }} · 内容哈希
                {{ inspectVersion.content_hash.slice(0, 12) }}… · 协议
                {{ inspectVersion.protocol_version }} · 流程 {{ inspectVersion.workflow_id }} ·
                {{ inspectVersion.file_count }} 个文件 / {{ inspectVersion.total_bytes }} 字节
              </p>
              <div class="repo-inspect__block">
                <h3 class="repo-inspect__heading">处理记录（逐次流转）</h3>
                <EmptyState
                  v-if="!inspectVersion.status_history.length"
                  text="尚无流转记录"
                  hint="版本插入即待验证，之后的每次流转都记录时间与原因"
                />
                <ol v-else class="repo-inspect__history">
                  <li v-for="(h, i) in inspectVersion.status_history" :key="i">
                    {{ h.at || '—' }} · {{ h.to_status ? (statusLabels[h.to_status] || h.to_status) : '—' }}
                    <span v-if="h.note">——{{ h.note }}</span>
                  </li>
                </ol>
              </div>
              <div class="repo-inspect__block">
                <h3 class="repo-inspect__heading">
                  校验待复核问题（疑似业务数据 · 不阻断发布，发布前需人工确认）
                </h3>
                <p v-if="!inspectVersion.scan_flags.length" class="repo-dim">
                  无待复核标记（凭据类疑似内容已在上传时阻断，不会进入仓库）
                </p>
                <ul v-else class="repo-inspect__flags">
                  <li v-for="(flag, i) in inspectVersion.scan_flags" :key="i">
                    {{ flag.path }}：{{ flag.kind }}（摘录已掩码：{{ flag.excerpt }}）
                  </li>
                </ul>
              </div>
              <div class="repo-inspect__block">
                <h3 class="repo-inspect__heading">发布内容（点击文件查看全文）</h3>
                <p class="repo-inspect__files">
                  <AppButton
                    v-for="f in inspectFiles"
                    :key="f.path"
                    variant="secondary"
                    class="repo-inspect__file"
                    :class="{ 'repo-inspect__file--active': inspectContentPath === f.path }"
                    @click="loadInspectFile(f.path)"
                  >
                    {{ f.path }}（{{ f.bytes }}B）
                  </AppButton>
                </p>
                <pre v-if="inspectContent" class="repo-inspect__content">{{ inspectContent }}</pre>
              </div>
              <p class="repo-inspect__close">
                <AppButton variant="secondary" @click="inspectVersion = null">收起</AppButton>
              </p>
            </td>
          </tr>
        </tbody>
      </table>
      </div>
    </section>
  </div>
</template>

<style scoped>
.repo-toolbar {
  margin: 0 0 14px;
}
.repo-hint,
.repo-error {
  font-size: 13px;
  color: var(--text-secondary);
}
.repo-error {
  color: var(--danger);
}
.repo-done {
  font-size: 13px;
  color: var(--success-text);
}
.repo-card {
  background: var(--card-bg);
  border: 1px solid var(--border);
  border-radius: 10px;
  padding: 16px 18px;
  margin-bottom: 16px;
}
.repo-card__head {
  display: flex;
  flex-direction: column;
  gap: 4px;
  margin-bottom: 10px;
}
.repo-card__title {
  margin: 0;
  font-size: 15px;
}
.repo-card__meta {
  margin: 0;
  font-size: 13px;
  color: var(--text-secondary);
}
.repo-card__clear {
  margin-left: 10px;
}
.repo-badge {
  display: inline-block;
  margin-left: 6px;
  padding: 1px 8px;
  border-radius: 999px;
  background: var(--success-bg);
  color: var(--success-text);
  font-size: 12px;
  font-weight: 500;
}
.repo-badge--inline {
  margin-left: 6px;
}
.repo-table {
  width: 100%;
  border-collapse: collapse;
  font-size: 13px;
  min-width: 860px; /* 操作列多：窄屏局部横滚 */
}
.repo-table th,
.repo-table td {
  text-align: left;
  padding: 8px 10px;
  border-bottom: 1px solid var(--divider);
  vertical-align: top;
  /* 窄屏靠 .ui-table-scroll 横向滚动；单元格不折行，避免状态/时间被压成多行 */
  white-space: nowrap;
}
.repo-table th {
  color: var(--text-secondary);
  font-weight: 500;
  white-space: nowrap; /* 窄屏靠 .ui-table-scroll 横向滚动，表头不折成竖排 */
}
.repo-table__ops {
  white-space: nowrap;
}
.repo-table__ops > * {
  margin-right: 6px;
}
.repo-dim {
  color: var(--text-secondary);
}
.repo-flag {
  color: var(--warn-badge-text);
}
.repo-note {
  max-width: 260px;
  white-space: nowrap;
  overflow: hidden;
  text-overflow: ellipsis;
}
.repo-input {
  border: 1px solid var(--border-strong);
  border-radius: 6px;
  padding: 4px 8px;
  font-size: 13px;
  width: 180px;
}
.repo-inspect {
  background: var(--panel-bg);
}
.repo-inspect__title {
  margin: 4px 0 6px;
  font-size: 13px;
  color: var(--text);
}
.repo-inspect__meta {
  margin: 0 0 8px;
  font-size: 12px;
  color: var(--text-secondary);
}
.repo-inspect__block {
  margin: 0 0 10px;
}
.repo-inspect__heading {
  margin: 0 0 4px;
  font-size: 13px;
  color: var(--text);
}
.repo-inspect__history {
  margin: 0;
  padding-left: 18px;
  font-size: 13px;
  color: var(--text);
}
.repo-inspect__files {
  margin: 0 0 6px;
  display: flex;
  flex-wrap: wrap;
  gap: 6px;
}
.repo-inspect__file--active {
  border-color: var(--accent);
  color: var(--accent);
}
.repo-inspect__flags {
  margin: 0 0 6px;
  padding-left: 18px;
  font-size: 13px;
  color: var(--warn-badge-text);
}
.repo-inspect__content {
  margin: 0 0 6px;
  padding: 10px;
  background: var(--card-bg);
  border: 1px solid var(--border);
  border-radius: 6px;
  font-size: 12px;
  max-height: 240px;
  overflow: auto;
  white-space: pre-wrap;
}
.repo-inspect__close {
  margin: 0;
}

/* ---- <1024 管理台窄屏（P10-06）：卡片内边距收紧、检查块可横滚 ---- */
@media (max-width: 1023px) {
  .repo-card {
    padding: 14px 12px;
  }
  .repo-card__head {
    flex-wrap: wrap;
    gap: 8px;
  }
  .repo-input {
    width: 140px;
  }
  .repo-inspect__content {
    max-height: 200px;
  }
}
@media (max-width: 767px) {
  .repo-card__head {
    align-items: flex-start;
  }
  .repo-input {
    width: 100%;
    min-height: var(--touch-target);
  }
  .repo-inspect__history,
  .repo-inspect__flags {
    font-size: 12.5px;
  }
}
</style>
