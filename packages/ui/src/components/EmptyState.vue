<script setup lang="ts">
defineProps<{
  text: string
  hint?: string
}>()
</script>

<template>
  <div class="empty-state">
    <p class="empty-state__text">{{ text }}</p>
    <p v-if="hint" class="empty-state__hint">{{ hint }}</p>
  </div>
</template>

<style scoped>
.empty-state {
  padding: 48px 16px;
  text-align: center;
  color: var(--text-secondary);
}
.empty-state__text {
  margin: 0;
  font-size: 14px;
}
.empty-state__hint {
  margin: 8px 0 0;
  font-size: 12px;
  color: var(--text-faint);
}
</style>
