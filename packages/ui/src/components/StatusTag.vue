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
  background: #f3f4f6;
  color: #374151;
}
.status-tag--running {
  background: #dbeafe;
  color: #1d4ed8;
}
.status-tag--waiting_user {
  background: #fef3c7;
  color: #b45309;
}
.status-tag--succeeded {
  background: #dcfce7;
  color: #15803d;
}
.status-tag--failed {
  background: #fee2e2;
  color: #b91c1c;
}
.status-tag--cancelled {
  background: #f3f4f6;
  color: #6b7280;
}
</style>
