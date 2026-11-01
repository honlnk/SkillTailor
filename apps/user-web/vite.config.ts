import { defineConfig } from 'vite'
import vue from '@vitejs/plugin-vue'

// 后端同源代理：开发模式下转发 /api 到 FastAPI(8000)
export default defineConfig({
  plugins: [vue()],
  server: {
    host: '127.0.0.1',
    port: 5173,
    proxy: {
      '/api': {
        target: 'http://127.0.0.1:8000',
        changeOrigin: true,
      },
    },
  },
})
