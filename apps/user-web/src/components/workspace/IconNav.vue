<script setup lang="ts">
/**
 * 最左图标导航（56px）：对话/我的技能/技能仓库/运行记录 + 底部账户。
 * 对话、我的技能（P07-07）、技能仓库（P08-08 浏览/兼容检查/安装）与
 * 运行记录（P07-08）入口可用。
 */
import { computed, ref } from 'vue'
import { useRouter } from 'vue-router'
import { currentTheme, toggleTheme } from '@agent-platform/ui'
import { useSessionStore } from '../../stores/session'
import type { NavEntry } from '../../stores/chat'

const router = useRouter()
const session = useSessionStore()

defineProps<{
  modelValue: NavEntry
}>()
const emit = defineEmits<{ (e: 'update:modelValue', value: NavEntry): void }>()

const accountOpen = ref(false)
const theme = ref(currentTheme())
const themeLabel = computed(() => (theme.value === 'dark' ? '切换浅色主题' : '切换深色主题'))

function switchTheme(): void {
  theme.value = toggleTheme()
}

const entries: Array<{ key: NavEntry; label: string; available: boolean }> = [
  { key: 'chat', label: '对话', available: true },
  { key: 'skills', label: '我的技能', available: true },
  { key: 'repository', label: '技能仓库', available: true },
  { key: 'runs', label: '运行记录', available: true },
]

function select(key: NavEntry): void {
  emit('update:modelValue', key)
  accountOpen.value = false
  if (key === 'chat') {
    void router.push({ name: 'chat' })
  } else if (key === 'skills') {
    void router.push({ name: 'skills' })
  } else if (key === 'repository') {
    void router.push({ name: 'repository' })
  } else if (key === 'runs') {
    void router.push({ name: 'runs' })
  }
}

async function logout(): Promise<void> {
  accountOpen.value = false
  await session.logout()
  await router.push('/login')
}
</script>

<template>
  <nav id="main-nav" class="icon-nav" aria-label="主导航">
    <div class="icon-nav__main">
      <button
        v-for="entry in entries"
        :key="entry.key"
        type="button"
        class="icon-nav__item"
        :class="{ 'icon-nav__item--active': modelValue === entry.key }"
        :title="entry.available ? entry.label : `${entry.label}（后续阶段开放）`"
        :aria-label="entry.label"
        :aria-current="modelValue === entry.key ? 'page' : undefined"
        @click="select(entry.key)"
      >
        <svg v-if="entry.key === 'chat'" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">
          <path d="M21 11.5a8.4 8.4 0 0 1-8.5 8.4 8.9 8.9 0 0 1-3.8-.8L3 21l1.9-5.2a8.3 8.3 0 0 1-.9-3.8 8.4 8.4 0 0 1 8.5-8.4 8.4 8.4 0 0 1 8.5 8.4Z" />
        </svg>
        <svg v-else-if="entry.key === 'skills'" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">
          <path d="m12 2 2.4 4.9 5.4.8-3.9 3.8.9 5.4-4.8-2.5-4.8 2.5.9-5.4L4.2 7.7l5.4-.8L12 2Z" />
        </svg>
        <svg v-else-if="entry.key === 'repository'" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">
          <rect x="3" y="3" width="7.5" height="7.5" rx="1.5" />
          <rect x="13.5" y="3" width="7.5" height="7.5" rx="1.5" />
          <rect x="3" y="13.5" width="7.5" height="7.5" rx="1.5" />
          <rect x="13.5" y="13.5" width="7.5" height="7.5" rx="1.5" />
        </svg>
        <svg v-else viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">
          <path d="M3 12a9 9 0 1 0 2.6-6.3" />
          <path d="M3 4v4.5h4.5" />
          <path d="M12 7v5l3.2 2" />
        </svg>
        <span v-if="!entry.available" class="icon-nav__soon" aria-hidden="true"></span>
      </button>
    </div>

    <div class="icon-nav__account">
      <button
        type="button"
        class="icon-nav__item"
        :class="{ 'icon-nav__item--active': accountOpen }"
        title="账户"
        aria-label="账户"
        :aria-expanded="accountOpen"
        @click="accountOpen = !accountOpen"
      >
        <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">
          <circle cx="12" cy="8" r="4" />
          <path d="M4.5 20.2a7.7 7.7 0 0 1 15 0" />
        </svg>
      </button>
      <div v-if="accountOpen" class="icon-nav__popover" role="menu">
        <div class="icon-nav__who">
          <div class="icon-nav__name">{{ session.user?.display_name || session.user?.username || '未登录' }}</div>
          <div class="icon-nav__id">{{ session.user?.username }}</div>
        </div>
        <button type="button" role="menuitem" @click="accountOpen = false; router.push('/change-password')">修改密码</button>
        <button type="button" role="menuitem" @click="switchTheme">{{ themeLabel }}</button>
        <button type="button" role="menuitem" @click="logout">退出登录</button>
      </div>
    </div>
  </nav>
</template>

<style scoped>
.icon-nav {
  width: 56px;
  flex: none;
  display: flex;
  flex-direction: column;
  justify-content: space-between;
  background: var(--nav-bg);
  position: relative;
  z-index: 30;
}
.icon-nav__main {
  display: flex;
  flex-direction: column;
  gap: 4px;
  padding: 12px 0;
}
.icon-nav__item {
  position: relative;
  width: 40px;
  height: 40px;
  margin: 0 auto;
  display: grid;
  place-items: center;
  border: none;
  border-radius: 10px;
  background: transparent;
  color: var(--text-on-dark-sub);
  cursor: pointer;
}
.icon-nav__item svg {
  width: 21px;
  height: 21px;
}
.icon-nav__item:hover {
  background: var(--list-hover);
  color: var(--text-on-dark);
}
.icon-nav__item--active {
  background: var(--list-active);
  color: var(--text-on-dark);
}
.icon-nav__soon {
  position: absolute;
  right: 7px;
  bottom: 7px;
  width: 5px;
  height: 5px;
  border-radius: 50%;
  background: var(--text-on-dark-faint);
}
.icon-nav__account {
  position: relative;
  padding: 8px 0 12px;
}
.icon-nav__popover {
  position: absolute;
  left: 52px;
  bottom: 4px;
  width: 180px;
  background: var(--card-bg);
  border: 1px solid var(--border);
  border-radius: 10px;
  box-shadow: var(--shadow-overlay);
  padding: 4px;
  z-index: 40;
}
.icon-nav__who {
  padding: 8px 10px 6px;
  border-bottom: 1px solid var(--divider);
  margin-bottom: 4px;
}
.icon-nav__name {
  font-size: 13px;
  font-weight: 600;
  color: var(--text);
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}
.icon-nav__id {
  font-size: 12px;
  color: var(--text-secondary);
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}
.icon-nav__popover button {
  display: block;
  width: 100%;
  text-align: left;
  padding: 7px 10px;
  font-size: 13px;
  color: var(--text);
  background: transparent;
  border: none;
  border-radius: 6px;
  cursor: pointer;
}
.icon-nav__popover button:hover {
  background: var(--hover-bg);
}
</style>
