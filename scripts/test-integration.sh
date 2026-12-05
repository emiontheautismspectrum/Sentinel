#!/usr/bin/env bash
# Runs the Go integration tests against throw-away PostGIS and Redis containers.
# Needs docker and Go. Containers are removed on exit; nothing touches the compose stack.
set -euo pipefail
cd "$(dirname "$0")/../backend"

pg=$(docker run -d --rm -e POSTGRES_PASSWORD=test -e POSTGRES_USER=test -e POSTGRES_DB=test -p 127.0.0.1::5432 postgis/postgis:16-3.4)
rd=$(docker run -d --rm -p 127.0.0.1::6379 redis:7)
trap 'docker stop "$pg" "$rd" >/dev/null 2>&1 || true' EXIT

pgport=$(docker port "$pg" 5432/tcp | head -1 | sed 's/.*://')
rdport=$(docker port "$rd" 6379/tcp | head -1 | sed 's/.*://')
for _ in $(seq 1 60); do
  docker exec "$pg" pg_isready -U test -d test >/dev/null 2>&1 && break
  sleep 1
done
sleep 2 # postgres restarts once after initdb

export TEST_DATABASE_URL="postgres://test:test@127.0.0.1:${pgport}/test?sslmode=disable"
export TEST_REDIS_ADDR="127.0.0.1:${rdport}"
go test -count=1 -v ./internal/integration/... "$@"
