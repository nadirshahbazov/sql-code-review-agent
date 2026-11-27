#!/bin/sh
set -eu
HOST_PORT="${HOST_PORT:-18080}"
COMPOSE_PROJECT_NAME="${COMPOSE_PROJECT_NAME:-$(basename "$PWD")-smoke-$$}"
export HOST_PORT COMPOSE_PROJECT_NAME
cleanup() {
    docker compose down --timeout 10
}
trap cleanup EXIT
docker compose up --build -d
ready=false
for _ in $(seq 1 40); do
    if curl -fsS "http://127.0.0.1:$HOST_PORT/health" > /dev/null 2>&1; then
        ready=true
        break
    fi
    sleep 1
done
if [ "$ready" != true ]; then
    docker compose logs
    exit 1
fi
python3 scripts/container_api_check.py "http://127.0.0.1:$HOST_PORT"
docker compose exec -T agent sql-review demo
