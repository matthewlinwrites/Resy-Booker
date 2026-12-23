#!/usr/bin/env bash
# Production entrypoint: update the schema, then run the API and the background worker side by
# side. If either stops, stop both, so the host restarts the container instead of running half.
set -euo pipefail

alembic upgrade head

python -m app.infra.worker &
uvicorn app.main:app --host 0.0.0.0 --port "${PORT:-8000}" --proxy-headers --forwarded-allow-ips='*' &

wait -n
echo "a process exited; stopping so the host restarts the container" >&2
exit 1
