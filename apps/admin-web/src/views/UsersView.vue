<script setup lang="ts">
/**
 * P09-06 用户维护操作：新建普通用户（口令缺省一次性生成）、授权范围维护
 * （整体替换）、启停（停用撤销全部会话，不能停用自己）、凭据重置（可选
 * 指定口令，否则一次性生成；重置后首登必改密）与关联用量（跳到用量页并
 * 预置用户筛选）。不提供管理员增删或角色编辑（计划边界）。
 * 列表/筛选为 P09-01 既有能力。
 */
import { computed, onMounted, ref } from 'vue'
import { useRouter } from 'vue-router'
import { ApiError } from '@agent-platform/api-client'
import type { AdminUserView } from '@agent-platform/api-client'
import { adminApi } from '../lib/api'
import { useSessionStore } from '../stores/session'

const session = useSessionStore()
const router = useRouter()

const users = ref<AdminUserView[]>([])
const loading = ref(true)
const loadError = ref('')
const actionError = ref('')
const actionNote = ref('')
const busy = ref('')
// 一次性口令展示（新建/重置生成路径）：仅此一次，不落任何存储
const oneTimePassword = ref('')
const oneTimeFor = ref('')

const keyword = ref('')
const statusFilter = ref<'all' | 'active' | 'disabled'>('all')

// 新建用户表单（role 固定普通用户——不增加管理员增删/角色编辑）
const showCreate = ref(false)
const createForm = ref({ username: '', display_name: '', password: '', scopeText: '' })
const creating = ref(false)

// 行内授权范围编辑
const scopeEditing = ref('')
const scopeText = ref('')

// 行内凭据重置（留空 = 生成一次性口令）
const resetEditing = ref('')
const resetPassword = ref('')

const me = computed(() => session.user)

const filtered = computed(() => {
  const kw = keyword.value.trim().toLowerCase()
  return users.value.filter((u) => {
    if (statusFilter.value !== 'all' && u.status !== statusFilter.value) return false
    if (!kw) return true
    return (
      u.username.toLowerCase().includes(kw)
      || (u.display_name ?? '').toLowerCase().includes(kw)
    )
  })
})

const statusLabels: Record<string, string> = { active: '正常', disabled: '已停用' }

/** 「1, 3, 5」/「1、3」/「1 3」→ 去重排序数字组；非法输入返回 null */
function parseScope(text: string): number[] | null {
  const t = text.trim()
  if (!t) return []
  const parts = t.split(/[,，、\s]+/)
  const ids: number[] = []
  for (const p of parts) {
    if (!/^\d+$/.test(p)) return null
    ids.push(Number(p))
  }
  return [...new Set(ids)].sort((a, b) => a - b)
}

function errText(exc: unknown, fallback: string): string {
  return exc instanceof ApiError ? `${exc.status} ${exc.message}` : fallback
}

async function load() {
  loading.value = true
  loadError.value = ''
  try {
    users.value = await adminApi.listUsers()
  } catch (exc) {
    loadError.value = exc instanceof ApiError ? `${exc.status} ${exc.code}` : '加载失败'
  } finally {
    loading.value = false
  }
}

async function createUser() {
  actionError.value = ''
  actionNote.value = ''
  const username = createForm.value.username.trim()
  if (!username) {
    actionError.value = '用户名不能为空'
    return
  }
  const customerIds = parseScope(createForm.value.scopeText)
  if (customerIds === null) {
    actionError.value = '授权范围只能是逗号/空格分隔的非负整数'
    return
  }
  creating.value = true
  try {
    const body = await adminApi.createUser({
      username,
      password: createForm.value.password || null,
      display_name: createForm.value.display_name.trim() || null,
      role: 'user',
      customer_ids: customerIds,
    })
    actionNote.value = `已创建 ${body.user.username}（首登须改密）`
    if (body.initial_password) {
      oneTimePassword.value = body.initial_password
      oneTimeFor.value = body.user.username
    }
    showCreate.value = false
    createForm.value = { username: '', display_name: '', password: '', scopeText: '' }
    await load()
  } catch (exc) {
    actionError.value = errText(exc, '创建失败')
  } finally {
    creating.value = false
  }
}

