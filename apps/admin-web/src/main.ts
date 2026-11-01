import { createApp } from 'vue'
import { createPinia } from 'pinia'
import App from './App.vue'
import { router } from './router'
import { install as uiInstall } from '@agent-platform/ui'

createApp(App).use(createPinia()).use(router).use(uiInstall, { appName: 'Agent 平台管理台' }).mount('#app')
