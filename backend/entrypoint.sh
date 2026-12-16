#!/bin/bash
set -euo pipefail

# With arguments, run them instead of the api. The worker app on App Service
# starts with "python manage.py run_import_worker" (see infra/main.bicep). It
# skips migrations so it never races the api on them.
if [ "$#" -gt 0 ]; then
  exec "$@"
fi

wait-for-it "${DB_HOST}:${DB_PORT:-5432}" --timeout=60 -- echo "Database is ready"

python manage.py migrate --noinput

# Logs go to stdout/stderr, where App Service and Docker expect them.
exec gunicorn --config gunicorn.conf.py \
  --worker-tmp-dir /dev/shm \
  --worker-class gthread \
  --workers "${GUNICORN_WORKERS:-3}" \
  --threads "${GUNICORN_THREADS:-4}" \
  --timeout "${GUNICORN_TIMEOUT:-120}" \
  --graceful-timeout 30 \
  --access-logfile - \
  --error-logfile - \
  --bind :8000 \
  config.wsgi:application