function startScopeEdit(u: AdminUserView) {
  actionError.value = ''
  actionNote.value = ''
  resetEditing.value = ''
  scopeEditing.value = u.user_id
  scopeText.value = u.customer_ids.join('、')
}

async function saveScope(u: AdminUserView) {
  const customerIds = parseScope(scopeText.value)
  if (customerIds === null) {
    actionError.value = '授权范围只能是逗号/空格分隔的非负整数'
    return
  }
  busy.value = u.user_id
  try {
    const updated = await adminApi.replaceUserScopes(u.user_id, customerIds)
    actionNote.value = `授权范围已更新：${updated.username} → ${
      updated.customer_ids.length ? updated.customer_ids.join('、') : '（空）'}`
    scopeEditing.value = ''
    await load()
  } catch (exc) {
    actionError.value = errText(exc, '保存失败')
  } finally {
    busy.value = ''
  }
}

async function toggleStatus(u: AdminUserView) {
  actionError.value = ''
  actionNote.value = ''
  busy.value = u.user_id
  try {
    const to = u.status === 'active' ? 'disabled' : 'active'
    const body = await adminApi.setUserStatus(u.user_id, to)
    actionNote.value = to === 'disabled'
      ? `已停用 ${body.user.username}（撤销会话 ${body.revoked_sessions} 个）`
      : `已启用 ${body.user.username}`
    await load()
  } catch (exc) {
    actionError.value = errText(exc, '操作失败')
  } finally {
    busy.value = ''
  }
}

function startReset(u: AdminUserView) {
  actionError.value = ''
  actionNote.value = ''
  scopeEditing.value = ''
  resetEditing.value = u.user_id
  resetPassword.value = ''
}

async function submitReset(u: AdminUserView) {
  busy.value = u.user_id
  try {
    const body = await adminApi.resetUserPassword(
      u.user_id, resetPassword.value ? { password: resetPassword.value } : {})
    actionNote.value = `凭据已重置：${u.username}（会话全部撤销，首登须改密）`
    if (body.initial_password) {
      oneTimePassword.value = body.initial_password
      oneTimeFor.value = u.username
    }
    resetEditing.value = ''
    resetPassword.value = ''
    await load()
  } catch (exc) {
    actionError.value = errText(exc, '重置失败')
  } finally {
    busy.value = ''
  }
}

function viewUsage(u: AdminUserView) {
  void router.push({ path: '/usage', query: { user_id: u.user_id } })
}

onMounted(load)
</script>

