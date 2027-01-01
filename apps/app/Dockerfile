# Databunk.ai web app: expo export -> static files served by nginx. The API is on its own domain (see GO_LIVE.md).
FROM node:22-bookworm-slim AS build

ENV CI=1 \
    EXPO_NO_TELEMETRY=1

WORKDIR /app

COPY package.json package-lock.json ./
RUN npm ci

COPY . .

# The backend's public address without /api, for example https://app-api.example.com. Baked into the bundle at build time.
ARG EXPO_PUBLIC_API_URL
ENV EXPO_PUBLIC_API_URL=$EXPO_PUBLIC_API_URL
RUN test -n "$EXPO_PUBLIC_API_URL" || (echo "Set the build argument EXPO_PUBLIC_API_URL to the backend address" && exit 1)

# Optional: the public site with /privacy and /terms, linked from the sign-up form.
ARG EXPO_PUBLIC_SITE_URL=
ENV EXPO_PUBLIC_SITE_URL=$EXPO_PUBLIC_SITE_URL
# Optional: where people write when they forget their password.
ARG EXPO_PUBLIC_CONTACT=
ENV EXPO_PUBLIC_CONTACT=$EXPO_PUBLIC_CONTACT

RUN npx expo export --platform web --output-dir dist --clear

FROM nginx:1.27-alpine

COPY nginx.conf /etc/nginx/conf.d/default.conf
COPY --from=build /app/dist /usr/share/nginx/html

EXPOSE 80

HEALTHCHECK --interval=30s --timeout=5s --retries=3 \
  CMD wget -qO- http://127.0.0.1/healthz > /dev/null || exit 1

CMD ["nginx", "-g", "daemon off;"]
