FROM node:24-slim AS build
WORKDIR /srv
COPY package.json package-lock.json ./
RUN npm ci
COPY . .
# Next.js fixes the /api proxy target at build time
ARG BACKEND_INTERNAL_URL=http://backend:8000
ENV BACKEND_INTERNAL_URL=$BACKEND_INTERNAL_URL NEXT_TELEMETRY_DISABLED=1
RUN npm run build && npm prune --omit=dev

FROM node:24-slim
WORKDIR /srv
ENV NODE_ENV=production NEXT_TELEMETRY_DISABLED=1
COPY --from=build --chown=node:node /srv ./
USER node
EXPOSE 3000
# Inside the container it has to listen on all addresses; docker-compose.yml keeps the port on this computer
CMD ["npx", "next", "start", "-H", "0.0.0.0", "--port", "3000"]
