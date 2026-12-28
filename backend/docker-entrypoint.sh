#!/bin/sh
set -e

if [ "${RUN_MIGRATIONS:-true}" = "true" ]; then
    echo "[entrypoint] Running database migrations..."
    alembic upgrade head
fi

if [ "${AUTO_SEED:-false}" = "true" ]; then
    echo "[entrypoint] Ensuring default seed data exists..."
    python -m app.eval.seed_data
fi

exec "$@"
