<script setup lang="ts">
/**
 * 输入区（P05-05/06/07 子集）：空闲 Enter 发送 / Shift+Enter 换行（输入法组合
 * 中的 Enter 仅确认候选，不发送）；执行中保留草稿并显示停止；正在停止显示
 * 停止中（避免重复取消）；等待回答时答案只经问题表单提交；连接中断保留草稿
 * 并提示恢复（运行状态以服务端恢复结果为准）。
 * P07-09 技能引用：栏内“选择技能”弹层列出本人已启用技能与版本（修订 N /
 * 草稿），选中后输入框上方显示可移除引用标签；随下一条消息以文本引用
 * 携带（发送成功即消耗），不自动运行。
 */
import { computed, nextTick, onBeforeUnmount, ref } from 'vue'
import type { SkillListItem } from '@agent-platform/api-client'
import { useChatStore, skillVersionLabel } from '../../stores/chat'
import { userApi } from '../../lib/api'

const chat = useChatStore()
const draft = ref('')
const textarea = ref<HTMLTextAreaElement | null>(null)

// ---- 技能选择弹层（P07-09）----------------------------------------------
const pickerOpen = ref(false)
const pickerLoading = ref(false)
const pickerError = ref<string | null>(null)
const pickerSkills = ref<SkillListItem[]>([])

/** 仅已启用技能可发起新运行（停用由后端拒绝，前端如实不列出）。 */
const enabledSkills = computed(() => pickerSkills.value.filter((item) => item.status === 'enabled'))
const hasDisabledSkills = computed(() => pickerSkills.value.some((item) => item.status === 'disabled'))

/** 当前已选中的版本（同技能同版本再次点击 = 取消引用）。 */
function isPicked(skillId: string, mode: 'formal' | 'draft'): boolean {
  const current = chat.pendingSkillRef
  return current !== null && current.skill_id === skillId && current.mode === mode
}

async function togglePicker(): Promise<void> {
  pickerOpen.value = !pickerOpen.value
  if (!pickerOpen.value) return
  // 每次打开都重取：对话里可能刚制作/启停过技能
  pickerLoading.value = true
  pickerError.value = null
  try {
    const result = await userApi.listSkills()
    pickerSkills.value = result.skills
  } catch (err) {
    pickerError.value = err instanceof Error ? err.message : '技能清单加载失败'
  } finally {
    pickerLoading.value = false
  }
}

function pickSkill(item: SkillListItem, mode: 'formal' | 'draft'): void {
  if (isPicked(item.skill_id, mode)) {
    chat.pendingSkillRef = null
    pickerOpen.value = false
    return
  }
  chat.pendingSkillRef = {
    skill_id: item.skill_id,
    name: item.name,
    mode,
    revision_no: mode === 'formal' ? item.current_revision_no : null,
    version_label: skillVersionLabel(mode, item.current_revision_no),
  }
  pickerOpen.value = false
}

onBeforeUnmount(() => {
  pickerOpen.value = false
})

const canSend = computed(() => chat.composerState === 'idle' && !chat.sending && draft.value.trim().length > 0)
const canStop = computed(() =>
  (chat.composerState === 'busy' || chat.composerState === 'waiting') && !chat.stopping)
const isStopping = computed(() => chat.composerState === 'stopping')

const placeholder = computed(() => {
  if (isStopping.value) return '正在停止…（等当前节点结束）'
  if (chat.composerState === 'busy') return '任务执行中…（草稿保留，完成后发送）'
  if (chat.composerState === 'waiting') return '当前问题等待你的回答…'
  return '描述你的任务，例如：查询 30 号订单'
})

