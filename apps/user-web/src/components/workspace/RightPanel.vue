<script setup lang="ts">
/**
 * 右侧工作区：默认关闭，展开后 320～640px 可拖拽调宽（初值 400）。
 * 首版承载技能制作场景（流程/修改/校验 + 保存/试运行，后续阶段接入）；
 * 日常对话保持收起，正文居中阅读。用户主动关闭后不因状态更新自动打开。
 */
import { computed, onBeforeUnmount, ref } from 'vue'
import { useChatStore } from '../../stores/chat'

const chat = useChatStore()
const tab = ref<'flow' | 'changes' | 'checks'>('flow')

const widthStyle = computed(() => ({
  width: `${chat.workspaceWidth}px`,
  flex: 'none',
}))

let dragging = false

function onPointerMove(event: PointerEvent): void {
  if (!dragging) return
  // 面板在右侧：向左拖增宽
  const next = window.innerWidth - event.clientX
  chat.workspaceWidth = Math.min(640, Math.max(320, next))
}

function onPointerUp(): void {
  dragging = false
  document.body.style.cursor = ''
  document.body.style.userSelect = ''
}

function startResize(event: PointerEvent): void {
  dragging = true
  // 指针捕获：快速拖动移出把手时仍持续收到 move/up
  ;(event.currentTarget as HTMLElement).setPointerCapture(event.pointerId)
  document.body.style.cursor = 'col-resize'
  document.body.style.userSelect = 'none'
  event.preventDefault()
}

function onClose(): void {
  chat.workspaceOpen = false
}

defineExpose({ onPointerMove, onPointerUp })

onBeforeUnmount(onPointerUp)
</script>

<template>
  <aside class="workspace" :style="widthStyle" aria-label="工作区">
    <div
      class="workspace__resizer"
      role="separator"
      aria-orientation="vertical"
      aria-label="调整工作区宽度"
      tabindex="0"
      @pointerdown="startResize"
      @pointermove="onPointerMove"
      @pointerup="onPointerUp"
      @pointercancel="onPointerUp"
      @keydown.prevent.arrow-left="chat.workspaceWidth = Math.min(640, chat.workspaceWidth + 16)"
      @keydown.prevent.arrow-right="chat.workspaceWidth = Math.max(320, chat.workspaceWidth - 16)"
    ></div>
    <header class="workspace__header">
      <div class="workspace__title-group">
        <span class="workspace__title">工作区</span>
        <span class="workspace__subtitle">技能制作时在此预览</span>
      </div>
      <button type="button" class="workspace__close" title="收起工作区" aria-label="收起工作区" @click="onClose">
        <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.9" stroke-linecap="round" aria-hidden="true">
          <path d="m9 6 6 6-6 6" />
        </svg>
      </button>
    </header>
    <nav class="workspace__tabs" role="tablist" aria-label="工作区视图">
      <button
        v-for="item in [{ key: 'flow', label: '流程' }, { key: 'changes', label: '修改' }, { key: 'checks', label: '校验' }] as const"
        :key="item.key"
        type="button"
        role="tab"
        class="workspace__tab"
        :class="{ 'workspace__tab--active': tab === item.key }"
        :aria-selected="tab === item.key"
        @click="tab = item.key"
      >
        {{ item.label }}
      </button>
    </nav>
    <div class="workspace__body">
      <div class="workspace__placeholder">
        <p class="workspace__hint-title">
          {{ tab === 'flow' ? '暂无技能草稿' : tab === 'changes' ? '暂无修改记录' : '暂无校验结果' }}
        </p>
        <p class="workspace__hint-text">
          在对话中让助手制作或修改技能后，这里会展示{{ tab === 'flow' ? '流程预览（查询、条件、用户交互、输出四类节点）' : tab === 'changes' ? '相对上次草稿的变化' : '每个校验问题对应的节点与原因' }}。
        </p>
      </div>
    </div>
    <footer class="workspace__footer">
      <span class="workspace__footer-hint">保存与试运行操作将在技能制作阶段接入</span>
    </footer>
  </aside>
</template>

<style scoped>
.workspace {
  display: flex;
  flex-direction: column;
  background: #ffffff;
  border-left: 1px solid #ececef;
  position: relative;
  min-width: 320px;
  min-height: 0;
}
.workspace__resizer {
  position: absolute;
  left: -3px;
  top: 0;
  bottom: 0;
  width: 7px;
  cursor: col-resize;
  z-index: 5;
}
.workspace__resizer:focus-visible {
  outline: 2px solid #2563eb;
  outline-offset: 1px;
  border-radius: 4px;
}
.workspace__header {
  flex: none;
  height: 48px;
  display: flex;
  align-items: center;
  justify-content: space-between;
  padding: 0 10px 0 16px;
  border-bottom: 1px solid #ececef;
}
.workspace__title-group {
  display: flex;
  align-items: baseline;
  gap: 8px;
  min-width: 0;
}
.workspace__title {
  font-size: 14px;
  font-weight: 600;
  color: #1f2937;
}
.workspace__subtitle {
  font-size: 12px;
  color: #9ca3af;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}
.workspace__close {
  width: 28px;
  height: 28px;
  display: grid;
  place-items: center;
  border: none;
  border-radius: 7px;
  background: transparent;
  color: #6b7280;
  cursor: pointer;
}
.workspace__close svg {
  width: 16px;
  height: 16px;
}
.workspace__close:hover {
  background: #f3f4f6;
}
.workspace__tabs {
  flex: none;
  display: flex;
  gap: 2px;
  padding: 6px 12px 0;
  border-bottom: 1px solid #ececef;
}
.workspace__tab {
  border: none;
  background: transparent;
  font-size: 13px;
  color: #6b7280;
  padding: 7px 10px 9px;
  cursor: pointer;
  border-bottom: 2px solid transparent;
  margin-bottom: -1px;
}
.workspace__tab--active {
  color: #111827;
  font-weight: 500;
  border-bottom-color: #111827;
}
.workspace__body {
  flex: 1;
  overflow-y: auto;
  min-height: 0;
}
.workspace__placeholder {
  padding: 56px 28px;
  text-align: center;
}
.workspace__hint-title {
  margin: 0 0 8px;
  font-size: 14px;
  font-weight: 500;
  color: #374151;
}
.workspace__hint-text {
  margin: 0;
  font-size: 13px;
  line-height: 1.7;
  color: #9ca3af;
}
.workspace__footer {
  flex: none;
  padding: 10px 16px;
  border-top: 1px solid #ececef;
}
.workspace__footer-hint {
  font-size: 12px;
  color: #9ca3af;
}
</style>
