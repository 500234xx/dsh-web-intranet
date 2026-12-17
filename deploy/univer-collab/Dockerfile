FROM node:22-slim

WORKDIR /app

COPY package.json package-lock.json* ./
RUN npm install --no-audit --no-fund

COPY build-client.mjs server.mjs ./
COPY shared ./shared
COPY client ./client
COPY public ./public

RUN node build-client.mjs && npm prune --omit=dev

RUN mkdir -p /var/lib/univer-collab && chown -R node:node /app /var/lib/univer-collab

USER node

ENV NODE_ENV=production \
    PORT=8095 \
    UNIVER_COLLAB_DATA_DIR=/var/lib/univer-collab

EXPOSE 8095

HEALTHCHECK --interval=5s --timeout=4s --retries=20 \
  CMD node -e "fetch('http://127.0.0.1:' + (process.env.PORT || 8095) + '/healthz').then(r => process.exit(r.ok ? 0 : 1)).catch(() => process.exit(1))"

CMD ["node", "server.mjs"]