<template>
  <PageHeader
    title="用户管理"
    description="账号维护：新建/授权范围/启停/凭据重置/关联用量（P09-06）；不提供管理员增删、角色编辑或用户私有工作流代编辑"
  />
  <div class="users-toolbar">
    <label class="users-filter">
      <span>搜索</span>
      <input
        v-model="keyword"
        class="users-input"
        placeholder="用户名 / 显示名"
        data-test="users-keyword"
      />
    </label>
    <label class="users-filter">
      <span>状态</span>
      <select v-model="statusFilter" class="users-input" data-test="users-status">
        <option value="all">全部</option>
        <option value="active">正常</option>
        <option value="disabled">已停用</option>
      </select>
    </label>
    <AppButton :disabled="loading" @click="load">刷新</AppButton>
    <AppButton data-test="users-create-toggle" @click="showCreate = !showCreate">
      {{ showCreate ? '收起新建' : '新建用户' }}
    </AppButton>
  </div>

  <section v-if="showCreate" class="users-card" data-test="users-create-form">
    <h2 class="users-card__title">新建普通用户</h2>
    <p class="users-form">
      <label class="users-filter">
        <span>用户名 *</span>
        <input v-model="createForm.username" class="users-input" data-test="users-create-username" placeholder="2~64 位字母数字开头，可含 _ . -" />
      </label>
      <label class="users-filter">
        <span>显示名</span>
        <input v-model="createForm.display_name" class="users-input" data-test="users-create-display" placeholder="可选" />
      </label>
      <label class="users-filter">
        <span>初始口令</span>
        <input v-model="createForm.password" class="users-input" data-test="users-create-password" placeholder="留空 = 一次性生成（≥12 位）" type="password" autocomplete="new-password" />
      </label>
      <label class="users-filter">
        <span>授权范围</span>
        <input v-model="createForm.scopeText" class="users-input" data-test="users-create-scope" placeholder="客户 id 列表，如 1001、1003；留空 = 无" />
      </label>
      <AppButton :disabled="creating" data-test="users-create-submit" @click="createUser">
        {{ creating ? '创建中…' : '创建' }}
      </AppButton>
    </p>
    <p class="users-hint">角色固定为普通用户；两条口令路径首登都必须改密。</p>
  </section>

  <p v-if="oneTimePassword" class="users-onetime" data-test="users-onetime">
    {{ oneTimeFor }} 的一次性口令：<code>{{ oneTimePassword }}</code>
    ——仅此一次展示，请立即转交本人。
    <AppButton variant="secondary" @click="oneTimePassword = ''">我已保存，关闭</AppButton>
  </p>
  <p v-if="loading" class="users-hint">加载中…</p>
  <template v-else>
    <p v-if="loadError" class="users-error" role="alert" data-test="users-error">{{ loadError }}</p>
    <p v-else-if="actionError" class="users-error" role="alert" data-test="users-action-error">{{ actionError }}</p>
    <p v-else-if="actionNote" class="users-done" role="status" data-test="users-action-note">{{ actionNote }}</p>
    <EmptyState
      v-if="!filtered.length"
      text="没有符合条件的用户"
      :hint="users.length ? '换个关键词或状态试试。' : '尚无用户。'"
    />
    <div v-else class="ui-table-scroll">
    <table class="users-table" data-test="users-table">
    <thead>
      <tr>
        <th>用户名</th>
        <th>显示名</th>
        <th>角色</th>
        <th>状态</th>
        <th>授权范围</th>
        <th>首登重置</th>
        <th class="users-ops">操作</th>
      </tr>
    </thead>
    <tbody>
      <tr v-for="u in filtered" :key="u.user_id" :data-test="`user-row-${u.username}`">
        <td>
          {{ u.username }}
          <span v-if="me?.user_id === u.user_id" class="users-self">（我）</span>
        </td>
        <td>{{ u.display_name ?? '—' }}</td>
        <td>{{ u.role === 'admin' ? '管理员' : '普通用户' }}</td>
        <td>
          <StatusTag :status="u.status === 'active' ? 'succeeded' : 'failed'" />
          {{ statusLabels[u.status] ?? u.status }}
        </td>
        <td>
          <template v-if="scopeEditing === u.user_id">
            <input v-model="scopeText" class="users-input users-input--wide" :data-test="`scope-input-${u.username}`" placeholder="客户 id 列表，如 1001、1003" />
            <AppButton :disabled="busy === u.user_id" @click="saveScope(u)">保存</AppButton>
            <AppButton variant="secondary" @click="scopeEditing = ''">取消</AppButton>
          </template>
          <template v-else>
            {{ u.customer_ids.length ? u.customer_ids.join('、') : '—' }}
          </template>
        </td>
        <td>{{ u.must_reset_password ? '待重置' : '—' }}</td>
        <td class="users-ops">
          <template v-if="resetEditing === u.user_id">
            <input
              v-model="resetPassword"
              class="users-input"
              :data-test="`reset-input-${u.username}`"
              placeholder="留空 = 一次性生成（≥12 位）"
              type="password"
              autocomplete="new-password"
            />
            <AppButton :disabled="busy === u.user_id" :data-test="`reset-confirm-${u.username}`" @click="submitReset(u)">
              确认重置
            </AppButton>
            <AppButton variant="secondary" @click="resetEditing = ''">取消</AppButton>
          </template>
          <template v-else>
            <AppButton variant="secondary" @click="startScopeEdit(u)">修改范围</AppButton>
            <AppButton
              v-if="u.status === 'active'"
              variant="secondary"
              :disabled="busy === u.user_id || me?.user_id === u.user_id"
              :title="me?.user_id === u.user_id ? '不能停用自己' : undefined"
              :data-test="`disable-${u.username}`"
              @click="toggleStatus(u)"
            >
              停用
            </AppButton>
            <AppButton
              v-else
              variant="secondary"
              :disabled="busy === u.user_id"
              :data-test="`enable-${u.username}`"
              @click="toggleStatus(u)"
            >
              启用
            </AppButton>
            <AppButton variant="secondary" :data-test="`reset-${u.username}`" @click="startReset(u)">
              重置凭据
            </AppButton>
            <AppButton variant="secondary" :data-test="`usage-${u.username}`" @click="viewUsage(u)">
              查看用量
            </AppButton>
          </template>
        </td>
      </tr>
    </tbody>
  </table>
  </div>
  </template>
