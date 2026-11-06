/**
 * P10-05 主题切换：data-theme 挂在 <html>，偏好持久化到 localStorage。
 *
 * 解析顺序：已保存偏好 → 系统 prefers-color-scheme → 浅色。
 * 未显式选择时跟随系统（系统切换实时生效，选择后以保存值为准）。
 */

export type ThemeName = 'light' | 'dark'

const STORAGE_KEY = 'ui-theme'
const MEDIA_QUERY = '(prefers-color-scheme: dark)'

function readStored(): ThemeName | null {
  try {
    const saved = window.localStorage.getItem(STORAGE_KEY)
    return saved === 'light' || saved === 'dark' ? saved : null
  } catch {
    return null // 隐私模式等存储不可用：退回系统偏好
  }
}

function writeStored(theme: ThemeName): void {
  try {
    window.localStorage.setItem(STORAGE_KEY, theme)
  } catch {
    /* 存储不可用时仅本次会话生效 */
  }
}

function apply(theme: ThemeName): void {
  document.documentElement.dataset.theme = theme
}

/** 系统当前偏好（无保存值时使用）。 */
export function systemTheme(): ThemeName {
  return window.matchMedia(MEDIA_QUERY).matches ? 'dark' : 'light'
}

/** 当前生效主题（以 <html> data-theme 为准）。 */
export function currentTheme(): ThemeName {
  return document.documentElement.dataset.theme === 'dark' ? 'dark' : 'light'
}

/** 初始化：保存值优先，否则跟随系统；返回生效主题。 */
export function initTheme(): ThemeName {
  const theme = readStored() ?? systemTheme()
  apply(theme)
  return theme
}

/** 切换并持久化；返回切换后的主题。 */
export function toggleTheme(): ThemeName {
  const next: ThemeName = currentTheme() === 'dark' ? 'light' : 'dark'
  apply(next)
  writeStored(next)
  return next
}
