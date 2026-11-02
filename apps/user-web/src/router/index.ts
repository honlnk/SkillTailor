import { createRouter, createWebHistory } from 'vue-router'
import { useSessionStore } from '../stores/session'

// P03-06：登录页 + 受保护路由 + 刷新恢复（/api/user/me 用途正确）；
// must_reset_password 强制先改密。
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
      name: 'home',
      component: () => import('../views/HomeView.vue'),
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
    return session.user.must_reset_password ? { name: 'change-password' } : { name: 'home' }
  }
  if (to.name !== 'change-password' && session.user?.must_reset_password) {
    return { name: 'change-password' }
  }
  return true
})
