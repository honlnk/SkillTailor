<script setup lang="ts">
/** 运行状态标签：颜色与状态语义在后续阶段按 ui-design.md 统一。 */
defineProps<{
  status: string
}>()
</script>

<template>
  <span class="status-tag" :class="`status-tag--${status}`">{{ status }}</span>
</template>

<style scoped>
.status-tag {
  display: inline-block;
  padding: 2px 8px;
  border-radius: 4px;
  font-size: 12px;
  background: var(--hover-bg);
  color: var(--text);
}
.status-tag--running {
  background: var(--accent-bg);
  color: var(--accent-strong);
}
.status-tag--waiting_user {
  background: var(--warn-badge-bg);
  color: var(--warn-badge-text);
}
.status-tag--succeeded {
  background: var(--success-bg);
  color: var(--success-text);
}
.status-tag--failed {
  background: var(--danger-bg);
  color: var(--danger-text);
}
.status-tag--cancelled {
  background: var(--hover-bg);
  color: var(--text-secondary);
}
</style>