</template>

<style scoped>
.users-toolbar {
  display: flex;
  align-items: flex-end;
  gap: 14px;
  margin: 0 0 16px;
}
.users-filter {
  display: flex;
  flex-direction: column;
  gap: 4px;
  font-size: 13px;
  color: var(--text-secondary);
}
.users-input {
  border: 1px solid var(--border-strong);
  border-radius: 6px;
  padding: 5px 9px;
  font-size: 13px;
  width: 200px;
  background: var(--card-bg);
}
.users-input--wide {
  width: 240px;
}
.users-card {
  background: var(--card-bg);
  border: 1px solid var(--border);
  border-radius: 10px;
  padding: 14px 18px;
  margin-bottom: 16px;
}
.users-card__title {
  margin: 0 0 10px;
  font-size: 15px;
}
.users-form {
  display: flex;
  align-items: flex-end;
  flex-wrap: wrap;
  gap: 14px;
  margin: 0 0 8px;
}
.users-hint {
  font-size: 13px;
  color: var(--text-secondary);
}
.users-error {
  font-size: 13px;
  color: var(--danger);
}
.users-done {
  font-size: 13px;
  color: var(--success-text);
}
.users-onetime {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 8px;
  font-size: 13px;
  color: var(--notice-text);
  background: var(--warn-badge-bg);
  border: 1px solid var(--notice-border);
  border-radius: 8px;
  padding: 10px 14px;
  margin: 0 0 12px;
}
.users-onetime code {
  font-size: 14px;
  font-weight: 600;
  color: var(--warn-badge-text);
  user-select: all;
}
.users-self {
  color: var(--text-secondary);
  font-size: 12px;
}
.users-table {
  width: 100%;
  border-collapse: collapse;
  font-size: 13px;
  background: var(--card-bg);
  border: 1px solid var(--border);
  border-radius: 10px;
  min-width: 860px; /* 操作列多：窄屏局部横滚，操作按钮不竖排压扁 */
}
.users-table th,
.users-table td {
  text-align: left;
  padding: 9px 12px;
  border-bottom: 1px solid var(--divider);
  vertical-align: top;
  /* 窄屏靠 .ui-table-scroll 横向滚动；单元格不折行，避免状态/用量被压成多行 */
  white-space: nowrap;
}
.users-table th {
  color: var(--text-secondary);
  font-weight: 500;
  white-space: nowrap; /* 窄屏靠 .ui-table-scroll 横向滚动，表头不折成竖排 */
}
.users-ops {
  white-space: nowrap;
}
.users-ops > * {
  margin-right: 6px;
}

/* ---- <1024 管理台窄屏（P10-06）：工具栏换行、表单控件铺满 ---- */
@media (max-width: 1023px) {
  .users-toolbar {
    flex-wrap: wrap;
    gap: 10px;
  }
  .users-input {
    width: 160px;
  }
  .users-input--wide {
    width: 200px;
  }
}
@media (max-width: 767px) {
  .users-toolbar {
    align-items: stretch;
  }
  .users-filter,
  .users-input {
    width: 100%;
  }
  .users-form {
    flex-direction: column;
    align-items: stretch;
    gap: 8px;
  }
  .users-input {
    min-height: var(--touch-target);
  }
  .users-card {
    padding: 12px 12px;
  }
}
</style>