const hint = computed(() => {
  if (chat.streamDisconnected) return '连接中断：草稿已保留，正在自动重连（运行状态以服务端结果为准）'
  if (isStopping.value) return '停止中：等待后端确认最终状态'
  if (chat.composerState === 'busy') return '执行中：可停止当前任务；同会话需等本轮结束'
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
    <p v-if="chat.stopError" class="composer__error" role="alert">{{ chat.stopError }}</p>
    <p v-if="chat.streamDisconnected" class="composer__notice" role="status">连接中断，正在自动重连…草稿已保留，运行状态以服务端恢复结果为准</p>
    <div class="composer__box" :class="{ 'composer__box--blocked': chat.composerState !== 'idle' }">
      <div v-if="chat.pendingSkillRef" class="composer__refs">
        <span class="composer__ref">
          <span class="composer__ref-name">{{ chat.pendingSkillRef.name }}</span>
          <span class="composer__ref-version">{{ chat.pendingSkillRef.version_label }}</span>
          <button
            type="button"
            class="composer__ref-remove"
            title="移除技能引用"
            aria-label="移除技能引用"
            @click="chat.pendingSkillRef = null"
          >
            <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.2" stroke-linecap="round" aria-hidden="true">
              <path d="M6 6l12 12M18 6 6 18" />
            </svg>
          </button>
        </span>
      </div>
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
        <div class="composer__bar-left">
          <div class="composer__picker-anchor">
            <button
              type="button"
              class="composer__pick"
              :class="{
                'composer__pick--active': pickerOpen || chat.pendingSkillRef !== null,
              }"
              :aria-expanded="pickerOpen"
              @click="togglePicker"
            >
              <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">
                <path d="M12 5v14M5 12h14" />
              </svg>
              <span>选择技能</span>
            </button>
            <div v-if="pickerOpen" class="composer__picker" role="dialog" aria-label="选择技能与版本">
              <p v-if="pickerLoading" class="composer__picker-note">技能清单加载中…</p>
              <p v-else-if="pickerError" class="composer__picker-note composer__picker-note--error" role="alert">{{ pickerError }}</p>
              <p v-else-if="enabledSkills.length === 0" class="composer__picker-note">暂无已启用技能（停用技能不能发起运行）</p>
              <template v-else>
                <ul class="composer__picker-list">
                  <li v-for="item in enabledSkills" :key="item.skill_id" class="composer__picker-row">
                    <span class="composer__picker-name" :title="item.name">{{ item.name }}</span>
                    <span class="composer__picker-versions">
                      <button
                        v-if="item.current_revision_no !== null"
                        type="button"
                        class="composer__picker-version"
                        :class="{ 'composer__picker-version--active': isPicked(item.skill_id, 'formal') }"
                        @click="pickSkill(item, 'formal')"
                      >
                        修订 {{ item.current_revision_no }}
                      </button>
                      <button
                        v-if="item.has_draft"
                        type="button"
                        class="composer__picker-version"
                        :class="{ 'composer__picker-version--active': isPicked(item.skill_id, 'draft') }"
                        @click="pickSkill(item, 'draft')"
                      >
                        草稿
                      </button>
                    </span>
                  </li>
                </ul>
                <p v-if="hasDisabledSkills" class="composer__picker-note">已停用技能不列出：停用后不能发起新运行</p>
              </template>
            </div>
          </div>
          <span class="composer__hint">{{ hint }}</span>
        </div>
        <div class="composer__actions">
          <button
            v-if="canStop"
            type="button"
            class="composer__stop"
            title="停止"
            aria-label="停止当前任务"
            @click="chat.stopConversation()"
          >
            <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">
              <rect x="7" y="7" width="10" height="10" rx="1.5" />
            </svg>
          </button>
          <span v-else-if="isStopping" class="composer__stopping">停止中…</span>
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
  color: var(--danger-text);
}
.composer__notice {
  margin: 0 0 8px;
  font-size: 13px;
  color: var(--notice-text);
}
.composer__box {
  background: var(--card-bg);
  border: 1px solid var(--border);
  border-radius: 16px;
  padding: 10px 12px 8px;
  box-shadow: var(--shadow-soft);
  transition: border-color 0.15s ease;
}
.composer__box:focus-within {
  border-color: var(--border-strong);
}
.composer__box--blocked {
  background: var(--panel-bg);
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
  color: var(--text);
  padding: 2px 2px 6px;
  max-height: 180px;
  box-sizing: border-box;
}
.composer__input::placeholder {
  color: var(--text-faint);
}
.composer__bar {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
}
.composer__bar-left {
  display: flex;
  align-items: center;
  gap: 10px;
  min-width: 0;
}
/* ---- 技能引用标签与选择弹层（P07-09）---- */
.composer__refs {
  display: flex;
  flex-wrap: wrap;
  gap: 6px;
  padding: 0 2px 8px;
}
.composer__ref {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  max-width: 100%;
  border: 1px solid var(--border);
  background: var(--panel-bg);
  border-radius: 8px;
  padding: 3px 6px 3px 10px;
  font-size: 12.5px;
  color: var(--text);
}
.composer__ref-name {
  font-weight: 500;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}
