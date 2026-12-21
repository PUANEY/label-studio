#!/bin/sh
set -eu

# Sourced by the PostgreSQL image on first initialization of the volume.
MZS_DB_APP_PASSWORD=$(cat /run/secrets/db_app_password)
: "${MZS_DB_APP_PASSWORD:?Empty PostgreSQL app password}"
export MZS_DB_APP_PASSWORD
PGPASSWORD=$POSTGRES_PASSWORD psql --username "$POSTGRES_USER" --dbname postgres --no-psqlrc --set=ON_ERROR_STOP=1 <<'SQL'
\getenv app_password MZS_DB_APP_PASSWORD
CREATE ROLE labelstudio LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE PASSWORD :'app_password';
CREATE DATABASE labelstudio OWNER labelstudio;
SQL
unset MZS_DB_APP_PASSWORD
