#!/usr/bin/env bash
# Rada deploy. Fetches a release into /opt/rada/releases/<ref>, installs it only from the hashed lockfile,
# checks /etc/rada/env against it (radactl ops env-check: a bad key stops the deploy before anything changes),
# migrates the database (schema, then procedures), switches the "current" symlink, restarts each unit and
# gates on its readiness endpoint. Any unit that is not ready within the timeout rolls everything back, to the
# previous Rada release or, on the very first deploy, to the legacy fmb-listener unit.
#
#   deploy.sh <commit-sha>       deploy that commit, a full 40-character SHA (or a label, when RADA_SOURCE_DIR is set)
#   deploy.sh rollback           switch back to the previous release (or the legacy unit) and restart
#   deploy.sh health             report the readiness of every unit; exit 1 if any is not ready
#
# Settings come from /etc/rada/env: RADA_UNITS (default "rada-listener"), RADA_TIMERS (default none),
# RADA_APP_DIR (default "apps/api"), RADA_PYTHON (default python3.13), RADA_REPO or RADA_SOURCE_DIR,
# RADA_LEGACY_UNIT (for example fmb-listener), RADA_READY_TIMEOUT. The harness in
# deploy/tests/deploy_harness.sh overrides the system paths through RADA_DEPLOY_BASE, RADA_DEPLOY_ENV_FILE,
# RADA_SYSTEMD_DIR and RADA_EGRESS_HELPER.
set -euo pipefail

BASE="${RADA_DEPLOY_BASE:-/opt/rada}"
RELEASES="$BASE/releases"
CURRENT="$BASE/current"
PREVIOUS="$BASE/previous"
ENV_FILE="${RADA_DEPLOY_ENV_FILE:-/etc/rada/env}"
SYSTEMD_DIR="${RADA_SYSTEMD_DIR:-/etc/systemd/system}"
EGRESS_HELPER="${RADA_EGRESS_HELPER:-/usr/local/sbin/rada-egress}"
KEEP_RELEASES=3
EGRESS_OPEN=0

log() { printf '%s %s\n' "$(date -u +%FT%TZ)" "$*"; }
die() { log "ERROR: $*"; exit 1; }

usage() {
  sed -n '2,14p' "$0" | sed 's/^# \{0,1\}//'
  exit 2
}

load_env() {
  [ -f "$ENV_FILE" ] || die "missing $ENV_FILE (copy deploy/env.example)"
  [ "$(stat -c '%U:%a' "$ENV_FILE")" = "root:600" ] || die "$ENV_FILE must be root-owned and mode 0600"
  set -a
  # shellcheck disable=SC1090
  . "$ENV_FILE"
  set +a
  REPO="${RADA_REPO:-git@github.com:priori-tech/rada.git}"
  SOURCE_DIR="${RADA_SOURCE_DIR:-}"
  APP_DIR="${RADA_APP_DIR:-apps/api}"
  PYTHON="${RADA_PYTHON:-python3.13}"
  UNITS="${RADA_UNITS:-rada-listener}"
  TIMERS="${RADA_TIMERS:-}"
  LEGACY_UNIT="${RADA_LEGACY_UNIT:-}"
  READY_TIMEOUT="${RADA_READY_TIMEOUT:-60}"
}

preflight() {
  [ "$(id -u)" = 0 ] || die "run as root"
  id rada >/dev/null 2>&1 || useradd --system --no-create-home --home-dir "$BASE" --shell /usr/sbin/nologin rada
  install -d -m 0755 "$RELEASES"
  command -v "$PYTHON" >/dev/null || die "$PYTHON is not installed; run deploy/bootstrap-droplet.sh first"
}

egress() {
  if [ -x "$EGRESS_HELPER" ]; then
    "$EGRESS_HELPER" "$1"
  else
    log "egress helper $EGRESS_HELPER missing; firewall state unchanged"
  fi
  case "$1" in open) EGRESS_OPEN=1 ;; close) EGRESS_OPEN=0 ;; esac
}

cleanup() {
  if [ "$EGRESS_OPEN" = 1 ]; then egress close || true; fi
}
trap cleanup EXIT

unit_exists() { systemctl cat "$1" >/dev/null 2>&1; }

ops_port() {
  systemctl show -p Environment --value "$1" 2>/dev/null | tr ' ' '\n' | sed -n 's/^RADA_OPS_PORT=//p' | head -1
}

port_5027_listening() { ss -tlnH 'sport = :5027' | grep -q LISTEN; }

