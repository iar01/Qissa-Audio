#!/bin/sh
# Writes pgbouncer.ini and the user list from the environment, then starts PgBouncer.
set -eu
dir=/etc/pgbouncer-run
printf '"%s" "%s"\n' "$DB_USER" "$DB_PASSWORD" > "$dir/userlist.txt"
chmod 600 "$dir/userlist.txt"
cat > "$dir/pgbouncer.ini" <<INI
[databases]
* = host=${DB_HOST} port=${DB_PORT:-5432}

[pgbouncer]
listen_addr = 0.0.0.0
listen_port = 6432
auth_type = scram-sha-256
auth_file = $dir/userlist.txt
; A server connection goes back to the pool at the end of each transaction, so a few dozen
; Postgres connections serve every API and worker process.
pool_mode = transaction
max_client_conn = ${MAX_CLIENT_CONN:-2000}
default_pool_size = ${DEFAULT_POOL_SIZE:-25}
min_pool_size = 5
reserve_pool_size = 10
reserve_pool_timeout = 2
; asyncpg prepares its statements; PgBouncer 1.21+ tracks them across pooled connections.
max_prepared_statements = 200
server_reset_query =
ignore_startup_parameters = extra_float_digits
admin_users = ${DB_USER}
stats_users = ${DB_USER}
log_connections = 0
log_disconnections = 0
INI
exec pgbouncer "$dir/pgbouncer.ini"
