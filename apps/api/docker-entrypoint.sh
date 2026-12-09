#!/bin/sh
set -eu

if [ "${RUN_MIGRATIONS:-true}" = "true" ]; then
  echo "[entrypoint] Applying database migrations..."
  npx prisma migrate deploy
fi

echo "[entrypoint] Starting API..."
exec node dist/index.js
