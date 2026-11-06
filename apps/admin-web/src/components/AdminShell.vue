<script setup lang="ts">
/**
 * P09-01 管理台骨架布局：顶部品牌栏 + 左侧展开文字导航（ui-design §管理台布局）。
 * 四个业务模块（模型配置 / 用量费用 / 共享技能 / 用户管理）+ 登录相关页；
 * 路由父组件——业务页面经 <RouterView /> 挂载。导航高亮当前路由，
 * 登录/改密页不显示侧边导航。P09-07 增加审计日志（写操作留痕只读页）。
 */
import { computed } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { useSessionStore } from '../stores/session'

interface NavItem {
  name: string
  label: string
  description: string
}

const NAV_ITEMS: NavItem[] = [
  { name: 'admin-providers', label: '模型配置', description: 'Provider、价格与切换' },
  { name: 'admin-usage', label: '用量费用', description: '汇总与调用明细' },
  { name: 'admin-repository', label: '共享技能', description: '版本校验与发布' },
  { name: 'admin-users', label: '用户管理', description: '账号与授权范围' },
  { name: 'admin-audit', label: '审计日志', description: '写操作留痕' },
]

const route = useRoute()
const router = useRouter()
const session = useSessionStore()

const showChrome = computed(() => route.name !== 'login' && route.name !== 'not-found')

async function logout() {
  await session.logout()
  await router.push('/login')
}
</script>

<template>
  <div class="shell" :class="{ 'shell--bare': !showChrome }">
    <header class="shell__header">
      <RouterLink :to="{ name: 'admin-providers' }" class="shell__brand">
        Agent 平台管理台
      </RouterLink>
      <span v-if="showChrome && session.user" class="shell__who">
        {{ session.user.username }}（管理员）
      </span>
      <AppButton v-if="showChrome" class="shell__logout" @click="logout">退出登录</AppButton>
    </header>
    <div v-if="showChrome" class="shell__body">
      <nav class="shell__nav" aria-label="管理台模块导航">
        <RouterLink
          v-for="item in NAV_ITEMS"
          :key="item.name"
          :to="{ name: item.name }"
          class="shell__nav-item"
          :class="{ 'shell__nav-item--active': route.name === item.name }"
        >
          <span class="shell__nav-label">{{ item.label }}</span>
          <span class="shell__nav-desc">{{ item.description }}</span>
        </RouterLink>
      </nav>
      <main class="shell__main">
        <RouterView />
      </main>
    </div>
    <main v-else class="shell__main shell__main--bare">
      <RouterView />
    </main>
  </div>
</template>

<style scoped>
.shell {
  min-height: 100vh;
  display: flex;
  flex-direction: column;
  background: var(--panel-bg);
}
.shell__header {
  display: flex;
  align-items: center;
  gap: 16px;
  padding: 0 24px;
  height: 52px;
  background: var(--card-bg);
  border-bottom: 1px solid var(--border);
  position: sticky;
  top: 0;
  z-index: 10;
}
.shell__brand {
  font-weight: 600;
  font-size: 16px;
  color: var(--text);
  text-decoration: none;
}
.shell__who {
  margin-left: auto;
  font-size: 13px;
  color: var(--text-secondary);
}
.shell__logout {
  margin-left: auto;
}
.shell__who + .shell__logout {
  margin-left: 0;
}
.shell__body {
  display: flex;
  flex: 1;
  min-height: 0;
}
.shell__nav {
  width: 220px;
  flex-shrink: 0;
  padding: 16px 0;
  background: var(--side-bg); /* 导航底色深一层（ui-design 视觉规范） */
  border-right: 1px solid var(--border);
}
.shell__nav-item {
  display: flex;
  flex-direction: column;
  gap: 2px;
  padding: 10px 20px;
  text-decoration: none;
  color: var(--text);
  border-left: 3px solid transparent;
}
.shell__nav-item:hover {
  background: var(--hover-bg-strong);
}
.shell__nav-item--active {
  background: var(--card-bg);
  border-left-color: var(--accent);
  color: var(--text);
}
.shell__nav-label {
  font-size: 14px;
  font-weight: 500;
}
.shell__nav-desc {
  font-size: 12px;
  color: var(--text-secondary);
}
.shell__main {
  flex: 1;
  min-width: 0;
  padding: 20px 24px 40px;
}
.shell__main--bare {
  padding: 0;
}
</style>
