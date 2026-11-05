<script setup lang="ts">
/**
 * P08-06 共享仓库基础管理页：技能与版本全量清单（含未发布与筛查标记）、
 * 版本校验（详情 + 说明/配置内容）、状态流转（发布/退回记原因/重新提交/
 * 废弃）与推荐指针（设置/清空）。多版本可同时发布，推荐是指针不是"最新"；
 * 状态机在服务端，非法流转 409 原样展示。
 */
import { onMounted, ref } from 'vue'
import { ApiError } from '@agent-platform/api-client'
import { api } from '../lib/api'

interface ScanFlag {
  path: string
  kind: string
  excerpt: string
}

interface VersionView {
  version_id: string
  version_no: number
  display_version?: string | null
  status: 'draft' | 'pending' | 'published' | 'deprecated'
  status_note?: string | null
  content_hash: string
  file_count: number
  total_bytes: number
  uploaded_by_name?: string | null
  scan_flags: ScanFlag[]
  created_at: string
}

interface SkillView {
  repository_skill_id: string
  name: string
  summary?: string | null
  created_by_name?: string | null
  recommended_version_id?: string | null
  created_at: string
  versions: VersionView[]
}

const skills = ref<SkillView[]>([])
const loading = ref(true)
const loadError = ref('')
const actionError = ref('')
const actionBusy = ref('')
// 退回/废弃的原因输入（内联小表单，提交才流转）
const noteFor = ref('')
const notingVersion = ref('')

const inspectVersion = ref<VersionView | null>(null)
const inspectSkillName = ref('')
const inspectFiles = ref<{ path: string; bytes: number }[]>([])
const inspectContent = ref('')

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
    const body = await api.get<{ skills: SkillView[] }>('/api/admin/repository/skills')
    skills.value = body.skills
  } catch (exc) {
    loadError.value = exc instanceof ApiError ? `${exc.status} ${exc.code}` : '加载失败'
  } finally {
    loading.value = false
  }
}

function lastNote(note?: string | null): string {
  if (!note) return '—'
  const lines = note.trim().split('\n')
  return lines[lines.length - 1]
}

function flagText(version: VersionView): string {
  return version.scan_flags.length
    ? `${version.scan_flags.length} 处待复核`
    : '—'
}

async function transition(version: VersionView, toStatus: string, note?: string) {
  actionError.value = ''
  actionBusy.value = version.version_id
  try {
    await api.post(`/api/admin/repository/versions/${version.version_id}/status`, {
      to_status: toStatus,
      ...(note !== undefined ? { note } : {}),
    })
    notingVersion.value = ''
    noteFor.value = ''
    await load()
  } catch (exc) {
    actionError.value = exc instanceof ApiError ? `${exc.status} ${exc.message}` : '操作失败'
  } finally {
    actionBusy.value = ''
  }
}

async function setRecommended(skill: SkillView, version: VersionView) {
  actionError.value = ''
  actionBusy.value = version.version_id
  try {
    await api.post(`/api/admin/repository/skills/${skill.repository_skill_id}/recommended`, {
      version_id: version.version_id,
    })
    await load()
  } catch (exc) {
    actionError.value = exc instanceof ApiError ? `${exc.status} ${exc.message}` : '操作失败'
  } finally {
    actionBusy.value = ''
  }
}

async function clearRecommended(skill: SkillView) {
  actionError.value = ''
  actionBusy.value = skill.repository_skill_id
  try {
    await api.delete(`/api/admin/repository/skills/${skill.repository_skill_id}/recommended`)
    await load()
  } catch (exc) {
    actionError.value = exc instanceof ApiError ? `${exc.status} ${exc.message}` : '操作失败'
  } finally {
    actionBusy.value = ''
  }
}

async function inspect(skill: SkillView, version: VersionView) {
  actionError.value = ''
  try {
    const detail = await api.get<VersionView & { files: { path: string; bytes: number }[] }>(
      `/api/admin/repository/versions/${version.version_id}`,
    )
    inspectVersion.value = version
    inspectSkillName.value = skill.name
    inspectFiles.value = detail.files
    inspectContent.value = ''
    const skillMd = detail.files.find((f) => f.path === 'SKILL.md')
    if (skillMd) {
      const body = await api.get<{ content: string }>(
        `/api/admin/repository/versions/${version.version_id}/files/SKILL.md`,
      )
      inspectContent.value = body.content
    }
  } catch (exc) {
    actionError.value = exc instanceof ApiError ? `${exc.status} ${exc.message}` : '读取失败'
  }
}

onMounted(load)
</script>