ready_once() {
  local unit="$1" port
  systemctl is-active --quiet "$unit" || return 1
  port="$(ops_port "$unit")"
  if [ -n "$port" ]; then
    curl -fsS --max-time 3 "http://127.0.0.1:$port/readyz" >/dev/null || return 1
  fi
  case "$unit" in
    rada-listener) port_5027_listening ;;
    rada-api) curl -fsS --max-time 3 http://127.0.0.1:8000/readyz >/dev/null ;;
    *) [ -n "$port" ] ;;
  esac
}

wait_ready() {
  local unit="$1" end=$((SECONDS + READY_TIMEOUT))
  while [ "$SECONDS" -lt "$end" ]; do
    if ready_once "$unit"; then return 0; fi
    sleep 2
  done
  return 1
}

stop_legacy() {
  [ -n "$LEGACY_UNIT" ] && unit_exists "$LEGACY_UNIT" || return 0
  if systemctl is-enabled --quiet "$LEGACY_UNIT" 2>/dev/null || systemctl is-active --quiet "$LEGACY_UNIT"; then
    log "stopping legacy unit $LEGACY_UNIT (port 5027 hand-over)"
    systemctl disable --now --quiet "$LEGACY_UNIT"
  fi
}

restore_legacy() {
  [ -n "$LEGACY_UNIT" ] && unit_exists "$LEGACY_UNIT" || return 1
  local unit
  for unit in $UNITS; do systemctl disable --now --quiet "$unit" || true; done
  log "restoring legacy unit $LEGACY_UNIT"
  systemctl enable --now --quiet "$LEGACY_UNIT"
  local end=$((SECONDS + 20))
  while [ "$SECONDS" -lt "$end" ]; do
    if systemctl is-active --quiet "$LEGACY_UNIT" && port_5027_listening; then return 0; fi
    sleep 1
  done
  return 1
}

