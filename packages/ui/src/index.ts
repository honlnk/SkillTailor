/** 共享 UI 包：两个前端共用的基础组件与样式变量（P10-05 起含主题令牌与切换）。 */
import './styles/theme.css'
import type { App } from 'vue'
import AppFrame from './components/AppFrame.vue'
import PageHeader from './components/PageHeader.vue'
import EmptyState from './components/EmptyState.vue'
import AppButton from './components/AppButton.vue'
import StatusTag from './components/StatusTag.vue'

export { AppFrame, PageHeader, EmptyState, AppButton, StatusTag }
export { initTheme, toggleTheme, currentTheme, systemTheme } from './theme'
export type { ThemeName } from './theme'
export { useViewport, viewportName } from './viewport'
export type { ViewportName } from './viewport'

export interface PlatformInstallOptions {
  appName: string
}

/** P00 仅注册组件；样式与布局细节在后续阶段补充。 */
export function install(app: App, _options: PlatformInstallOptions): void {
  app.component('AppFrame', AppFrame)
  app.component('PageHeader', PageHeader)
  app.component('EmptyState', EmptyState)
  app.component('AppButton', AppButton)
  app.component('StatusTag', StatusTag)
}
