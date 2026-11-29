# SkillTailor 前端镜像：Node 构建 + nginx 托管，WEB_APP 选择用户端或管理台
FROM node:22-alpine AS build
ARG WEB_APP=user-web
WORKDIR /repo

# 先装 workspace 依赖以利用层缓存（npm workspaces 需要各包 package.json 就位）
COPY package.json package-lock.json ./
COPY apps/user-web/package.json apps/user-web/
COPY apps/admin-web/package.json apps/admin-web/
COPY packages/api-client/package.json packages/api-client/
COPY packages/ui/package.json packages/ui/
RUN npm ci

COPY apps apps
COPY packages packages
RUN npm run build --workspace @agent-platform/${WEB_APP}

FROM nginx:1.27-alpine
ARG WEB_APP=user-web
COPY deploy/nginx/web.conf /etc/nginx/conf.d/default.conf
COPY --from=build /repo/apps/${WEB_APP}/dist /usr/share/nginx/html
