#!/bin/sh
set -eu

if [ "${RUN_MIGRATIONS:-true}" = "true" ]; then
  echo "[entrypoint] Applying database migrations..."

  attempt=1
  max_attempts=10
  until npx prisma migrate deploy; do
    if [ "$attempt" -ge "$max_attempts" ]; then
      echo "[entrypoint] Could not reach the database after $max_attempts attempts. Exiting."
      exit 1
    fi
    echo "[entrypoint] Migration attempt $attempt failed; retrying in 3s..."
    attempt=$((attempt + 1))
    sleep 3
  done
fi

echo "[entrypoint] Starting API..."
exec node dist/index.js
