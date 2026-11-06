<script setup lang="ts">
/**
 * 技能成果入口卡片（P07-03）：对话中创建/修改技能后，在该运行的过程组后
 * 展示成果入口——名称、草稿或个人修订状态、查看入口（打开右侧工作区）。
 * 纯展示 + store 动作，数据来自 skill_updated 事件的最新视图。
 */
import { computed } from 'vue'
import type { SkillArtifact } from '../../stores/chat'
import { useChatStore } from '../../stores/chat'

const props = defineProps<{ artifact: SkillArtifact }>()
const chat = useChatStore()

const ACTION_LABELS: Record<SkillArtifact['action'], string> = {
  create: '已创建',
  save_draft: '已存草稿',
  save_revision: '已保存修订',
}

const stateLabel = computed(() => {
  if (props.artifact.revision_no !== undefined) {
    return `个人修订 ${props.artifact.revision_no}`
  }
  return '未保存草稿'
})

const isDraft = computed(() => props.artifact.revision_no === undefined)

function open(): void {
  chat.openSkillWorkspace(props.artifact.skill_id)
}
</script>

<template>
  <div class="artifact" :class="{ 'artifact--draft': isDraft }">
    <span class="artifact__icon" aria-hidden="true">
      <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round">
        <path d="M4 7a2 2 0 0 1 2-2h4l2 2h6a2 2 0 0 1 2 2v8a2 2 0 0 1-2 2H6a2 2 0 0 1-2-2V7Z" />
        <path d="m9 13 2 2 4-4" />
      </svg>
    </span>
    <div class="artifact__main">
      <div class="artifact__head">
        <span class="artifact__name" :title="artifact.name">{{ artifact.name }}</span>
        <span class="artifact__state" :class="isDraft ? 'artifact__state--draft' : 'artifact__state--saved'">
          {{ stateLabel }}
        </span>
      </div>
      <p class="artifact__text">{{ ACTION_LABELS[artifact.action] }}技能，可在右侧查看流程、修改与校验。</p>
    </div>
    <button type="button" class="artifact__open" @click="open">
      查看技能
      <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">
        <path d="m9 6 6 6-6 6" />
      </svg>
    </button>
  </div>
</template>

<style scoped>
.artifact {
  display: flex;
  align-items: center;
  gap: 12px;
  margin: 6px 0 16px;
  padding: 12px 14px;
  border: 1px solid var(--border);
  border-radius: 12px;
  background: var(--panel-bg);
}
.artifact--draft {
  border-color: var(--notice-border);
  background: var(--notice-bg);
}
.artifact__icon {
  flex: none;
  width: 34px;
  height: 34px;
  display: grid;
  place-items: center;
  border-radius: 9px;
  background: var(--accent-bg);
  color: var(--accent);
}
.artifact__icon svg {
  width: 18px;
  height: 18px;
}
.artifact--draft .artifact__icon {
  background: var(--warn-badge-bg);
  color: var(--warn-badge-text);
}
.artifact__main {
  flex: 1;
  min-width: 0;
}
.artifact__head {
  display: flex;
  align-items: center;
  gap: 8px;
  min-width: 0;
}
.artifact__name {
  font-size: 14px;
  font-weight: 600;
  color: var(--text);
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}
.artifact__state {
  flex: none;
  font-size: 12px;
  border-radius: 999px;
  padding: 2px 9px;
}
.artifact__state--saved {
  background: var(--success-bg);
  color: var(--success-text);
}
.artifact__state--draft {
  background: var(--warn-badge-bg);
  color: var(--warn-badge-text);
}
.artifact__text {
  margin: 4px 0 0;
  font-size: 12.5px;
  line-height: 1.6;
  color: var(--text-secondary);
}
.artifact__open {
  flex: none;
  display: flex;
  align-items: center;
  gap: 3px;
  border: 1px solid var(--border);
  border-radius: 8px;
  background: var(--card-bg);
  color: var(--text);
  font-size: 13px;
  padding: 7px 10px;
  cursor: pointer;
}
.artifact__open svg {
  width: 13px;
  height: 13px;
}
.artifact__open:hover {
  border-color: var(--accent);
  color: var(--accent);
}
</style>
