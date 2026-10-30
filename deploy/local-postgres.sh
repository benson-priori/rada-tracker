#!/usr/bin/env bash
# PostgreSQL 16 on the droplet itself, for the first test drive and any phase before the managed cluster.
# Rada gets its own cluster, `rada` on 5433, because the droplet's `main` cluster serves other production apps:
# this script never writes main's config, restarts it or creates roles in it, and it starts only
# postgresql@16-rada, never the umbrella postgresql unit (that restarts every cluster). An installed postgresql-16
# is not upgraded here for the same reason: the package upgrade restarts every cluster.
# Called by bootstrap-droplet.sh when RADA_LOCAL_POSTGRES=1; safe to re-run. Creates rada_admin, a login role
# with CREATEDB and CREATEROLE that plays the part DigitalOcean's doadmin plays on the managed cluster, and writes
# the RADA_DB_*_DSN lines into /etc/rada/env. `radactl db init` (deploy.sh) then connects as rada_admin and
# creates rada_owner, the three process roles and the database, exactly as it does on the managed cluster.
# Passwords are generated once and kept; re-running reuses the values already in the env file. Memory is sized
# small for a host shared with main (a 32nd of RAM for shared_buffers, a quarter as effective_cache_size), and
# max_connections covers Rada's pools (api 10, worker 8, listener 8) plus the CLIs, backups and headroom.
set -euo pipefail

ENV_FILE=/etc/rada/env
PG_CLUSTER=rada
PG_PORT=5433
PGCONF_DIR=/etc/postgresql/16/$PG_CLUSTER
PGDG_FPR="B97B0AFCAA1A47F044F244A07FCC7D46ACCC4CF8"
log() { printf '%s %s\n' "$(date -u +%FT%TZ)" "$*"; }
die() { log "ERROR: $*"; exit 1; }
[ "$(id -u)" = 0 ] || die "run as root"
[ -f "$ENV_FILE" ] || die "missing $ENV_FILE"
export DEBIAN_FRONTEND=noninteractive

installed() { dpkg-query -W -f='${Status}' "$1" 2>/dev/null | awk '/install ok installed/ {found = 1} END {exit !found}'; }
# awk reads to the end: under pipefail `grep -q` quits at the first match, apt-cache dies of SIGPIPE (141), and the
# pipeline reads as "no candidate", which once added PGDG to a shared host and moved its PostgreSQL candidates.
has_candidate() { apt-cache policy "$1" 2>/dev/null | awk '/Candidate: [0-9]/ {found = 1} END {exit !found}'; }
needs_pgdg() { ! installed postgresql-16 && ! has_candidate postgresql-16; }

if needs_pgdg; then
  log "postgresql-16 not installed and not in the distribution archive; adding the PGDG repository (key pinned)"
  # shellcheck disable=SC1091
  . /etc/os-release
  install -d -m 0755 /etc/apt/keyrings
  if [ ! -s /etc/apt/keyrings/pgdg.gpg ]; then
    curl -1sLf https://www.postgresql.org/media/keys/ACCC4CF8.asc | gpg --dearmor -o /etc/apt/keyrings/pgdg.gpg
  fi
  fpr="$(gpg --show-keys --with-colons /etc/apt/keyrings/pgdg.gpg | awk -F: '/^fpr/ {print $10; exit}')"
  [ "$fpr" = "$PGDG_FPR" ] || die "PGDG key fingerprint mismatch: $fpr"
  printf 'deb [signed-by=/etc/apt/keyrings/pgdg.gpg] https://apt.postgresql.org/pub/repos/apt %s-pgdg main\n' "${UBUNTU_CODENAME:-noble}" > /etc/apt/sources.list.d/pgdg.list
  apt-get update -q
fi
installed postgresql-16 && installed postgresql-client-16 || apt-get install -y -q --no-install-recommends postgresql-16 postgresql-client-16
pg_lsclusters -h | awk -v c="$PG_CLUSTER" '$1 == "16" && $2 == c {found = 1} END {exit !found}' || pg_createcluster 16 "$PG_CLUSTER" --port "$PG_PORT"