switch_to() {
  local target="$1" unit timer
  ln -sfn "$target" "$CURRENT"
  install -m 0644 "$target"/deploy/systemd/*.service "$SYSTEMD_DIR/"
  if ls "$target"/deploy/systemd/*.timer >/dev/null 2>&1; then
    install -m 0644 "$target"/deploy/systemd/*.timer "$SYSTEMD_DIR/"
  fi
  systemctl daemon-reload
  stop_legacy
  for unit in $UNITS; do
    log "restarting $unit"
    systemctl enable --quiet "$unit"
    systemctl restart "$unit"
    if ! wait_ready "$unit"; then
      log "$unit is not ready after ${READY_TIMEOUT}s; last journal lines:"
      journalctl -u "$unit" -n 30 --no-pager -o cat || true
      return 1
    fi
    log "$unit ready"
  done
  for timer in $TIMERS; do
    systemctl enable --quiet --now "$timer" || log "WARNING: could not enable $timer"
  done
  return 0
}

copy_source() {
  local src="$1" target="$2"
  [ -d "$src/$APP_DIR" ] || die "$src/$APP_DIR not found; RADA_SOURCE_DIR must be a copy of the repository root"
  install -d -m 0755 "$target"
  tar -C "$src" --exclude=./.venv --exclude=./.local --exclude=./.git --exclude='./node_modules' --exclude='__pycache__' \
      --exclude='.pytest_cache' --exclude='.ruff_cache' --exclude='.hypothesis' --exclude='*.egg-info' \
      -cf - . | tar -C "$target" -xf -
}

fetch_release() {
  local release="$1" target="$2" app="$2/$APP_DIR" sha
  if [ -n "$SOURCE_DIR" ]; then
    log "copying $SOURCE_DIR as release $release"
    copy_source "$SOURCE_DIR" "$target"
    sha="$(git -C "$SOURCE_DIR" rev-parse HEAD 2>/dev/null || echo "$release")"
  else
    log "fetching $release from $REPO"
    egress open
    if ! git clone --quiet --depth 1 --revision "$release" "$REPO" "$target" 2>/dev/null; then
      rm -rf "$target"
      git clone --quiet "$REPO" "$target"
      git -C "$target" checkout --quiet "$release"
    fi
    sha="$(git -C "$target" rev-parse HEAD)"
    [ "$sha" = "$release" ] || die "checked out $sha, not the requested $release"
    rm -rf "$target/.git"
  fi
  [ -f "$app/requirements.lock" ] || die "$app/requirements.lock is missing; refusing to install without hashes"
  [ "$EGRESS_OPEN" = 1 ] || egress open
  "$PYTHON" -m venv "$target/.venv"
  "$target/.venv/bin/pip" install --quiet --no-deps --only-binary :all: --require-hashes -r "$app/requirements.lock"
  egress close
  "$target/.venv/bin/pip" install --quiet --no-deps --no-index --no-build-isolation "$app"
  chown -R root:rada "$target"
  chmod -R o-rwx "$target"
  printf '%s\n' "$sha" > "$app/RELEASE"
  log "installed $sha into $target"
}

check_release() {
  local release="$1"
  if [[ ! "$release" =~ ^[A-Za-z0-9][A-Za-z0-9._-]{0,63}$ || "$release" == *..* ]]; then
    die "release '$release' must be letters, digits, '.', '-' or '_', at most 64, with no '..'"
  fi
  if [ -z "$SOURCE_DIR" ] && [[ ! "$release" =~ ^[0-9a-f]{40}$ ]]; then
    die "a release fetched from git must be a full 40-character commit SHA, not a branch or tag: $release"
  fi
}

check_env() {
  local target="$1"
  log "checking $ENV_FILE for this release (radactl ops env-check)"
  "$target/.venv/bin/radactl" ops env-check --file "$ENV_FILE"
}

migrate() {
  local target="$1"
  : "${RADA_DB_ADMIN_DSN:?RADA_DB_ADMIN_DSN must be set in $ENV_FILE}"
  : "${RADA_DB_OWNER_DSN:?RADA_DB_OWNER_DSN must be set in $ENV_FILE}"
  log "ensuring roles, role limits and the database (radactl db init)"
  "$target/.venv/bin/radactl" db init
  log "migrating database (schema, then procedures, then post-migrate)"
  "$target/.venv/bin/radactl" db lint
  RADA_DB_ADMIN_DSN="$RADA_DB_OWNER_DSN" "$target/.venv/bin/radactl" db migrate
}

run_canary() {
  local target="$1"
  if [ -n "${RADA_CANARY_IMEI:-}" ] && "$target/.venv/bin/radactl" canary --help >/dev/null 2>&1; then
    log "running the canary once after deploy"
    "$target/.venv/bin/radactl" canary run || log "WARNING: canary failed after deploy; healthchecks will page"
  fi
}

prune_releases() {
  ls -1dt "$RELEASES"/* 2>/dev/null | tail -n +$((KEEP_RELEASES + 1)) | xargs -r rm -rf
}

fail_back() {
  if [ -L "$PREVIOUS" ] && switch_to "$(readlink "$PREVIOUS")"; then
    log "rolled back to $(readlink "$PREVIOUS")"
  elif restore_legacy; then
    log "rolled back to the legacy unit $LEGACY_UNIT"
  else
    log "rollback did not reach readiness; follow docs/runbooks/rollback.md"
  fi
}

do_deploy() {
  local release="$1" target="$RELEASES/$1"
  check_release "$release"
  preflight
  if [ ! -f "$target/$APP_DIR/RELEASE" ]; then
    [ ! -e "$target" ] || log "release $release was not fully installed; fetching it again"
    rm -rf "$target"
    fetch_release "$release" "$target"
  fi
  check_env "$target"
  migrate "$target"
  if [ -L "$CURRENT" ] && [ "$(readlink "$CURRENT")" != "$target" ]; then
    ln -sfn "$(readlink "$CURRENT")" "$PREVIOUS"
  fi
  if ! switch_to "$target"; then
    log "DEPLOY FAILED, rolling back"
    fail_back
    exit 1
  fi
  run_canary "$target"
  prune_releases
  log "deployed $release"
}

do_rollback() {
  preflight
  if [ -L "$PREVIOUS" ]; then
    local prev
    prev="$(readlink "$PREVIOUS")"
    log "rolling back to $prev"
    switch_to "$prev" || die "rollback did not reach readiness; see the journal above and docs/runbooks/rollback.md"
    log "rollback complete: $prev is current"
  elif [ -n "$LEGACY_UNIT" ]; then
    restore_legacy || die "legacy unit $LEGACY_UNIT did not come back on port 5027"
    log "rollback complete: $LEGACY_UNIT is serving port 5027 again"
  else
    die "no previous release under $PREVIOUS and no RADA_LEGACY_UNIT configured"
  fi
}

do_health() {
  local rc=0 unit
  for unit in $UNITS; do
    if ready_once "$unit"; then log "$unit ready"; else log "$unit NOT READY"; rc=1; fi
  done
  if [ -n "$LEGACY_UNIT" ] && unit_exists "$LEGACY_UNIT"; then
    log "$LEGACY_UNIT: $(systemctl is-active "$LEGACY_UNIT" || true), $(systemctl is-enabled "$LEGACY_UNIT" 2>/dev/null || echo disabled)"
  fi
  log "current: $(readlink "$CURRENT" 2>/dev/null || echo none); previous: $(readlink "$PREVIOUS" 2>/dev/null || echo none)"
  return "$rc"
}

case "${1:-}" in
  "" | -h | --help) usage ;;
  rollback) load_env; do_rollback ;;
  health) load_env; do_health ;;
  *) load_env; do_deploy "$1" ;;
esac
