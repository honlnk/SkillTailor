import { defineConfig } from 'vite'
import vue from '@vitejs/plugin-vue'

// 管理台是独立应用（端口 5174），非用户端的 /admin 路由
export default defineConfig({
  plugins: [vue()],
  server: {
    host: '127.0.0.1',
    port: 5174,
    proxy: {
      '/api': {
        target: 'http://127.0.0.1:8000',
        changeOrigin: true,
      },
    },
  },
})
