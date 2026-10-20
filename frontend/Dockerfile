# Literag 前端镜像（Next.js 14，standalone 输出）
#
# 三阶段构建：deps（装依赖）→ builder（next build）→ runner（只带产物，镜像更小）

FROM node:20-alpine AS deps
WORKDIR /app
COPY package.json package-lock.json* ./
RUN npm ci || npm install

FROM node:20-alpine AS builder
WORKDIR /app
COPY --from=deps /app/node_modules ./node_modules
COPY . .

# NEXT_PUBLIC_* 在构建期被内联进产物，必须在这里传入
ARG NEXT_PUBLIC_API_BASE="http://localhost:8000/api/v1"
ENV NEXT_PUBLIC_API_BASE_URL=$NEXT_PUBLIC_API_BASE \
    NEXT_TELEMETRY_DISABLED=1

RUN npm run build

FROM node:20-alpine AS runner
WORKDIR /app
ENV NODE_ENV=production \
    NEXT_TELEMETRY_DISABLED=1 \
    PORT=3000

# standalone 产物自带精简 node_modules
COPY --from=builder /app/public ./public
COPY --from=builder /app/.next/standalone ./
COPY --from=builder /app/.next/static ./.next/static

EXPOSE 3000

CMD ["node", "server.js"]
