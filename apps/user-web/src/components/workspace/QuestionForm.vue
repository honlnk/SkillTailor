<script setup lang="ts">
/**
 * 输入区上方的当前操作表单（P05-06）：唯一可提交入口。
 *
 * - 信息补充（text/information）：文本输入 + 提交；
 * - 选项选择（choice/selection）：单选列表，须用户真实选择后提交，不预选；
 * - 动作确认（confirmation）：明确按钮式提交（当前后端未产生该类型，
 *   预留渲染分支，同样不预选同意）。
 * 提交后进入“答案已提交，正在继续”，禁用重复操作；重复响应与取消冲突
 * 由后端裁决，前端不自行推进流程。
 */
import { computed, ref } from 'vue'
import type { UserQuestion } from '@agent-platform/api-client'
import { useChatStore } from '../../stores/chat'

const props = defineProps<{
  question: UserQuestion
}>()

const chat = useChatStore()
const textValue = ref('')
const pickedChoice = ref<string | null>(null)
const submitting = ref(false)
const submitError = ref<string | null>(null)

const choices = computed(() => {
  const options = props.question.options as { choices?: string[] } | null | undefined
  return Array.isArray(options?.choices) ? options.choices : []
})

const isChoice = computed(() => choices.value.length > 0
  && (props.question.kind === 'choice' || props.question.kind === 'selection'))

/** 已提交过（同一问题重复进入时保持禁用）。 */
const submitted = computed(() => chat.submittedQuestions[props.question.question_id] !== undefined)

const canSubmit = computed(() => {
  if (submitting.value || submitted.value) return false
  if (isChoice.value) return pickedChoice.value !== null
  return textValue.value.trim().length > 0
})

async function submit(): Promise<void> {
  if (!canSubmit.value) return
  const answer = isChoice.value ? (pickedChoice.value as string) : textValue.value.trim()
  submitting.value = true
  submitError.value = null
  const ok = await chat.submitAnswer(props.question.question_id, answer)
  submitting.value = false
  if (!ok) submitError.value = '提交未生效：问题可能已被回答、取消或失效，状态以服务端为准'
}

/** 取消运行（效果图左下方链接）：停止由服务端裁决，问题随之失效。 */
async function cancelRun(): Promise<void> {
  await chat.stopConversation()
}
</script>

<template>
  <section class="qform" aria-label="当前待处理问题">
    <header class="qform__head">
      <p class="qform__text">{{ question.question }}</p>
      <span class="qform__tag">等待你回答</span>
    </header>

    <template v-if="!submitted">
      <div v-if="isChoice" class="qform__choices" role="radiogroup" :aria-label="question.question">
        <label v-for="choice in choices" :key="choice" class="qform__choice">
          <input
            v-model="pickedChoice"
            type="radio"
            name="question-choice"
            :value="choice"
          />
          <span>{{ choice }}</span>
        </label>
      </div>
      <textarea
        v-else
        v-model="textValue"
        class="qform__input"
        rows="2"
        placeholder="输入补充信息"
        aria-label="补充信息"
      ></textarea>

      <div class="qform__actions">
        <button
          type="button"
          class="qform__cancel"
          :disabled="submitting || chat.stopping"
          @click="cancelRun"
        >
          {{ chat.stopping ? '正在停止…' : '取消运行' }}
        </button>
        <button type="button" class="qform__submit" :disabled="!canSubmit" @click="submit">
          {{ submitting ? '提交中…' : '提交并继续' }}
        </button>
      </div>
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
.qform__text {
  margin: 0;
  font-size: 14.5px;
  line-height: 1.6;
  color: var(--text);
  white-space: pre-wrap;
  word-break: break-word;
}
.qform__choices {
  display: flex;
  flex-wrap: wrap;
  gap: 8px 22px;
  margin: 2px 0 10px;
}
.qform__choice {
  display: flex;
  align-items: center;
  gap: 8px;
  font-size: 14px;
  color: var(--text);
  cursor: pointer;
}
.qform__choice input {
  accent-color: var(--accent);
  margin: 0;
}
.qform__input {
  width: 100%;
  border: 1px solid var(--border);
  border-radius: 10px;
  padding: 8px 12px;
  margin-bottom: 10px;
  font-size: 14px;
  font-family: inherit;
  resize: vertical;
  background: var(--card-bg);
  color: var(--text);
  box-sizing: border-box;
}
.qform__input:focus {
  outline: none;
  border-color: var(--accent);
}
.qform__actions {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
}
.qform__cancel {
  border: none;
  background: transparent;
  padding: 4px 0;
  font-size: 13px;
  color: var(--accent);
  cursor: pointer;
}
.qform__cancel:disabled {
  color: var(--text-faint);
  cursor: not-allowed;
}
.qform__submit {
  border: none;
  border-radius: 8px;
  background: var(--btn-primary-bg);
  color: var(--btn-primary-text);
  padding: 8px 16px;
  font-size: 13px;
  cursor: pointer;
}
.qform__submit:hover:not(:disabled) {
  background: var(--btn-primary-hover);
}
.qform__submit:disabled {
  opacity: 0.45;
  cursor: not-allowed;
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

/* ---- <768 触屏档（P10-06）：选项整行可点、提交与取消各占 44px ---- */
@media (max-width: 767px) {
  .qform {
    margin: 0 12px 8px;
    padding: 12px 14px 10px;
  }
  .qform__choices {
    flex-direction: column;
    gap: 0;
  }
  .qform__choice {
    min-height: var(--touch-target);
    padding: 6px 0;
  }
  .qform__choice input {
    width: 18px;
    height: 18px;
  }
  .qform__actions {
    flex-wrap: wrap;
  }
  .qform__submit {
    min-height: var(--touch-target);
    padding: 10px 18px;
    font-size: 14px;
  }
  .qform__cancel {
    min-height: var(--touch-target);
    font-size: 14px;
  }
}
</style>
