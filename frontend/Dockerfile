# ---- Builder (amd64 only)
FROM --platform=linux/amd64 node:24-alpine AS builder
WORKDIR /app
COPY package.json package-lock.json ./
RUN npm ci
COPY . .
# Set by release.yml; baked into the page so you can see which build is live.
ARG APP_VERSION=dev
ARG GIT_SHA=""
ENV APP_VERSION=${APP_VERSION} GIT_SHA=${GIT_SHA} NEXT_TELEMETRY_DISABLED=1
RUN npm run build

# ---- Runtime (multi-arch): only the standalone server and static assets
FROM node:24-alpine
WORKDIR /app
ENV NODE_ENV=production NEXT_TELEMETRY_DISABLED=1 PORT=3000 HOSTNAME=0.0.0.0
RUN addgroup --system --gid 1001 nodejs && adduser --system --uid 1001 nextjs

# standalone output omits static assets and public/, so copy them alongside
COPY --from=builder --chown=nextjs:nodejs /app/.next/standalone ./
COPY --from=builder --chown=nextjs:nodejs /app/.next/static ./.next/static
COPY --from=builder --chown=nextjs:nodejs /app/public ./public

USER nextjs
EXPOSE 3000
CMD ["node", "server.js"]
