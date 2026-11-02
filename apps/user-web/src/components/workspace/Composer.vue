<script setup lang="ts">
/**
 * 输入区（P05-05 子集）：空闲 Enter 发送 / Shift+Enter 换行（输入法组合中的
 * Enter 仅确认候选，不发送）；执行中保留草稿、禁发下一轮；等待回答时说明
 * 当前问题由操作表单提交（P05-06 落地）。停止按钮在 P05-07 接入。
 */
import { computed, nextTick, ref } from 'vue'
import { useChatStore } from '../../stores/chat'

const chat = useChatStore()
const draft = ref('')
const textarea = ref<HTMLTextAreaElement | null>(null)

const canSend = computed(() => chat.composerState === 'idle' && !chat.sending && draft.value.trim().length > 0)

const placeholder = computed(() => {
  if (chat.composerState === 'busy') return '任务执行中…（草稿保留，完成后发送）'
  if (chat.composerState === 'waiting') return '当前问题等待你的回答…'
  return '描述你的任务，例如：查询 30 号订单'
})

const hint = computed(() => {
  if (chat.composerState === 'busy') return '执行中：同会话需等本轮结束（停止操作将在后续接入）'
  if (chat.composerState === 'waiting') return '等待用户输入：请使用问题表单提交答案'
  return 'Enter 发送 · Shift+Enter 换行'
})

function autosize(): void {
  const el = textarea.value
  if (!el) return
  el.style.height = 'auto'
  el.style.height = `${Math.min(el.scrollHeight, 180)}px`
}

function onInput(): void {
  autosize()
}

function onKeydown(event: KeyboardEvent): void {
  // 输入法组合输入时 Enter 只确认候选文字
  if (event.key !== 'Enter' || event.shiftKey || event.isComposing) return
  event.preventDefault()
  void send()
}

async function send(): Promise<void> {
  const content = draft.value.trim()
  if (!content || !canSend.value) return
  const ok = await chat.sendMessage(content)
  if (ok) {
    draft.value = ''
    await nextTick()
    autosize()
  }
}

function fill(example: string): void {
  draft.value = example
  textarea.value?.focus()
  void nextTick(autosize)
}

defineExpose({ fill })
</script>

<template>
  <div class="composer">
    <p v-if="chat.sendError" class="composer__error" role="alert">{{ chat.sendError }}</p>
    <div class="composer__box" :class="{ 'composer__box--blocked': chat.composerState !== 'idle' }">
      <textarea
        ref="textarea"
        v-model="draft"
        class="composer__input"
        :placeholder="placeholder"
        rows="1"
        @input="onInput"
        @keydown="onKeydown"
      ></textarea>
      <div class="composer__bar">
        <span class="composer__hint">{{ hint }}</span>
        <button
          type="button"
          class="composer__send"
          :disabled="!canSend"
          title="发送"
          aria-label="发送"
          @click="send"
        >
          <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">
            <path d="M12 19V5M5 12l7-7 7 7" />
          </svg>
        </button>
      </div>
    </div>
  </div>
</template>

<style scoped>
.composer {
  width: 100%;
  max-width: 760px;
  margin: 0 auto;
  padding: 8px 16px 18px;
  box-sizing: border-box;
}
.composer__error {
  margin: 0 0 8px;
  font-size: 13px;
  color: #b91c1c;
}
.composer__box {
  background: #ffffff;
  border: 1px solid #e5e7eb;
  border-radius: 16px;
  padding: 10px 12px 8px;
  box-shadow: 0 2px 10px rgba(0, 0, 0, 0.04);
  transition: border-color 0.15s ease;
}
.composer__box:focus-within {
  border-color: #c7c9d1;
}
.composer__box--blocked {
  background: #fafafa;
}
.composer__input {
  display: block;
  width: 100%;
  border: none;
  outline: none;
  resize: none;
  background: transparent;
  font: inherit;
  font-size: 15px;
  line-height: 1.6;
  color: #1f2937;
  padding: 2px 2px 6px;
  max-height: 180px;
  box-sizing: border-box;
}
.composer__input::placeholder {
  color: #9ca3af;
}
.composer__bar {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
}
.composer__hint {
  font-size: 12px;
  color: #9ca3af;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}
.composer__send {
  flex: none;
  width: 32px;
  height: 32px;
  border: none;
  border-radius: 50%;
  background: #171717;
  color: #ffffff;
  display: grid;
  place-items: center;
  cursor: pointer;
}
.composer__send svg {
  width: 16px;
  height: 16px;
}
.composer__send:disabled {
  background: #d4d4d8;
  cursor: default;
}
</style>
