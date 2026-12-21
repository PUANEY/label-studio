#!/bin/sh
set -eu

[ "${MZS_ACCESS_ENFORCED:-}" = true ] || {
    echo 'Production requires MZS_ACCESS_ENFORCED=true' >&2
    exit 1
}

POSTGRE_PASSWORD=$(cat /run/secrets/db_app_password)
SECRET_KEY=$(cat /run/secrets/django_secret_key)
: "${POSTGRE_PASSWORD:?Empty PostgreSQL app password}" "${SECRET_KEY:?Empty Django secret key}"
export POSTGRE_PASSWORD SECRET_KEY
exec "$@"
