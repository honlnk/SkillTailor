<script setup lang="ts">
/**
 * 分类列表（240px）：按导航入口切换内容。对话入口 = 会话列表（标题、
 * 待回答标记、活动状态）；其余入口展示占位说明，不伪造数据。
 */
import { computed, onMounted, ref } from 'vue'
import type { ConversationListItem } from '@agent-platform/api-client'
import { api } from '../../lib/api'
import { useChatStore } from '../../stores/chat'

const chat = useChatStore()
const creating = ref(false)
const health = ref<'checking' | 'ok' | 'down'>('checking')

onMounted(async () => {
  try {
    const response = await api.get<{ status: string }>('/api/health/live')
    health.value = response.status === 'ok' ? 'ok' : 'down'
  } catch {
    health.value = 'down'
  }
})

const items = computed(() => chat.conversations)

function titleText(item: ConversationListItem): string {
  return item.title || '新对话'
}

function timeText(iso: string | null): string {
  if (!iso) return ''
  const date = new Date(iso.endsWith('Z') || iso.includes('+') ? iso : `${iso}Z`)
  if (Number.isNaN(date.getTime())) return ''
  const now = new Date()
  const sameDay = date.toDateString() === now.toDateString()
  if (sameDay) {
    return date.toLocaleTimeString('zh-CN', { hour: '2-digit', minute: '2-digit' })
  }
  return date.toLocaleDateString('zh-CN', { month: 'numeric', day: 'numeric' })
}

function statusText(item: ConversationListItem): string | null {
  const run = item.active_run
  if (!run) return null
  if (run.status === 'waiting_user') return '等待你回答'
  if (run.status === 'running') return '执行中'
  if (run.status === 'queued') return '等待执行'
  return null
}

async function onNew(): Promise<void> {
  if (creating.value) return
  creating.value = true
  try {
    await chat.newConversation()
  } finally {
    creating.value = false
  }
}
</script>

<template>
  <aside class="category" aria-label="分类列表">
    <template v-if="chat.nav === 'chat'">
      <header class="category__header">
        <span class="category__title">对话</span>
        <button
          type="button"
          class="category__new"
          title="新建对话"
          aria-label="新建对话"
          :disabled="creating"
          @click="onNew"
        >
          <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" aria-hidden="true">
            <path d="M12 5v14M5 12h14" />
          </svg>
        </button>
      </header>
      <div class="category__list" role="list">
        <button
          v-for="item in items"
          :key="item.conversation_id"
          type="button"
          role="listitem"
          class="category__item"
          :class="{ 'category__item--active': chat.activeId === item.conversation_id }"
          @click="chat.selectConversation(item.conversation_id)"
        >
          <div class="category__item-row">
            <span class="category__item-title">{{ titleText(item) }}</span>
            <span v-if="item.pending_question_count > 0" class="category__badge">待回答</span>
          </div>
          <div class="category__item-row category__item-sub">
            <span v-if="statusText(item)" class="category__status">{{ statusText(item) }}</span>
            <span class="category__time">{{ timeText(item.updated_at) }}</span>
          </div>
        </button>
        <p v-if="chat.conversationsLoaded && items.length === 0 && !chat.conversationsError" class="category__empty">
          还没有对话，点击上方新建
        </p>
        <p v-if="chat.conversationsError" class="category__error">{{ chat.conversationsError }}</p>
      </div>
      <footer class="category__footer">
        <span class="category__dot" :class="`category__dot--${health}`" aria-hidden="true"></span>
        <span class="category__env">{{ health === 'ok' ? '演示环境 · 服务正常' : health === 'checking' ? '演示环境 · 连接中' : '演示环境 · 服务不可用' }}</span>
      </footer>
    </template>

    <template v-else>
      <header class="category__header">
        <span class="category__title">{{ chat.nav === 'skills' ? '我的技能' : chat.nav === 'repository' ? '技能仓库' : '运行记录' }}</span>
      </header>
      <div class="category__list category__list--placeholder">
        <p class="category__empty">
          {{ chat.nav === 'skills' ? '个人技能与已安装版本将在技能阶段提供。' : chat.nav === 'repository' ? '共享技能仓库将在技能阶段提供。' : '运行历史与待回答问题将在运行记录阶段提供。' }}
        </p>
      </div>
    </template>
  </aside>
</template>

<style scoped>
.category {
  width: 240px;
  flex: none;
  display: flex;
  flex-direction: column;
  background: #1f1f1f;
  color: #d4d4d4;
  min-height: 0;
}
.category__header {
  display: flex;
  align-items: center;
  justify-content: space-between;
  padding: 14px 14px 10px;
  flex: none;
}
.category__title {
  font-size: 13px;
  font-weight: 600;
  color: #a3a3a3;
  letter-spacing: 0.02em;
}
.category__new {
  width: 26px;
  height: 26px;
  display: grid;
  place-items: center;
  border: none;
  border-radius: 7px;
  background: transparent;
  color: #d4d4d4;
  cursor: pointer;
}
.category__new svg {
  width: 15px;
  height: 15px;
}
.category__new:hover {
  background: #2e2e2e;
  color: #ffffff;
}
.category__list {
  flex: 1;
  overflow-y: auto;
  padding: 0 8px 8px;
  min-height: 0;
}
.category__list--placeholder {
  display: flex;
  align-items: flex-start;
}
.category__item {
  display: block;
  width: 100%;
  text-align: left;
  border: none;
  border-radius: 8px;
  background: transparent;
  padding: 8px 10px;
  cursor: pointer;
  color: inherit;
}
.category__item:hover {
  background: #2a2a2a;
}
.category__item--active {
  background: #2e2e2e;
}
.category__item-row {
  display: flex;
  align-items: center;
  gap: 6px;
  justify-content: space-between;
}
.category__item-title {
  font-size: 13px;
  color: #f5f5f5;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
  flex: 1;
}
.category__item-sub {
  margin-top: 2px;
  min-height: 16px;
}
.category__status {
  font-size: 12px;
  color: #d97706;
}
.category__badge {
  flex: none;
  font-size: 11px;
  line-height: 1;
  padding: 3px 6px;
  border-radius: 999px;
  background: rgba(217, 119, 6, 0.18);
  color: #fbbf24;
}
.category__time {
  font-size: 11px;
  color: #737373;
}
.category__empty {
  font-size: 12px;
  color: #737373;
  padding: 10px 12px;
  line-height: 1.6;
  margin: 0;
}
.category__error {
  font-size: 12px;
  color: #f87171;
  padding: 10px 12px;
  margin: 0;
}
.category__footer {
  flex: none;
  display: flex;
  align-items: center;
  gap: 7px;
  padding: 10px 14px;
  border-top: 1px solid #2e2e2e;
}
.category__dot {
  width: 7px;
  height: 7px;
  border-radius: 50%;
  flex: none;
}
.category__dot--ok {
  background: #34d399;
}
.category__dot--checking {
  background: #a3a3a3;
}
.category__dot--down {
  background: #f87171;
}
.category__env {
  font-size: 12px;
  color: #a3a3a3;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}
</style>
