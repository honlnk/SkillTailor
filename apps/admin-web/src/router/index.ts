import { createRouter, createWebHistory } from 'vue-router'
import { useSessionStore } from '../stores/session'

// P03-06：管理台登录页 + 受保护路由 + 刷新恢复（/api/admin/me 用途正确，
// 与用户端 Cookie 并存时互不串扰）；must_reset_password 强制先改密。
export const router = createRouter({
  history: createWebHistory(),
  routes: [
    {
      path: '/login',
      name: 'login',
      component: () => import('../views/LoginView.vue'),
    },
    {
      path: '/change-password',
      name: 'change-password',
      component: () => import('../views/ChangePasswordView.vue'),
      meta: { requiresAuth: true },
    },
    {
      path: '/',
      name: 'admin-home',
      component: () => import('../views/AdminHomeView.vue'),
      meta: { requiresAuth: true },
    },
    {
      path: '/providers',
      name: 'admin-providers',
      component: () => import('../views/ProvidersView.vue'),
      meta: { requiresAuth: true },
    },
    {
      path: '/repository',
      name: 'admin-repository',
      component: () => import('../views/RepositoryView.vue'),
      meta: { requiresAuth: true },
    },
    {
      path: '/:pathMatch(.*)*',
      name: 'not-found',
      component: () => import('../views/NotFoundView.vue'),
    },
  ],
})

router.beforeEach(async (to) => {
  const session = useSessionStore()
  if (!session.restored) {
    await session.restore()
  }
  if (to.meta.requiresAuth && !session.user) {
    return { name: 'login', query: { next: to.fullPath } }
  }
  if (to.name === 'login' && session.user) {
    return session.user.must_reset_password ? { name: 'change-password' } : { name: 'admin-home' }
  }
  if (to.name !== 'change-password' && session.user?.must_reset_password) {
    return { name: 'change-password' }
  }
  return true
})
