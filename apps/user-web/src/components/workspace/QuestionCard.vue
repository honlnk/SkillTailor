<script setup lang="ts">
/**
 * 问题卡片（正文历史位置，P05-06）：等待回答与已回答两种呈现；
 * 运行已取消/失败时未回答的问题标记已失效（P05-07，不可再作答）。
 * 只读展示——可提交的操作表单只在输入区上方（QuestionForm），
 * 两处指向同一个问题，不创建两份可独立提交的表单。
 */
const props = defineProps<{
  question: string
  choices?: string[]
  /** 已回答时的答案（null=等待回答中）。 */
  answer?: string | null
  /** 运行已终态（取消/失败）且该问题未回答：已失效。 */
  invalidated?: boolean
}>()

const KIND = () => (props.choices && props.choices.length > 0 ? '选项选择' : '信息补充')
</script>

<template>
  <section class="question" :class="{ 'question--answered': answer !== null && answer !== undefined, 'question--invalidated': invalidated && (answer === null || answer === undefined) }" aria-label="待回答问题">
    <header class="question__head">
      <span v-if="invalidated && (answer === null || answer === undefined)" class="question__tag">已失效</span>
      <span v-else class="question__tag">{{ answer === null || answer === undefined ? '等待回答' : '已回答' }}</span>
      <span class="question__kind">{{ KIND() }}</span>
    </header>
    <p class="question__text">{{ question }}</p>
    <ul v-if="choices && choices.length > 0" class="question__choices">
      <li v-for="(choice, index) in choices" :key="index" :class="{ 'question__choice--picked': answer === choice }">{{ choice }}</li>
    </ul>
    <p v-if="answer !== null && answer !== undefined && (choices === undefined || choices.length === 0)" class="question__answer">
      {{ answer }}
    </p>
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
.question--answered {
  border-color: #e5e7eb;
  background: #fafafa;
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
.question--answered .question__tag {
  background: rgba(22, 163, 74, 0.12);
  color: #15803d;
}
.question--invalidated .question__text,
.question--invalidated .question__choices li {
  color: #6b7280;
}
.question--invalidated .question__tag {
  background: #f3f4f6;
  color: #6b7280;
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
.question__choice--picked {
  color: #15803d;
  font-weight: 500;
}
.question__answer {
  margin: 8px 0 0;
  font-size: 14px;
  line-height: 1.6;
  color: #15803d;
  white-space: pre-wrap;
  word-break: break-word;
}
</style>
