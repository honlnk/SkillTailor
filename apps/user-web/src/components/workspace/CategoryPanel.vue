<script setup lang="ts">
/**
 * 分类列表（240px）：按导航入口切换内容。对话入口 = 会话列表（标题、
 * 待回答标记、活动状态）；其余入口展示占位说明，不伪造数据。
 */
import { computed, onMounted, ref } from 'vue'
import type { ConversationListItem } from '@agent-platform/api-client'
import { useViewport } from '@agent-platform/ui'
import { api } from '../../lib/api'
import { useChatStore } from '../../stores/chat'

const chat = useChatStore()
const viewport = useViewport()
const creating = ref(false)
const health = ref<'checking' | 'ok' | 'down'>('checking')

/** 抽屉档（<1024）：选中会话即收起列表回到对话，不留在遮罩上。 */
function openConversation(id: string): void {
  void chat.selectConversation(id)
  if (viewport.isNarrow.value) chat.categoryCollapsed = true
}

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
  <aside id="category-panel" class="category" aria-label="分类列表">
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
          @click="openConversation(item.conversation_id)"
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
  background: var(--list-bg);
  color: var(--text-on-dark);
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
  color: var(--text-on-dark-sub);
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
  color: var(--text-on-dark);
  cursor: pointer;
}
.category__new svg {
  width: 15px;
  height: 15px;
}
.category__new:hover {
  background: var(--list-active);
  color: var(--text-on-dark-strong);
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
  background: var(--list-hover);
}
.category__item--active {
  background: var(--list-active);
}
.category__item-row {
  display: flex;
  align-items: center;
  gap: 6px;
  justify-content: space-between;
}
.category__item-title {
  font-size: 13px;
  color: var(--text-on-dark-strong);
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
  color: var(--warn);
}
.category__badge {
  flex: none;
  font-size: 11px;
  line-height: 1;
  padding: 3px 6px;
  border-radius: 999px;
  background: var(--list-badge-bg);
  color: var(--list-badge-text);
}
.category__time {
  font-size: 11px;
  color: var(--text-on-dark-faint);
}
.category__empty {
  font-size: 12px;
  color: var(--text-on-dark-faint);
  padding: 10px 12px;
  line-height: 1.6;
  margin: 0;
}
.category__error {
  font-size: 12px;
  color: var(--dot-error);
  padding: 10px 12px;
  margin: 0;
}
.category__footer {
  flex: none;
  display: flex;
  align-items: center;
  gap: 7px;
  padding: 10px 14px;
  border-top: 1px solid var(--list-divider);
}
.category__dot {
  width: 7px;
  height: 7px;
  border-radius: 50%;
  flex: none;
}
.category__dot--ok {
  background: var(--dot-ok);
}
.category__dot--checking {
  background: var(--dot-idle);
}
.category__dot--down {
  background: var(--dot-error);
}
.category__env {
  font-size: 12px;
  color: var(--text-on-dark-sub);
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

/* <1024 抽屉档：条目与按钮放大到触屏目标，列表占满抽屉高度 */
@media (max-width: 1023px) {
  .category {
    width: 260px;
    box-shadow: var(--shadow-overlay);
  }
  .category__header {
    padding: 16px 14px 12px;
  }
  .category__new {
    width: var(--touch-target);
    height: var(--touch-target);
  }
  .category__item {
    padding: 10px 10px;
    min-height: var(--touch-target);
  }
  .category__item-title {
    font-size: 14px;
  }
  .category__empty {
    font-size: 13px;
  }
}
</style>
