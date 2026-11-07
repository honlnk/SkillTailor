<script setup lang="ts">
/**
 * 输入区上方的当前操作表单（P05-06）：唯一可提交入口。
 * F4：控件选择与答案收集收敛到共享组件 QuestionAnswerForm（类型化答案、
 * 选项文案/内部值分离、确认动作卡片、旧数据回退），本组件只保留会话侧
 * 外壳——取消运行链接、已提交记忆与提交错误提示。
 */
import { computed, ref } from 'vue'
import type { JsonAnswerValue } from '@agent-platform/api-client'
import type { UserQuestion } from '@agent-platform/api-client'
import { useChatStore } from '../../stores/chat'
import QuestionAnswerForm from './QuestionAnswerForm.vue'

const props = defineProps<{
  question: UserQuestion
}>()

const chat = useChatStore()
const submitting = ref(false)
const submitError = ref<string | null>(null)

/** 已提交过（同一问题重复进入时保持禁用；记忆在 store，跨重建有效）。 */
const submitted = computed(() => chat.submittedQuestions[props.question.question_id] !== undefined)

async function submit(answer: JsonAnswerValue): Promise<void> {
  if (submitting.value || submitted.value) return
  submitting.value = true
  submitError.value = null
  const ok = await chat.submitAnswer(props.question.question_id, answer)
  submitting.value = false
  if (!ok) {
    submitError.value = '提交未生效：问题可能已被回答、取消或失效，状态以服务端为准'
  }
}

/** 取消运行（效果图左下方链接）：停止由服务端裁决，问题随之失效。 */
async function cancelRun(): Promise<void> {
  await chat.stopConversation()
}
</script>

<template>
  <section class="qform" aria-label="当前待处理问题">
    <header class="qform__head">
      <span class="qform__tag">等待你回答</span>
    </header>

    <template v-if="!submitted">
      <QuestionAnswerForm
        :question="question"
        :disabled="submitting"
        show-cancel
        :stopping="chat.stopping"
        @submit="submit"
        @cancel="cancelRun"
      />
      <p v-if="submitError" class="qform__error" role="alert">{{ submitError }}</p>
    </template>

    <p v-else class="qform__submitted">答案已提交，正在继续</p>
  </section>
</template>

<style scoped>
.qform {
  border: 1px solid var(--border);
  border-radius: 12px;
  padding: 14px 16px 12px;
  margin: 0 16px 10px;
  background: var(--card-bg);
  box-shadow: var(--shadow-soft);
}
.qform__head {
  display: flex;
  align-items: flex-start;
  justify-content: space-between;
  gap: 10px;
  margin-bottom: 8px;
}
.qform__tag {
  flex: none;
  font-size: 12px;
  line-height: 1;
  padding: 5px 9px;
  border-radius: 999px;
  background: var(--warn-badge-bg);
  color: var(--warn-badge-text);
}
.qform__error {
  margin: 8px 0 0;
  font-size: 12.5px;
  color: var(--danger-text);
}
.qform__submitted {
  margin: 2px 0 0;
  font-size: 13px;
  color: var(--success-text);
}

@media (max-width: 767px) {
  .qform {
    margin: 0 12px 8px;
    padding: 12px 14px 10px;
  }
}
</style>
