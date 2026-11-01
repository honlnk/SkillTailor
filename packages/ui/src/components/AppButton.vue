<script setup lang="ts">
withDefaults(
  defineProps<{
    type?: 'primary' | 'default' | 'danger'
    disabled?: boolean
  }>(),
  { type: 'default', disabled: false },
)
</script>

<template>
  <button class="app-button" :class="`app-button--${type}`" :disabled="disabled" type="button">
    <slot />
  </button>
</template>

<style scoped>
.app-button {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  padding: 6px 14px;
  font-size: 14px;
  border-radius: 6px;
  border: 1px solid #d1d5db;
  background: #ffffff;
  color: #111827;
  cursor: pointer;
}
.app-button:disabled {
  opacity: 0.55;
  cursor: not-allowed;
}
.app-button--primary {
  background: #2563eb;
  border-color: #2563eb;
  color: #ffffff;
}
.app-button--danger {
  background: #dc2626;
  border-color: #dc2626;
  color: #ffffff;
}
</style>
