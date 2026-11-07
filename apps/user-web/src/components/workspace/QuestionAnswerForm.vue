<script setup lang="ts">
/**
 * 类型化问题作答表单（F4/问题 1/22/R-01）：对话操作区与运行记录页共用。
 *
 * 按 kind + response_schema 选择控件，答案保持 JSON 类型（服务端按声明
 * 重校验，"12" 不再隐式当数字）：
 * - selection/choice：items 值/文案对——显示文案、提交内部值；旧数据只有
 *   choices 纯字符串时回退显示自身（文案=值）；
 * - text/information：文本域（≤2000 字符）；
 * - integer/number：数字输入（integer 额外校验整数）；
 * - boolean：是/否两个选项，均不预选；
 * - object/array：JSON 文本域 + 语法与顶层类型校验；
 * - confirmation：动作摘要卡片（动作名/参数/内容指纹）+「确认执行」「拒绝」
 *   两个动作，均不预选；历史问题缺动作快照只读展示，禁止执行确认。
 * 重复提交与冲突由后端裁决，本组件只负责收集与校验，不自行推进流程。
 */
import { computed, ref } from 'vue'
import type { JsonAnswerValue, QuestionAction, QuestionOptionItem } from '@agent-platform/api-client'

/** 三面同构的问题输入：快照/详情/事件任一来源裁剪出的最小结构。 */
export interface QuestionFormInput {
  kind: string
  question: string
  options?: { choices?: string[]; items?: QuestionOptionItem[] } | Record<string, unknown> | null
  response_schema?: Record<string, unknown> | null
  action?: QuestionAction | null
}

const props = withDefaults(defineProps<{
  question: QuestionFormInput
  disabled?: boolean
  submitLabel?: string
  showCancel?: boolean
  cancelLabel?: string
  stopping?: boolean
}>(), {
  disabled: false,
  submitLabel: '提交并继续',
  showCancel: false,
  cancelLabel: '取消运行',
  stopping: false,
})

const emit = defineEmits<{ submit: [answer: JsonAnswerValue]; cancel: [] }>()

const radioValue = ref<string | null>(null)
const textValue = ref('')
const numberValue = ref('')
const jsonError = ref<string | null>(null)

const schemaType = computed<string | null>(() => {
  const t = props.question.response_schema?.type
  return typeof t === 'string' ? t : null
})

const items = computed<QuestionOptionItem[]>(() => {
  const list = props.question.options?.items
  return Array.isArray(list) && list.length > 0 ? list : []
})
const choices = computed<string[]>(() => {
  const list = props.question.options?.choices
  return Array.isArray(list) && list.length > 0 ? list : []
})
/** items 优先；旧数据回退 choices（文案=值）。 */
const selectable = computed<QuestionOptionItem[]>(() => {
  if (items.value.length > 0) return items.value
  return choices.value.map((value) => ({ value, label: value }))
})

const isConfirmation = computed(() => props.question.kind === 'confirmation')

const control = computed<'confirmation' | 'choice' | 'boolean' | 'number' | 'json' | 'text'>(() => {
  if (isConfirmation.value) return 'confirmation'
  if (selectable.value.length > 0
    && (props.question.kind === 'selection' || props.question.kind === 'choice'
      || schemaType.value === 'string')) return 'choice'
  if (schemaType.value === 'boolean') return 'boolean'
  if (schemaType.value === 'integer' || schemaType.value === 'number') return 'number'
  if (schemaType.value === 'object' || schemaType.value === 'array') return 'json'
  return 'text'
})

function validate(): { ok: boolean; answer?: JsonAnswerValue; error?: string } {
  switch (control.value) {
    case 'confirmation':
      if (radioValue.value === null) return { ok: false, error: '请选择确认或拒绝' }
      return { ok: true, answer: radioValue.value === 'true' }
    case 'choice':
      if (radioValue.value === null) return { ok: false, error: '请选择一项' }
      return { ok: true, answer: radioValue.value }
    case 'boolean':
      if (radioValue.value === null) return { ok: false, error: '请选择是或否' }
      return { ok: true, answer: radioValue.value === 'true' }
    case 'number': {
      // type="number" 的 v-model 会把值转成数字：统一转回字符串再校验
      const raw = String(numberValue.value ?? '').trim()
      if (!raw) return { ok: false, error: '请填写数字' }
      const parsed = Number(raw)
      if (!Number.isFinite(parsed)) return { ok: false, error: '请填写合法数字' }
      if (schemaType.value === 'integer' && !Number.isInteger(parsed)) {
        return { ok: false, error: '请填写整数' }
      }
      return { ok: true, answer: parsed }
    }
    case 'json': {
      const raw = textValue.value.trim()
      if (!raw) return { ok: false, error: '请填写 JSON 内容' }
      let parsed: unknown
      try {
        parsed = JSON.parse(raw)
      } catch {
        return { ok: false, error: 'JSON 格式不合法，请检查后重试' }
      }
      if (schemaType.value === 'object' && (parsed === null || Array.isArray(parsed) || typeof parsed !== 'object')) {
        return { ok: false, error: '内容必须是 JSON 对象（{...}）' }
      }
      if (schemaType.value === 'array' && !Array.isArray(parsed)) {
        return { ok: false, error: '内容必须是 JSON 数组（[...]）' }
      }
      return { ok: true, answer: parsed as JsonAnswerValue }
    }
    default:
      if (!textValue.value.trim()) return { ok: false, error: '请填写答案' }
      return { ok: true, answer: textValue.value.trim() }
  }
}

