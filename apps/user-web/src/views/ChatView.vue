<script setup lang="ts">
/**
 * 用户端工作区（四区布局，ui-design.md）：56px 图标导航 / 240px 分类列表 /
 * 居中对话 / 可开合右侧工作区。响应式初值：<1280px 打开右侧时自动收起
 * 分类列表（对话至少保留 400px；手工展开优先于自动收起）。
 */
import { onBeforeUnmount, onMounted, watch } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { useChatStore } from '../stores/chat'
import CategoryPanel from '../components/workspace/CategoryPanel.vue'
import ChatPanel from '../components/workspace/ChatPanel.vue'
import IconNav from '../components/workspace/IconNav.vue'
import RightPanel from '../components/workspace/RightPanel.vue'

const chat = useChatStore()
const route = useRoute()
const router = useRouter()

const narrowMedia = window.matchMedia('(max-width: 1279px)')

function syncCategoryCollapse(): void {
  if (narrowMedia.matches && chat.workspaceOpen) chat.categoryCollapsed = true
}

onMounted(() => {
  narrowMedia.addEventListener('change', syncCategoryCollapse)
  syncCategoryCollapse()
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

watch(
  () => chat.workspaceOpen,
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
  narrowMedia.removeEventListener('change', syncCategoryCollapse)
  chat.closeStream()
})
</script>

<template>
  <div class="workspace-shell">
    <IconNav v-model="chat.nav" />
    <CategoryPanel v-show="!chat.categoryCollapsed" />
    <ChatPanel />
    <RightPanel v-if="chat.workspaceOpen" />
  </div>
</template>

<style scoped>
.workspace-shell {
  height: 100vh;
  display: flex;
  overflow: hidden;
  background: var(--main-bg);
}
</style>
