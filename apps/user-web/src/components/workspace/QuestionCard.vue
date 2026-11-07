<script setup lang="ts">
/**
 * 问题卡片（正文历史位置，P05-06）：等待回答与已回答两种呈现；
 * 运行已取消/失败时未回答的问题标记已失效（P05-07，不可再作答）。
 * 只读展示——可提交的操作表单只在输入区上方（QuestionForm），
 * 两处指向同一个问题，不创建两份可独立提交的表单。
 * F4：确认问题显示动作摘要与是/否结论；选项答案以内部值回查显示文案
 * （旧数据 choices 文案=值）；布尔答案显示 是/否。
 */
import { computed } from 'vue'
import type { QuestionHistoryItem } from '../../stores/chat'

const props = defineProps<{
  question: QuestionHistoryItem
  /** 已回答时的答案（null=等待回答中）。 */
  invalidated?: boolean
}>()

const KIND_LABELS: Record<string, string> = {
  information: '信息补充',
  text: '信息补充',
  selection: '选项选择',
  choice: '选项选择',
  confirmation: '动作确认',
}

const kindLabel = computed(() => KIND_LABELS[props.question.kind] ?? '信息补充')
const answered = computed(() => props.question.answer !== null && props.question.answer !== undefined)
const invalidated = computed(() => props.invalidated && !answered.value)

const isConfirmation = computed(() => props.question.kind === 'confirmation')

/** 已回答的显示文本：选项回查文案，布尔显示是/否，其余原样/JSON。 */
const answerText = computed<string | null>(() => {
  if (!answered.value) return null
  const value = props.question.answer
  if (isConfirmation.value) return value === true ? '已确认' : '已拒绝'
  if (typeof value === 'boolean') return value ? '是' : '否'
  if (typeof value === 'string') return props.question.items.length > 0
    ? (props.question.items.find((item) => item.value === value)?.label ?? value)
    : value
  return JSON.stringify(value)
})

const shortHash = computed(() => {
  const hash = props.question.action?.content_hash
  return hash ? (hash.length > 12 ? `${hash.slice(0, 12)}…` : hash) : ''
})
</script>

<template>
  <section class="question" :class="{ 'question--answered': answered, 'question--invalidated': invalidated }" aria-label="问题记录">
    <header class="question__head">
      <span v-if="invalidated" class="question__tag">已失效</span>
      <span v-else class="question__tag">{{ answered ? '已回答' : '等待回答' }}</span>
      <span class="question__kind">{{ kindLabel }}</span>
    </header>
    <p class="question__text">{{ question.question }}</p>

    <!-- 确认问题：动作摘要（历史数据缺快照则只说明） -->
    <div v-if="isConfirmation && question.action" class="question__action">
      <span class="question__action-name">动作：<code>{{ question.action.name }}</code></span>
      <span class="question__hash" :title="question.action.content_hash">指纹 {{ shortHash }}</span>
    </div>

    <ul v-if="!isConfirmation && question.items.length > 0" class="question__choices">
      <li v-for="item in question.items" :key="item.value" :class="{ 'question__choice--picked': question.answer === item.value }">
        {{ item.label }}
      </li>
    </ul>
    <ul v-else-if="!isConfirmation && question.choices.length > 0" class="question__choices">
      <li v-for="(choice, index) in question.choices" :key="index" :class="{ 'question__choice--picked': question.answer === choice }">{{ choice }}</li>
    </ul>

    <p v-if="answerText !== null" class="question__answer">
      {{ answerText }}
    </p>
  </section>
</template>

<style scoped>
.question {
  border: 1px solid var(--border);
  border-radius: 12px;
  padding: 12px 14px;
  margin: 12px 0;
  background: var(--card-bg);
}
.question--answered {
  border-color: var(--border);
  background: var(--panel-bg);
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
  background: var(--warn-badge-bg);
  color: var(--warn-badge-text);
}
.question--answered .question__tag {
  background: var(--success-bg);
  color: var(--success-text);
}
.question--invalidated .question__text,
.question--invalidated .question__choices li {
  color: var(--text-secondary);
}
.question--invalidated .question__tag {
  background: var(--hover-bg);
  color: var(--text-secondary);
}
.question__kind {
  font-size: 12px;
  color: var(--text-faint);
}
.question__text {
  margin: 0;
  font-size: 15px;
  line-height: 1.7;
  color: var(--text);
  white-space: pre-wrap;
  word-break: break-word;
}
.question__action {
  display: flex;
  align-items: center;
  gap: 10px;
  flex-wrap: wrap;
  margin-top: 6px;
  font-size: 12.5px;
  color: var(--text-secondary);
}
.question__action-name code {
  font-size: 12.5px;
  color: var(--accent);
}
.question__hash {
  font-size: 12px;
  color: var(--text-faint);
  word-break: break-all;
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
  color: var(--text);
}
.question__choice--picked {
  color: var(--success-text);
  font-weight: 500;
}
.question__answer {
  margin: 8px 0 0;
  font-size: 14px;
  line-height: 1.6;
  color: var(--success-text);
  white-space: pre-wrap;
  word-break: break-word;
}
</style>
