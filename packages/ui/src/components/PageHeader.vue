<script setup lang="ts">
defineProps<{
  title: string
  description?: string
}>()
</script>

<template>
  <div class="page-header">
    <h1 class="page-header__title">{{ title }}</h1>
    <p v-if="description" class="page-header__description">{{ description }}</p>
  </div>
</template>

<style scoped>
.page-header {
  margin-bottom: 16px;
}
.page-header__title {
  font-size: 20px;
  font-weight: 600;
  margin: 0 0 4px;
}
.page-header__description {
  margin: 0;
  color: var(--text-secondary);
  font-size: 13px;
}
</style>
