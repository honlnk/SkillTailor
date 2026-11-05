import { createRouter, createWebHistory } from 'vue-router'
import { useSessionStore } from '../stores/session'

// P03-06：管理台登录页 + 受保护路由 + 刷新恢复（/api/admin/me 用途正确，
// 与用户端 Cookie 并存时互不串扰）；must_reset_password 强制先改密。
// P09-01：AdminShell 承载侧边导航与退出登录，四个业务模块 + 改密页挂在
// 布局下；根路径重定向到模型配置（独立管理台不再有「首页」聚合页）。
// P09-07：新增审计日志（管理端写操作留痕只读页），挂同一布局。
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
      component: () => import('../components/AdminShell.vue'),
      meta: { requiresAuth: true },
      children: [
        { path: '', redirect: { name: 'admin-providers' } },
        {
          path: 'providers',
          name: 'admin-providers',
          component: () => import('../views/ProvidersView.vue'),
        },
        {
          path: 'usage',
          name: 'admin-usage',
          component: () => import('../views/UsageView.vue'),
        },
        {
          path: 'repository',
          name: 'admin-repository',
          component: () => import('../views/RepositoryView.vue'),
        },
        {
          path: 'users',
          name: 'admin-users',
          component: () => import('../views/UsersView.vue'),
        },
        {
          path: 'audit',
          name: 'admin-audit',
          component: () => import('../views/AuditView.vue'),
        },
      ],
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
    return session.user.must_reset_password ? { name: 'change-password' } : { name: 'admin-providers' }
  }
  if (to.name !== 'change-password' && session.user?.must_reset_password) {
    return { name: 'change-password' }
  }
  return true
})
