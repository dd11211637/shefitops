#!/usr/bin/env bash
set -euo pipefail

if [[ $# -lt 1 ]]; then
  echo "Usage: bash scripts/rollback.sh <target_tag>" >&2
  exit 1
fi

TARGET_TAG="$1"
COMPOSE_FILE="${COMPOSE_FILE:-docker-compose.prod.yml}"
READYZ_URL="${READYZ_URL:-http://127.0.0.1/readyz}"
MAX_WAIT_SECONDS="${MAX_WAIT_SECONDS:-90}"

export APP_TAG="${TARGET_TAG}"

echo "[rollback] Rolling back SheFitOps to tag=${TARGET_TAG}"
docker compose -f "${COMPOSE_FILE}" up -d --no-build api frontend

echo "[rollback] Polling ${READYZ_URL} (timeout=${MAX_WAIT_SECONDS}s)..."
deadline=$((SECONDS + MAX_WAIT_SECONDS))
while (( SECONDS < deadline )); do
  if curl -fsS "${READYZ_URL}" >/dev/null 2>&1; then
    echo "[rollback] SUCCESS: rolled back to ${TARGET_TAG} and /readyz is healthy."
    echo "[rollback] NOTE: If schema migrations were applied in the newer release, restore DB from backups/:"
    echo "           gunzip -c backups/<file>.sql.gz | docker exec -i <db_container> psql -U shefitops -d shefitops"
    exit 0
  fi
  sleep 2
done

echo "[rollback] ERROR: ${READYZ_URL} failed readiness check after rollback" >&2
exit 1
