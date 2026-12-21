#!/bin/sh
set -eu
umask 077

redis_password=$(cat /run/secrets/redis_password)
case "$redis_password" in
    ''|*[!0123456789abcdef]*) echo 'Redis password must be lowercase hex' >&2; exit 1 ;;
esac
[ "${#redis_password}" -ge 64 ] || { echo 'Redis password must be at least 64 hex characters' >&2; exit 1; }

printf 'protected-mode yes\nbind 0.0.0.0\ndir /data\nsave ""\nappendonly yes\nappendfsync everysec\nrequirepass %s\n' "$redis_password" > /tmp/mzs-redis.conf
exec redis-server /tmp/mzs-redis.conf