const canSubmit = computed(() => {
  if (props.disabled) return false
  if (control.value === 'confirmation') return true // 确认/拒绝两动作都可直接点
  return validate().ok
})

const numberInvalid = computed(() => {
  const raw = String(numberValue.value ?? '').trim()
  if (control.value !== 'number' || !raw) return null
  const parsed = Number(raw)
  if (!Number.isFinite(parsed)) return '请填写合法数字'
  if (schemaType.value === 'integer' && !Number.isInteger(parsed)) return '请填写整数'
  return null
})

function submit(): void {
  if (props.disabled) return
  const result = validate()
  if (!result.ok) {
    if (control.value === 'json') jsonError.value = result.error ?? null
    return
  }
  jsonError.value = null
  emit('submit', result.answer as JsonAnswerValue)
}

function shortHash(hash: string): string {
  return hash.length > 12 ? `${hash.slice(0, 12)}…` : hash
}
</script>

<template>
  <section class="qaform" aria-label="问题作答">
    <p class="qaform__text">{{ question.question }}</p>

    <!-- 确认动作：摘要卡片 + 确认/拒绝（不预选） -->
    <template v-if="control === 'confirmation'">
      <div v-if="question.action" class="qaform__action" aria-label="待确认动作">
        <div class="qaform__action-name">
          动作：<code>{{ question.action.name }}</code>
          <span class="qaform__hash" :title="question.action.content_hash">
            内容指纹 {{ shortHash(question.action.content_hash) }}
          </span>
        </div>
        <pre class="qaform__params">{{ JSON.stringify(question.action.params, null, 2) }}</pre>
        <p class="qaform__hint">请核对以上参数——确认后按此内容执行，指纹用于事后对账。</p>
        <div class="qaform__confirm" role="group" aria-label="确认动作">
          <button
            type="button"
            class="qaform__confirm-yes"
            :disabled="disabled"
            @click="radioValue = 'true'; submit()"
          >确认执行</button>
          <button
            type="button"
            class="qaform__confirm-no"
            :disabled="disabled"
            @click="radioValue = 'false'; submit()"
          >拒绝</button>
        </div>
      </div>
      <template v-else>
        <p class="qaform__legacy" role="note">
          该确认问题为历史数据，缺少动作快照，无法执行确认；可拒绝或停止运行。
        </p>
        <div class="qaform__confirm" role="group" aria-label="历史确认问题">
          <button
            type="button"
            class="qaform__confirm-no"
            :disabled="disabled"
            @click="radioValue = 'false'; submit()"
          >拒绝</button>
        </div>
      </template>
    </template>

    <!-- 选项：显示文案、提交内部值（items 优先，旧 choices 回退） -->
    <div v-else-if="control === 'choice'" class="qaform__choices" role="radiogroup" :aria-label="question.question">
      <label v-for="item in selectable" :key="item.value" class="qaform__choice">
        <input v-model="radioValue" type="radio" name="qaform-choice" :value="item.value" />
        <span>{{ item.label }}</span>
      </label>
    </div>

    <!-- 布尔：是/否均不预选 -->
    <div v-else-if="control === 'boolean'" class="qaform__choices" role="radiogroup" :aria-label="question.question">
      <label class="qaform__choice">
        <input v-model="radioValue" type="radio" name="qaform-bool" value="true" />
        <span>是</span>
      </label>
      <label class="qaform__choice">
        <input v-model="radioValue" type="radio" name="qaform-bool" value="false" />
        <span>否</span>
      </label>
    </div>

    <!-- 数字：integer/number -->
    <template v-else-if="control === 'number'">
      <input
        v-model="numberValue"
        class="qaform__input"
        type="number"
        inputmode="decimal"
        :step="schemaType === 'integer' ? 1 : 'any'"
        aria-label="填写数字"
        placeholder="填写数字"
      />
      <p v-if="numberInvalid" class="qaform__error">{{ numberInvalid }}</p>
    </template>

    <!-- 对象/数组：JSON 文本域 + 校验 -->
    <template v-else-if="control === 'json'">
      <textarea
        v-model="textValue"
        class="qaform__input qaform__input--mono"
        rows="4"
        :placeholder="schemaType === 'array' ? '[ … ] JSON 数组' : '{ … } JSON 对象'"
        aria-label="填写 JSON"
        spellcheck="false"
      ></textarea>
      <p v-if="jsonError" class="qaform__error" role="alert">{{ jsonError }}</p>
    </template>

    <!-- 文本（缺省） -->
    <textarea
      v-else
      v-model="textValue"
      class="qaform__input"
      rows="2"
      maxlength="2000"
      placeholder="输入补充信息"
      aria-label="补充信息"
    ></textarea>

    <div v-if="control !== 'confirmation'" class="qaform__actions">
      <button
        v-if="showCancel"
        type="button"
        class="qaform__cancel"
        :disabled="disabled || stopping"
        @click="emit('cancel')"
      >
        {{ stopping ? '正在停止…' : cancelLabel }}
      </button>
      <span v-else></span>
      <button type="button" class="qaform__submit" :disabled="!canSubmit" @click="submit">
        {{ submitLabel }}
      </button>
    </div>
  </section>