<template>
  <AppFrame app-name="Agent 平台管理台">
    <template #header-right>
      <RouterLink class="repo-back" :to="{ name: 'admin-home' }">← 返回</RouterLink>
    </template>
    <PageHeader
      title="共享仓库"
      description="版本校验、发布、废弃与推荐指针（P08-06）；多版本可同时发布，推荐是显式指针"
    />
    <p class="repo-toolbar">
      <AppButton :disabled="loading" @click="load">刷新</AppButton>
    </p>
    <p v-if="loading" class="repo-hint">加载中…</p>
    <p v-else-if="loadError" class="repo-error" role="alert">{{ loadError }}</p>
    <p v-else-if="actionError" class="repo-error" role="alert">{{ actionError }}</p>
    <p v-else-if="!skills.length" class="repo-hint">仓库暂无共享技能。</p>

    <section v-for="skill in skills" :key="skill.repository_skill_id" class="repo-card">
      <header class="repo-card__head">
        <h2 class="repo-card__title">
          {{ skill.name }}
          <span v-if="skill.recommended_version_id" class="repo-badge">有推荐版本</span>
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
      <table class="repo-table">
        <thead>
          <tr>
            <th>版本</th>
            <th>状态</th>
            <th>上传者</th>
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
            <td :class="{ 'repo-flag': v.scan_flags.length }">{{ flagText(v) }}</td>
            <td class="repo-note">{{ lastNote(v.status_note) }}</td>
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
                  @click="transition(v, v.status === 'pending' ? 'draft' : 'deprecated', noteFor.trim())"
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
                  @click="transition(v, 'published')"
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
                  @click="transition(v, 'pending', '管理员重新提交验证')"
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
            <td colspan="6" class="repo-inspect">
              <p class="repo-inspect__title">
                {{ inspectSkillName }} #{{ inspectVersion.version_no }} 校验视图 ·
                内容哈希 {{ inspectVersion.content_hash.slice(0, 12) }}… ·
                {{ inspectFiles.map((f) => `${f.path}(${f.bytes}B)`).join('、') }}
              </p>
              <ul v-if="inspectVersion.scan_flags.length" class="repo-inspect__flags">
                <li v-for="(flag, i) in inspectVersion.scan_flags" :key="i">
                  {{ flag.path }}：{{ flag.kind }}（{{ flag.excerpt }}）
                </li>
              </ul>
              <pre v-if="inspectContent" class="repo-inspect__content">{{ inspectContent }}</pre>
              <p class="repo-inspect__close">
                <AppButton variant="secondary" @click="inspectVersion = null">收起</AppButton>
              </p>
            </td>
          </tr>
        </tbody>
      </table>
    </section>
  </AppFrame>
</template>

<style scoped>
.repo-toolbar {
  margin: 0 0 14px;
}
.repo-back {
  font-size: 13px;
  color: #2563eb;
  text-decoration: none;
}
.repo-hint,
.repo-error {
  font-size: 13px;
  color: #6b7280;
}
.repo-error {
  color: #dc2626;
}
.repo-card {
  background: #ffffff;
  border: 1px solid #e5e7eb;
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
  color: #6b7280;
}
.repo-card__clear {
  margin-left: 10px;
}
.repo-badge {
  display: inline-block;
  margin-left: 6px;
  padding: 1px 8px;
  border-radius: 999px;
  background: #ecfdf5;
  color: #047857;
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
}
.repo-table th,
.repo-table td {
  text-align: left;
  padding: 8px 10px;
  border-bottom: 1px solid #f0f1f3;
  vertical-align: top;
}
.repo-table th {
  color: #6b7280;
  font-weight: 500;
}
.repo-table__ops {
  white-space: nowrap;
}
.repo-table__ops > * {
  margin-right: 6px;
}
.repo-dim {
  color: #6b7280;
}
.repo-flag {
  color: #b45309;
}
.repo-note {
  max-width: 260px;
  white-space: nowrap;
  overflow: hidden;
  text-overflow: ellipsis;
}
.repo-input {
  border: 1px solid #d1d5db;
  border-radius: 6px;
  padding: 4px 8px;
  font-size: 13px;
  width: 180px;
}
.repo-inspect {
  background: #f9fafb;
}
.repo-inspect__title {
  margin: 4px 0 6px;
  font-size: 13px;
  color: #374151;
}
.repo-inspect__flags {
  margin: 0 0 6px;
  padding-left: 18px;
  font-size: 13px;
  color: #b45309;
}
.repo-inspect__content {
  margin: 0 0 6px;
  padding: 10px;
  background: #ffffff;
  border: 1px solid #e5e7eb;
  border-radius: 6px;
  font-size: 12px;
  max-height: 240px;
  overflow: auto;
  white-space: pre-wrap;
}
.repo-inspect__close {
  margin: 0;
}
</style>
