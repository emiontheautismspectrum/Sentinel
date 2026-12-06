#!/usr/bin/env bash
# Restores a backup made by backup.sh. DESTRUCTIVE: replaces the database and data/results.
# Usage: scripts/restore.sh backups/<timestamp> [compose args...]
set -euo pipefail
cd "$(dirname "$0")/.."
dir="$1"; shift
[ -f "$dir/db.dump" ] || { echo "no db.dump in $dir" >&2; exit 1; }
( cd "$dir" && sha256sum -c SHA256SUMS )
read -r -p "Replace the current database and data/results with $dir? [yes/N] " a
[ "$a" = yes ] || exit 1
set -a; [ -f deploy/.env ] && . deploy/.env; set +a
dc=(docker compose "$@" -f deploy/docker-compose.yml)
"${dc[@]}" stop api worker
"${dc[@]}" exec -T postgres pg_restore -U "${POSTGRES_USER:-uzspace}" -d "${POSTGRES_DB:-uzspace}" --clean --if-exists --no-owner < "$dir/db.dump"
rm -rf data/results && tar -C data -xzf "$dir/results.tgz"
"${dc[@]}" start api worker
echo "restore done"
