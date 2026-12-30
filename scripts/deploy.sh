#!/usr/bin/env bash
set -euo pipefail

COMPOSE_FILE="${COMPOSE_FILE:-docker-compose.prod.yml}"
APP_TAG="${1:-latest}"
READYZ_URL="${READYZ_URL:-http://127.0.0.1/readyz}"
MAX_WAIT_SECONDS="${MAX_WAIT_SECONDS:-90}"

export APP_TAG

echo "[deploy] Deploying SheFitOps tag=${APP_TAG} using ${COMPOSE_FILE}"

if docker ps --format '{{.Names}}' | grep -q 'shefitops.*db'; then
  echo "[deploy] Running pre-deploy database backup..."
  DB_CONTAINER="$(docker ps --format '{{.Names}}' | grep 'shefitops.*db' | head -n 1)" \
    bash scripts/backup_db.sh
fi

echo "[deploy] Building images..."
docker compose -f "${COMPOSE_FILE}" build

echo "[deploy] Starting database and running Alembic migrations..."
docker compose -f "${COMPOSE_FILE}" up -d db
docker compose -f "${COMPOSE_FILE}" run --rm api alembic upgrade head

echo "[deploy] Starting api and frontend services..."
docker compose -f "${COMPOSE_FILE}" up -d api frontend

echo "[deploy] Polling ${READYZ_URL} (timeout=${MAX_WAIT_SECONDS}s)..."
deadline=$((SECONDS + MAX_WAIT_SECONDS))
while (( SECONDS < deadline )); do
  if curl -fsS "${READYZ_URL}" >/dev/null 2>&1; then
    echo "[deploy] SUCCESS: ${READYZ_URL} returned 200 OK"
    exit 0
  fi
  sleep 2
done

echo "[deploy] ERROR: ${READYZ_URL} did not become ready within ${MAX_WAIT_SECONDS}s" >&2
exit 1
