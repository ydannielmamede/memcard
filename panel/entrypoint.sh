#!/bin/sh
set -eu

mkdir -p "${DATA_DIR:-/app/data}/media" "${DATA_DIR:-/app/data}/snapshots"

if [ "${RUN_MIGRATIONS:-1}" = "1" ]; then
  python manage.py migrate --noinput
  python manage.py publish_agent || true
fi

exec "$@"
