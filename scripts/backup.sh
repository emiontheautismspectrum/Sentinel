#!/usr/bin/env bash
# Backs up PostgreSQL and the result files into ./backups/<timestamp>/ and keeps the last 7.
# Usage: scripts/backup.sh [compose args...]   e.g. scripts/backup.sh -p uzspace
# Cron: 0 3 * * * cd /opt/uzspace && scripts/backup.sh >> backups/backup.log 2>&1
set -euo pipefail
cd "$(dirname "$0")/.."
set -a; [ -f deploy/.env ] && . deploy/.env; set +a
dc=(docker compose "$@" -f deploy/docker-compose.yml)
dir="backups/$(date +%Y%m%d-%H%M%S)"
mkdir -p "$dir"
"${dc[@]}" exec -T postgres pg_dump -U "${POSTGRES_USER:-uzspace}" -Fc "${POSTGRES_DB:-uzspace}" > "$dir/db.dump"
# layers produced by analyses; the S2 download cache and Challenge 4 outputs (in git) are not needed
tar -C data -czf "$dir/results.tgz" results
( cd "$dir" && sha256sum db.dump results.tgz > SHA256SUMS )
# a dump that cannot be listed is not a backup
"${dc[@]}" exec -T postgres pg_restore -l < "$dir/db.dump" > /dev/null
ls -1dt backups/*/ | tail -n +8 | xargs -r rm -rf
echo "backup ok: $dir ($(du -sh "$dir" | cut -f1))"
