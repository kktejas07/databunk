# Databunk web image: expo export -> static files served by nginx
FROM node:22-bookworm-slim AS build

ENV CI=1 \
    EXPO_NO_TELEMETRY=1

WORKDIR /app

COPY package.json package-lock.json ./
RUN npm ci

COPY . .

# Baked into the bundle at build time. "/api" means "same origin",
# which nginx proxies to the API container.
ARG EXPO_PUBLIC_API_URL=/api
ENV EXPO_PUBLIC_API_URL=$EXPO_PUBLIC_API_URL

# Who runs Databunk, and a contact address that works. Both are needed for the privacy and terms pages to be published.
ARG EXPO_PUBLIC_LEGAL_NAME=
ARG EXPO_PUBLIC_LEGAL_CONTACT=
ENV EXPO_PUBLIC_LEGAL_NAME=$EXPO_PUBLIC_LEGAL_NAME EXPO_PUBLIC_LEGAL_CONTACT=$EXPO_PUBLIC_LEGAL_CONTACT

RUN npx expo export --platform web --output-dir dist --clear && node legal/build.mjs

FROM nginx:1.27-alpine

COPY nginx.conf /etc/nginx/conf.d/default.conf
COPY --from=build /app/dist /usr/share/nginx/html

EXPOSE 80

HEALTHCHECK --interval=30s --timeout=5s --retries=3 \
  CMD wget -qO- http://127.0.0.1/healthz > /dev/null || exit 1

CMD ["nginx", "-g", "daemon off;"]
