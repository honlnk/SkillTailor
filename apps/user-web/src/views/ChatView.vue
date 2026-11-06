<script setup lang="ts">
/**
 * 用户端工作区（四区布局，ui-design.md）：56px 图标导航 / 240px 分类列表 /
 * 居中对话 / 可开合右侧工作区。
 *
 * 响应式（P10-06，断点见 @agent-platform/ui useViewport）：
 * - ≥1280 四区共存，打开右侧时列表保持；
 * - 1024～1279 打开右侧时自动收起分类列表（对话至少保留 400px）；
 * - <1024 分类列表转为左侧抽屉（含图标导航），点遮罩/Esc 关闭，焦点返回入口；
 * - <768 右侧工作区转全宽覆盖视图（关闭即回原会话位置），触屏目标 44px。
 */
import { nextTick, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { useViewport } from '@agent-platform/ui'
import { useChatStore } from '../stores/chat'
import CategoryPanel from '../components/workspace/CategoryPanel.vue'
import ChatPanel from '../components/workspace/ChatPanel.vue'
import IconNav from '../components/workspace/IconNav.vue'
import RightPanel from '../components/workspace/RightPanel.vue'

const chat = useChatStore()
const route = useRoute()
const router = useRouter()
const viewport = useViewport()
/** 抽屉入口（ChatPanel 头部汉堡）在关闭后需要收回焦点。 */
const chatPanel = ref<InstanceType<typeof ChatPanel> | null>(null)
/** 本次收起是否由断点/开右侧自动触发；自动收起在空间恢复时要还原。 */
const autoCollapsed = ref(false)

/** 空间不足时收起列表：<1024 一律收起；1024～1279 仅打开右侧时收起。 */
function syncCategoryCollapse(): void {
  const narrow = viewport.isNarrow.value
  const desktopWithPanel = viewport.isDesktop.value && chat.workspaceOpen
  if (narrow || desktopWithPanel) {
    if (!chat.categoryCollapsed) autoCollapsed.value = true
    chat.categoryCollapsed = true
    return
  }
  // 空间恢复：只还原"自己收起的那次"，用户手动收起的不动
  if (autoCollapsed.value) {
    chat.categoryCollapsed = false
    autoCollapsed.value = false
  }
}

/** 用户手动开合：以用户意图为准，不再由断点还原。 */
function toggleCategory(): void {
  autoCollapsed.value = false
  chat.categoryCollapsed = !chat.categoryCollapsed
}

function closeList(): void {
  // 手动关闭：不再由断点还原
  autoCollapsed.value = false
  chat.categoryCollapsed = true
  // 入口按钮是 v-if="categoryCollapsed"，要等这轮渲染后才存在，否则 ref 还是 null
  void nextTick(() => chatPanel.value?.focusListToggle())
}

function onKeydown(event: KeyboardEvent): void {
  if (event.key !== 'Escape') return
  if (!chat.categoryCollapsed) {
    closeList()
    return
  }
  if (chat.workspaceOpen && viewport.isNarrow.value) closeWorkspace()
}

/** 覆盖视图关闭：回原会话位置，焦点回到工作区入口。 */
function closeWorkspace(): void {
  chat.workspaceOpen = false
  void nextTick(() => chatPanel.value?.focusWorkspaceToggle())
}

onMounted(() => {
  syncCategoryCollapse()
  window.addEventListener('keydown', onKeydown)
  chat.nav = 'chat'
  void chat.loadConversations()
  const target = route.params.conversationId
  if (typeof target === 'string' && target.length > 0) {
    void chat.selectConversation(target)
  }
})

watch(
  () => route.params.conversationId,
  (target) => {
    if (typeof target === 'string' && target.length > 0 && target !== chat.activeId) {
      void chat.selectConversation(target)
    }
  },
)

// 右侧开合与断点变化都重算列表收起（手工展开仍优先于自动收起）
watch(
  [() => chat.workspaceOpen, () => viewport.name.value],
  () => syncCategoryCollapse(),
)

// 会话切换同步到路由（可分享/刷新恢复的稳定位置）
watch(
  () => chat.activeId,
  (id) => {
    if (route.name !== 'chat') return
    const current = route.params.conversationId
    if (id === null && current !== undefined) {
      void router.replace({ name: 'chat' })
    } else if (id !== null && id !== current) {
      void router.replace({ name: 'chat', params: { conversationId: id } })
    }
  },
)

onBeforeUnmount(() => {
  window.removeEventListener('keydown', onKeydown)
  chat.closeStream()
})
</script>

<template>
  <div
    class="workspace-shell"
    :class="{
      'workspace-shell--narrow': viewport.isNarrow.value,
      'workspace-shell--list-open': !chat.categoryCollapsed,
      'workspace-shell--detail-open': chat.workspaceOpen && viewport.isNarrow.value,
    }"
  >
    <IconNav v-model="chat.nav" />
    <!-- 列表可见性用 v-show 保持在 DOM（会话滚动/选中态不丢）；过渡交给 CSS -->
    <CategoryPanel v-show="!chat.categoryCollapsed" />
    <div
      v-if="!chat.categoryCollapsed && viewport.isNarrow.value"
      class="workspace-shell__backdrop"
      aria-hidden="true"
      @click="closeList"
    ></div>
    <ChatPanel ref="chatPanel" @toggle-list="toggleCategory" />
    <RightPanel v-if="chat.workspaceOpen" @close="closeWorkspace" />
  </div>
</template>

<style scoped>
.workspace-shell {
  height: 100vh;
  display: flex;
  overflow: hidden;
  background: var(--main-bg);
}
.workspace-shell__backdrop {
  position: fixed;
  inset: 0;
  z-index: 24;
  background: rgba(0, 0, 0, 0.32);
}

/* ---- <1024：分类列表（含图标导航）为左侧抽屉 ---- */
@media (max-width: 1023px) {
  .workspace-shell--narrow :deep(.category) {
    position: fixed;
    left: 56px;
    top: 0;
    bottom: 0;
    z-index: 26;
    box-shadow: var(--shadow-overlay);
  }
  /* 抽屉打开时对话区不可横向滚动，避免背后滚动 */
  .workspace-shell--detail-open :deep(.chat) {
    display: none;
  }
}

/* ---- <768：图标导航一并进抽屉；详情全宽覆盖 ---- */
@media (max-width: 767px) {
  .workspace-shell--narrow :deep(.icon-nav) {
    position: fixed;
    left: 0;
    top: 0;
    bottom: 0;
    z-index: 27;
    transform: translateX(-100%);
    transition: transform 0.18s ease;
  }
  .workspace-shell--list-open :deep(.icon-nav) {
    transform: none;
  }
  .workspace-shell--narrow :deep(.category) {
    left: 0;
    width: min(286px, 82vw);
    padding-left: 0;
    z-index: 26;
  }
  .workspace-shell--list-open :deep(.category) {
    left: 56px;
  }
  .workspace-shell :deep(.workspace) {
    position: fixed !important;
    inset: 0;
    width: 100% !important;
    min-width: 0 !important;
    max-width: none;
    z-index: 28;
    border-left: none;
  }
  .workspace-shell :deep(.workspace__resizer) {
    display: none;
  }
}

.drawer-enter-active,
.drawer-leave-active {
  transition: transform 0.18s ease, opacity 0.18s ease;
}
.drawer-enter-from,
.drawer-leave-to {
  transform: translateX(-12px);
  opacity: 0;
}
</style>
