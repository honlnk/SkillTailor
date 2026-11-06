<script setup lang="ts">
/** 顶部品牌栏 + 主内容区的基础布局。 */
defineProps<{
  appName: string
}>()
</script>

<template>
  <div class="app-frame">
    <header class="app-frame__header">
      <span class="app-frame__brand">{{ appName }}</span>
      <slot name="header-right" />
    </header>
    <main class="app-frame__main">
      <slot />
    </main>
  </div>
</template>

<style scoped>
.app-frame {
  min-height: 100vh;
  display: flex;
  flex-direction: column;
  background: var(--panel-bg);
}
.app-frame__header {
  display: flex;
  align-items: center;
  justify-content: space-between;
  padding: 0 24px;
  height: 52px;
  background: var(--card-bg);
  border-bottom: 1px solid var(--border);
}
.app-frame__brand {
  font-weight: 600;
  font-size: 16px;
}
.app-frame__main {
  flex: 1;
  padding: 24px;
}
</style>
