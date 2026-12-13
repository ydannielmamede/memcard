#!/bin/sh
set -eu

mkdir -p "${DATA_DIR:-/app/data}/media" "${DATA_DIR:-/app/data}/snapshots"

if [ "${RUN_MIGRATIONS:-1}" = "1" ]; then
  python manage.py migrate --noinput
fi

exec "$@"