mem_kb="$(awk '/^MemTotal:/ {print $2}' /proc/meminfo)"
shared_mb=$(( mem_kb / 1024 / 32 )); [ "$shared_mb" -lt 32 ] && shared_mb=32
cache_mb=$(( mem_kb / 1024 / 4 ))
cat > "$PGCONF_DIR/conf.d/rada.conf" <<CONF
listen_addresses = '127.0.0.1'
port = $PG_PORT
max_connections = 40
shared_buffers = ${shared_mb}MB
effective_cache_size = ${cache_mb}MB
work_mem = 4MB
maintenance_work_mem = 32MB
wal_level = replica
wal_compression = on
checkpoint_completion_target = 0.9
log_min_duration_statement = 500
log_line_prefix = '%m [%p] %u@%d %a '
log_checkpoints = on
log_lock_waits = on
password_encryption = scram-sha-256
timezone = 'UTC'
CONF
systemctl enable --quiet "postgresql@16-$PG_CLUSTER"
systemctl restart "postgresql@16-$PG_CLUSTER"
for _ in $(seq 1 30); do pg_isready -q -h 127.0.0.1 -p "$PG_PORT" && break; sleep 1; done
pg_isready -q -h 127.0.0.1 -p "$PG_PORT" || die "postgres cluster 16/$PG_CLUSTER did not come up on $PG_PORT"

env_get() { sed -n "s/^$1=//p" "$ENV_FILE" | head -1; }
env_set() {
  if grep -q "^$1=" "$ENV_FILE"; then
    sed -i "s|^$1=.*|$1=$2|" "$ENV_FILE"
  else
    printf '%s=%s\n' "$1" "$2" >> "$ENV_FILE"
  fi
}
password_from_dsn() { printf '%s' "$1" | sed -n 's#^postgresql://[^:]*:\([^@]*\)@.*#\1#p'; }
new_password() { openssl rand -base64 24 | tr -d '/+=' | cut -c1-32; }

declare -A PW
for role in rada_admin rada_listener rada_api rada_worker; do
  case "$role" in
    rada_admin) existing="$(password_from_dsn "$(env_get RADA_DB_OWNER_DSN)")" ;;
    *) existing="$(password_from_dsn "$(env_get "RADA_DB_$(printf '%s' "${role#rada_}" | tr a-z A-Z)_DSN")")" ;;
  esac
  PW[$role]="${existing:-$(new_password)}"
  [[ "${PW[$role]}" =~ ^[A-Za-z0-9]{16,64}$ ]] || die "the password of $role in $ENV_FILE must be 16 to 64 letters or digits"
done

psql_super() { sudo -u postgres psql -p "$PG_PORT" -v ON_ERROR_STOP=1 -X -q -At "$@"; }
role_exists() { [ "$(psql_super -c "select 1 from pg_roles where rolname='$1'")" = 1 ]; }
admin_logs_in() {
  PGPASSWORD="${PW[rada_admin]}" psql -h 127.0.0.1 -p "$PG_PORT" -U rada_admin -d postgres -X -q -At -c 'select 1' >/dev/null 2>&1
}

# PostgreSQL 16 lets a CREATEROLE role alter another role only with the ADMIN option on it, which it holds on the
# roles it creates. A process role an older run created as the superuser is granted to rada_admin with that option
# and nothing more. The SQL goes to psql on stdin, so the password is never on a command line, and this session
# logs no statement text, so it is never in the server log either.
admin_sql() {
  echo "set log_min_duration_statement = -1;"
  echo "set log_min_error_statement = panic;"
  role_exists rada_admin || echo "create role rada_admin;"
  echo "alter role rada_admin with login createdb createrole;"
  for role in rada_listener rada_api rada_worker; do
    if role_exists "$role"; then
      echo "grant $role to rada_admin with admin true, inherit false, set false;"
    fi
  done
  if ! admin_logs_in; then
    echo "alter role rada_admin with password '${PW[rada_admin]}';"
  fi
}
admin_sql | psql_super

env_set RADA_DB_ADMIN_DSN "postgresql://rada_admin:${PW[rada_admin]}@127.0.0.1:${PG_PORT}/postgres"
env_set RADA_DB_OWNER_DSN "postgresql://rada_admin:${PW[rada_admin]}@127.0.0.1:${PG_PORT}/rada"
env_set RADA_DB_LISTENER_DSN "postgresql://rada_listener:${PW[rada_listener]}@127.0.0.1:${PG_PORT}/rada"
env_set RADA_DB_API_DSN "postgresql://rada_api:${PW[rada_api]}@127.0.0.1:${PG_PORT}/rada"
env_set RADA_DB_WORKER_DSN "postgresql://rada_worker:${PW[rada_worker]}@127.0.0.1:${PG_PORT}/rada"
env_set RADA_LOCAL_POSTGRES 1
env_set RADA_BACKUP_PG_BIN /usr/lib/postgresql/16/bin
chmod 0600 "$ENV_FILE"
chown root:root "$ENV_FILE"
log "local postgres cluster 16/$PG_CLUSTER ready on 127.0.0.1:$PG_PORT (shared_buffers ${shared_mb}MB): role rada_admin; DSNs written to $ENV_FILE"
log "deploy.sh creates the other roles and the database (radactl db init), then applies the schema (radactl db migrate)"
