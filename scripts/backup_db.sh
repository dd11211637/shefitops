#!/usr/bin/env bash
set -euo pipefail

BACKUP_DIR="${BACKUP_DIR:-backups}"
KEEP_BACKUPS="${KEEP_BACKUPS:-7}"
DB_CONTAINER="${DB_CONTAINER:-shefitops-db}"
POSTGRES_USER="${POSTGRES_USER:-shefitops}"
POSTGRES_DB="${POSTGRES_DB:-shefitops}"

mkdir -p "${BACKUP_DIR}"
TIMESTAMP="$(date -u +%Y%m%d_%H%M%S)"
OUT_FILE="${BACKUP_DIR}/shefitops_${TIMESTAMP}.sql.gz"

echo "[backup_db] Dumping database '${POSTGRES_DB}' from container '${DB_CONTAINER}' -> ${OUT_FILE}"
docker exec "${DB_CONTAINER}" pg_dump -U "${POSTGRES_USER}" -d "${POSTGRES_DB}" --clean --if-exists | gzip > "${OUT_FILE}"

if [[ ! -s "${OUT_FILE}" ]]; then
  echo "[backup_db] ERROR: backup file is empty: ${OUT_FILE}" >&2
  exit 1
fi

# Retain only the latest KEEP_BACKUPS files
ls -1t "${BACKUP_DIR}"/shefitops_*.sql.gz 2>/dev/null | tail -n +"$((KEEP_BACKUPS + 1))" | xargs -r rm -f

echo "[backup_db] Completed: ${OUT_FILE} ($(du -h "${OUT_FILE}" | awk '{print $1}'))"
