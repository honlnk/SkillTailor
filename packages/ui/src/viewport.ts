/**
 * P10-06 响应式断点（ui-design.md §响应式布局）。
 *
 * 断点唯一来源，两前端共用：
 * - wide    ≥1280  四区同时展开，右侧可调宽；
 * - desktop 1024～1279 开右侧时收起分类列表，优先保证对话宽度；
 * - tablet  768～1023  列表/导航收起为可打开面板，详情空间不足用覆盖视图；
 * - mobile  <768    导航抽屉 + 详情全宽视图，触屏目标约 44px。
 *
 * 用单一 resize 监听（应用生命周期内常驻）而非每组件各建 matchMedia：
 * 断点切换是低频事件，共享一个 rAF 节流的监听足够，且避免多个组件状态漂移。
 */
import { computed, ref } from 'vue'

export type ViewportName = 'wide' | 'desktop' | 'tablet' | 'mobile'

function readWidth(): number {
  if (typeof window === 'undefined') return 1280
  return window.innerWidth
}

const width = ref(readWidth())
let bound = false

function bind(): void {
  if (bound || typeof window === 'undefined') return
  bound = true
  // 直接写入：resize 本身已是低频事件，Vue 会合并渲染；不用 rAF 节流——
  // 后台/隐藏标签页里 rAF 可能被暂停，会造成断点状态不刷新（实测踩过）。
  window.addEventListener('resize', () => {
    width.value = readWidth()
  })
}

export function viewportName(value: number): ViewportName {
  if (value >= 1280) return 'wide'
  if (value >= 1024) return 'desktop'
  if (value >= 768) return 'tablet'
  return 'mobile'
}

export function useViewport() {
  bind()
  const name = computed<ViewportName>(() => viewportName(width.value))
  return {
    width,
    name,
    isWide: computed(() => name.value === 'wide'),
    isDesktop: computed(() => name.value === 'desktop'),
    isTablet: computed(() => name.value === 'tablet'),
    isMobile: computed(() => name.value === 'mobile'),
    /** 宽 <1024：列表转抽屉、详情转覆盖视图。 */
    isNarrow: computed(() => name.value === 'tablet' || name.value === 'mobile'),
  }
}
