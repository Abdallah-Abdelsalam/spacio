#!/bin/bash
set -e
BACKUP_DIR=/srv/spacio/spacio/backups
DB=/srv/spacio/spacio/db.sqlite3
MEDIA=/srv/spacio/spacio/media
DATE=$(date +%Y%m%d-%H%M%S)
KEEP_DAYS=30

sqlite3 "$DB" ".backup '/${BACKUP_DIR}/db-${DATE}.sqlite3'"
tar -czf "${BACKUP_DIR}/media-${DATE}.tar.gz" -C "$MEDIA" . 2>/dev/null || true

find "${BACKUP_DIR}" -name "db-*.sqlite3" -mtime +${KEEP_DAYS} -delete
find "${BACKUP_DIR}" -name "media-*.tar.gz" -mtime +${KEEP_DAYS} -delete

echo "Backup completed: ${DATE}"
