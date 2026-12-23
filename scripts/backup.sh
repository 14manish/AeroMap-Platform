#!/usr/bin/env bash
set -euo pipefail

BACKUP_DIR="${1:-./backups/$(date -u +%Y%m%d_%H%M%S)}"
mkdir -p "$BACKUP_DIR"

if [ -f "./database/users.db" ]; then
  cp "./database/users.db" "$BACKUP_DIR/users.db"
  echo "Backed up SQLite DB to $BACKUP_DIR/users.db"
fi

if [ -d "./storage" ]; then
  tar -czf "$BACKUP_DIR/storage.tar.gz" -C . storage
  echo "Backed up storage to $BACKUP_DIR/storage.tar.gz"
fi

echo "Backup complete: $BACKUP_DIR"
