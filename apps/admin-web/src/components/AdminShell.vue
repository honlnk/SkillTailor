<script setup lang="ts">
/**
 * P09-01 管理台骨架布局：顶部品牌栏 + 左侧展开文字导航（ui-design §管理台布局）。
 * 四个业务模块（模型配置 / 用量费用 / 共享技能 / 用户管理）+ 登录相关页；
 * 路由父组件——业务页面经 <RouterView /> 挂载。导航高亮当前路由，
 * 登录/改密页不显示侧边导航。P09-07 增加审计日志（写操作留痕只读页）。
 */
import { computed, ref, watch } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { useViewport } from '@agent-platform/ui'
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
const viewport = useViewport()

const showChrome = computed(() => route.name !== 'login' && route.name !== 'not-found')
/** <1024 导航转抽屉（顶栏"模块"按钮开合）；路由变化自动关闭。 */
const navOpen = ref(false)

watch(() => route.fullPath, () => {
  navOpen.value = false
})

watch(() => viewport.isNarrow.value, (narrow) => {
  if (!narrow) navOpen.value = false
})

async function logout() {
  await session.logout()
  await router.push('/login')
}
</script>

<template>
  <div class="shell" :class="{ 'shell--bare': !showChrome, 'shell--nav-open': navOpen }">
    <header class="shell__header">
      <button
        v-if="showChrome && viewport.isNarrow.value"
        type="button"
        class="shell__nav-toggle"
        :aria-expanded="navOpen"
        aria-controls="admin-nav"
        aria-label="模块导航"
        @click="navOpen = !navOpen"
      >
        <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.9" stroke-linecap="round" aria-hidden="true">
          <path d="M4 6h16M4 12h16M4 18h16" />
        </svg>
      </button>
      <RouterLink :to="{ name: 'admin-providers' }" class="shell__brand">
        Agent 平台管理台
      </RouterLink>
      <span v-if="showChrome && session.user" class="shell__who">
        {{ session.user.username }}（管理员）
      </span>
      <AppButton v-if="showChrome" class="shell__logout" @click="logout">退出登录</AppButton>
    </header>
    <div v-if="showChrome" class="shell__body">
      <div
        v-if="navOpen && viewport.isNarrow.value"
        class="shell__backdrop"
        aria-hidden="true"
        @click="navOpen = false"
      ></div>
      <nav
        v-show="!viewport.isNarrow.value || navOpen"
        id="admin-nav"
        class="shell__nav"
        :class="{ 'shell__nav--drawer': viewport.isNarrow.value }"
        aria-label="管理台模块导航"
      >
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
.shell__nav-toggle {
  flex: none;
  width: 36px;
  height: 36px;
  display: grid;
  place-items: center;
  border: 1px solid var(--border);
  border-radius: 8px;
  background: var(--card-bg);
  color: var(--text);
  cursor: pointer;
}
.shell__nav-toggle svg {
  width: 18px;
  height: 18px;
}
.shell__backdrop {
  position: fixed;
  inset: 52px 0 0;
  z-index: 14;
  background: rgba(0, 0, 0, 0.32);
}

/* ---- <1024 导航转抽屉（P10-06）：主区不再被 220px 导航挤窄 ---- */
@media (max-width: 1023px) {
  .shell__header {
    padding: 0 12px;
    gap: 10px;
  }
  .shell__brand {
    font-size: 15px;
  }
  .shell__nav--drawer {
    position: fixed;
    left: 0;
    top: 52px;
    bottom: 0;
    z-index: 15;
    width: min(260px, 84vw);
    overflow-y: auto;
    box-shadow: var(--shadow-overlay);
  }
  .shell__main {
    padding: 16px 14px 32px;
  }
}
@media (max-width: 767px) {
  .shell__who {
    display: none;
  }
  .shell__nav-toggle {
    width: var(--touch-target);
    height: var(--touch-target);
  }
  .shell__nav-item {
    min-height: var(--touch-target);
    padding: 10px 16px;
  }
  .shell__main {
    padding: 12px 10px 28px;
  }
}
</style>