</template>

<style scoped>
.qaform__text {
  margin: 0 0 8px;
  font-size: 14.5px;
  line-height: 1.6;
  color: var(--text);
  white-space: pre-wrap;
  word-break: break-word;
}
.qaform__action {
  border: 1px solid var(--border);
  border-radius: 10px;
  padding: 10px 12px;
  margin-bottom: 10px;
  background: var(--panel-bg);
}
.qaform__action-name {
  display: flex;
  align-items: center;
  gap: 10px;
  flex-wrap: wrap;
  font-size: 13px;
  color: var(--text);
}
.qaform__action-name code {
  font-size: 13px;
  color: var(--accent);
}
.qaform__hash {
  font-size: 12px;
  color: var(--text-faint);
  word-break: break-all;
}
.qaform__params {
  margin: 8px 0 0;
  padding: 8px 10px;
  border-radius: 8px;
  background: var(--card-bg);
  border: 1px solid var(--border);
  max-height: 180px;
  overflow: auto;
  font-size: 12px;
  line-height: 1.5;
  color: var(--text);
  white-space: pre-wrap;
  word-break: break-all;
}
.qaform__hint {
  margin: 8px 0 0;
  font-size: 12px;
  color: var(--text-faint);
}
.qaform__legacy {
  margin: 0 0 10px;
  font-size: 13px;
  line-height: 1.6;
  color: var(--warn-badge-text);
  background: var(--warn-badge-bg);
  border-radius: 8px;
  padding: 8px 12px;
}
.qaform__confirm {
  display: flex;
  gap: 10px;
  flex-wrap: wrap;
}
.qaform__confirm-yes,
.qaform__confirm-no {
  border: none;
  border-radius: 8px;
  padding: 8px 18px;
  font-size: 13px;
  cursor: pointer;
  min-height: 36px;
}
.qaform__confirm-yes {
  background: var(--btn-primary-bg);
  color: var(--btn-primary-text);
}
.qaform__confirm-yes:hover:not(:disabled) {
  background: var(--btn-primary-hover);
}
.qaform__confirm-no {
  background: var(--hover-bg);
  color: var(--text);
  border: 1px solid var(--border);
}
.qaform__confirm-no:hover:not(:disabled) {
  background: var(--border);
}
.qaform__confirm button:disabled {
  opacity: 0.45;
  cursor: not-allowed;
}
.qaform__choices {
  display: flex;
  flex-wrap: wrap;
  gap: 8px 22px;
  margin: 2px 0 10px;
}
.qaform__choice {
  display: flex;
  align-items: center;
  gap: 8px;
  font-size: 14px;
  color: var(--text);
  cursor: pointer;
}
.qaform__choice input {
  accent-color: var(--accent);
  margin: 0;
}
.qaform__input {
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
.qaform__input--mono {
  font-family: ui-monospace, SFMono-Regular, Menlo, monospace;
  font-size: 13px;
}
.qaform__input:focus {
  outline: none;
  border-color: var(--accent);
}
.qaform__actions {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
}
.qaform__cancel {
  border: none;
  background: transparent;
  padding: 4px 0;
  font-size: 13px;
  color: var(--accent);
  cursor: pointer;
}
.qaform__cancel:disabled {
  color: var(--text-faint);
  cursor: not-allowed;
}
.qaform__submit {
  border: none;
  border-radius: 8px;
  background: var(--btn-primary-bg);
  color: var(--btn-primary-text);
  padding: 8px 16px;
  font-size: 13px;
  cursor: pointer;
}
.qaform__submit:hover:not(:disabled) {
  background: var(--btn-primary-hover);
}
.qaform__submit:disabled {
  opacity: 0.45;
  cursor: not-allowed;
}
.qaform__error {
  margin: -4px 0 8px;
  font-size: 12.5px;
  color: var(--danger-text);
}

/* <768 触屏档：选项整行可点、按钮 44px 触达 */
@media (max-width: 767px) {
  .qaform__choices {
    flex-direction: column;
    gap: 0;
  }
  .qaform__choice {
    min-height: var(--touch-target);
    padding: 6px 0;
  }
  .qaform__choice input {
    width: 18px;
    height: 18px;
  }
  .qaform__confirm button,
  .qaform__submit,
  .qaform__cancel {
    min-height: var(--touch-target);
    font-size: 14px;
  }
}
</style>
