/**
 * P10-06 主从页抽屉（技能/仓库/运行）：列表抽屉 + 窄屏导航抽屉。
 *
 * ≥1024 列表常驻；<1024 列表收起为抽屉（配遮罩与"列表"入口），选中条目后
 * 自动关闭回到详情。Esc 关闭；视口放宽后复位，避免再次变窄时莫名打开。
 *
 * <768 图标导航也让位给内容（ui-design.md：768px 以下导航采用抽屉），
 * 由列表头/详情条的入口打开，关闭后焦点回到打开它的按钮。
 */
import { nextTick, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import { useViewport } from '@agent-platform/ui'

export function useListDrawer() {
  const viewport = useViewport()
  const listOpen = ref(false)
  const navOpen = ref(false)
  /** 打开导航抽屉的按钮（可能是列表头也可能是详情条，按实际点击记）。 */
  let navTrigger: HTMLElement | null = null

  function openList(): void {
    navOpen.value = false
    listOpen.value = true
  }

  function closeList(): void {
    listOpen.value = false
  }

  function openNav(event?: Event): void {
    const target = event?.currentTarget
    navTrigger = target instanceof HTMLElement ? target : null
    listOpen.value = false
    navOpen.value = true
  }

  function closeNav(): void {
    if (!navOpen.value) return
    navOpen.value = false
    const trigger = navTrigger
    navTrigger = null
    void nextTick(() => trigger?.focus())
  }

  /** 遮罩点击：导航在最上层时先关它。 */
  function closeOverlay(): void {
    if (navOpen.value) {
      closeNav()
      return
    }
    closeList()
  }

  function onKeydown(event: KeyboardEvent): void {
    if (event.key !== 'Escape') return
    if (navOpen.value) {
      closeNav()
      return
    }
    closeList()
  }

  onMounted(() => window.addEventListener('keydown', onKeydown))
  onBeforeUnmount(() => window.removeEventListener('keydown', onKeydown))
  watch(
    () => viewport.isNarrow.value,
    (narrow) => {
      if (!narrow) {
        listOpen.value = false
        navOpen.value = false
      }
    },
  )

  return { viewport, listOpen, navOpen, openList, closeList, openNav, closeOverlay }
}
