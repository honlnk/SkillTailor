import { createRouter, createWebHistory } from 'vue-router'
import { useSessionStore } from '../stores/session'

// P03-06 登录页 + 受保护路由 + 刷新恢复（/api/user/me 用途正确）；
// P05-05 首页进入对话工作区；must_reset_password 强制先改密。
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
      redirect: { name: 'chat' },
    },
    {
      // P05-05：对话工作区（四区布局）；会话 id 进路由，刷新/分享可恢复
      path: '/chat/:conversationId?',
      name: 'chat',
      component: () => import('../views/ChatView.vue'),
      meta: { requiresAuth: true },
    },
    {
      // P07-07：我的技能（列表 + 详情）；选中技能 id 进路由，刷新可恢复
      path: '/skills/:skillId?',
      name: 'skills',
      component: () => import('../views/SkillsView.vue'),
      meta: { requiresAuth: true },
    },
    {
      // P08-08：技能仓库（浏览搜索/版本详情/兼容检查/下载/安装）；
      // 选中共享技能 id 进路由，刷新可恢复
      path: '/repository/:skillId?',
      name: 'repository',
      component: () => import('../views/RepositoryView.vue'),
      meta: { requiresAuth: true },
    },
    {
      // P07-08：运行记录（跨技能列表 + 详情）；选中运行 id 进路由
      path: '/runs/:runId?',
      name: 'runs',
      component: () => import('../views/RunsView.vue'),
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
