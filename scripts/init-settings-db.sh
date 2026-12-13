#!/bin/sh
set -eu
umask 077
PG_BIN="${FRAMECRAFT_PG_BIN:-/opt/homebrew/opt/postgresql@17/bin}"
CFG="$HOME/.config/framecraft"
DATA="$CFG/pgdata"
SOCKET="${FRAMECRAFT_DB_SOCKET:-$CFG/pgsocket}"
PORT="${FRAMECRAFT_DB_PORT:-55432}"
DB="${FRAMECRAFT_DB_NAME:-framecraft}"
mkdir -p "$CFG" "$SOCKET"
chmod 700 "$CFG" "$SOCKET"
[ -x "$PG_BIN/postgres" ] || { echo "Install PostgreSQL 17 first (brew install postgresql@17)"; exit 1; }
if [ ! -f "$DATA/PG_VERSION" ]; then
 "$PG_BIN/initdb" -D "$DATA" --auth-local=peer --auth-host=scram-sha-256 --encoding=UTF8 --locale=C
 printf "\nlisten_addresses = ''\nport = %s\nunix_socket_directories = '%s'\nunix_socket_permissions = 0700\nmax_connections = 16\nshared_buffers = '32MB'\n" "$PORT" "$SOCKET" >> "$DATA/postgresql.conf"
fi
if ! "$PG_BIN/pg_ctl" -D "$DATA" status >/dev/null 2>&1; then
 "$PG_BIN/pg_ctl" -D "$DATA" -l "$CFG/postgres.log" -w start
fi
if ! "$PG_BIN/psql" -X -qAt -w -h "$SOCKET" -p "$PORT" -d "$DB" -c 'SELECT 1' >/dev/null 2>&1; then
 "$PG_BIN/createdb" -w -h "$SOCKET" -p "$PORT" "$DB"
fi
cd "$(dirname "$0")/.."
python3 -c 'import settings_db; settings_db.initialize(); print("Settings schema ready")'
