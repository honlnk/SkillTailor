<script setup lang="ts">
/**
 * 待回答问题卡片（P05-05 只读展示）：正文保留历史位置；输入区上方的
 * 操作表单在 P05-06 落地（两处指向同一问题，仅操作区可提交）。
 */
import type { UserQuestion } from '@agent-platform/api-client'

const props = defineProps<{
  question: UserQuestion
}>()

const KIND_LABELS: Record<string, string> = {
  information: '信息补充',
  selection: '选项选择',
  confirmation: '动作确认',
}

const choices = (): string[] => {
  const options = props.question.options as { choices?: string[] } | null | undefined
  return Array.isArray(options?.choices) ? options.choices : []
}
</script>

<template>
  <section class="question" aria-label="待回答问题">
    <header class="question__head">
      <span class="question__tag">等待回答</span>
      <span v-if="KIND_LABELS[question.kind]" class="question__kind">{{ KIND_LABELS[question.kind] }}</span>
    </header>
    <p class="question__text">{{ question.question }}</p>
    <ul v-if="choices().length > 0" class="question__choices">
      <li v-for="(choice, index) in choices()" :key="index">{{ choice }}</li>
    </ul>
  </section>
</template>

<style scoped>
.question {
  border: 1px solid #e5e7eb;
  border-radius: 12px;
  padding: 12px 14px;
  margin: 12px 0;
  background: #ffffff;
}
.question__head {
  display: flex;
  align-items: center;
  gap: 8px;
  margin-bottom: 8px;
}
.question__tag {
  font-size: 11px;
  line-height: 1;
  padding: 3px 7px;
  border-radius: 999px;
  background: rgba(217, 119, 6, 0.12);
  color: #b45309;
}
.question__kind {
  font-size: 12px;
  color: #9ca3af;
}
.question__text {
  margin: 0;
  font-size: 15px;
  line-height: 1.7;
  color: #1f2937;
  white-space: pre-wrap;
  word-break: break-word;
}
.question__choices {
  margin: 8px 0 0;
  padding-left: 18px;
  display: flex;
  flex-direction: column;
  gap: 2px;
}
.question__choices li {
  font-size: 14px;
  line-height: 1.6;
  color: #374151;
}
</style>