.composer__ref-version {
  flex: none;
  color: var(--text-secondary);
  white-space: nowrap;
}
.composer__ref-remove {
  flex: none;
  width: 18px;
  height: 18px;
  display: grid;
  place-items: center;
  border: none;
  border-radius: 50%;
  background: transparent;
  color: var(--text-faint);
  cursor: pointer;
}
.composer__ref-remove svg {
  width: 11px;
  height: 11px;
}
.composer__ref-remove:hover {
  background: var(--hover-bg-strong);
  color: var(--text);
}
.composer__picker-anchor {
  position: relative;
  flex: none;
}
.composer__pick {
  display: inline-flex;
  align-items: center;
  gap: 5px;
  border: 1px solid var(--border);
  border-radius: 999px;
  background: var(--card-bg);
  padding: 4px 12px;
  font-size: 12.5px;
  color: var(--text-secondary);
  cursor: pointer;
  white-space: nowrap;
}
.composer__pick svg {
  width: 12px;
  height: 12px;
}
.composer__pick:hover {
  border-color: var(--border-strong);
  color: var(--text);
}
.composer__pick--active {
  border-color: var(--text);
  color: var(--text);
}
.composer__picker {
  position: absolute;
  left: 0;
  bottom: calc(100% + 10px);
  width: 340px;
  max-height: 300px;
  overflow-y: auto;
  background: var(--card-bg);
  border: 1px solid var(--border);
  border-radius: 12px;
  box-shadow: var(--shadow-overlay);
  padding: 6px;
  z-index: 50;
}
.composer__picker-note {
  margin: 8px 10px;
  font-size: 12.5px;
  color: var(--text-faint);
}
.composer__picker-note--error {
  color: var(--danger-text);
}
.composer__picker-list {
  list-style: none;
  margin: 0;
  padding: 0;
}
.composer__picker-row {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 10px;
  padding: 7px 8px;
  border-radius: 8px;
}
.composer__picker-row:hover {
  background: var(--panel-bg);
}
.composer__picker-name {
  min-width: 0;
  font-size: 13px;
  color: var(--text);
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}
.composer__picker-versions {
  flex: none;
  display: inline-flex;
  gap: 6px;
}
.composer__picker-version {
  border: 1px solid var(--border);
  border-radius: 999px;
  background: var(--card-bg);
  padding: 3px 10px;
  font-size: 12px;
  color: var(--text-secondary);
  cursor: pointer;
  white-space: nowrap;
}
.composer__picker-version:hover {
  border-color: var(--border-strong);
  color: var(--text);
}
.composer__picker-version--active {
  border-color: var(--text);
  background: var(--btn-primary-bg);
  color: var(--btn-primary-text);
}
.composer__hint {
  font-size: 12px;
  color: var(--text-faint);
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}
.composer__actions {
  flex: none;
  display: flex;
  align-items: center;
  gap: 8px;
}
.composer__stopping {
  font-size: 12px;
  color: var(--warn-badge-text);
  white-space: nowrap;
}
.composer__stop {
  flex: none;
  width: 32px;
  height: 32px;
  border: 1px solid var(--border);
  border-radius: 50%;
  background: var(--card-bg);
  color: var(--danger);
  display: grid;
  place-items: center;
  cursor: pointer;
}
.composer__stop svg {
  width: 14px;
  height: 14px;
}
.composer__stop:hover {
  border-color: var(--danger-border);
  background: var(--danger-bg);
}
.composer__send {
  flex: none;
  width: 32px;
  height: 32px;
  border: none;
  border-radius: 50%;
  background: var(--btn-primary-bg);
  color: var(--btn-primary-text);
  display: grid;
  place-items: center;
  cursor: pointer;
}
.composer__send svg {
  width: 16px;
  height: 16px;
}
.composer__send:disabled {
  background: var(--disabled-bg);
  cursor: default;
}

/* ---- <768 触屏档（P10-06）：按钮放大到 44px，选择弹层不出屏 ---- */
@media (max-width: 767px) {
  .composer {
    padding: 8px 12px 12px;
  }
  .composer__send,
  .composer__stop {
    width: var(--touch-target);
    height: var(--touch-target);
  }
  .composer__send svg {
    width: 18px;
    height: 18px;
  }
  .composer__pick {
    min-height: 32px;
    padding: 6px 12px;
  }
  .composer__picker {
    width: min(340px, calc(100vw - 32px));
  }
  /* 提示文案在窄屏让位给按钮，避免被挤成竖排 */
  .composer__hint {
    display: none;
  }
}
</style>
