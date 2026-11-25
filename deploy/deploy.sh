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
#   deploy.sh check <commit-sha> the dry run: install the release beside current, check the env files, lint the
#                                database tree and nginx; migrate, switch and restart nothing
#
# Settings come from /etc/rada/env: RADA_UNITS (default "rada-listener"), RADA_TIMERS (default none),
# RADA_APP_DIR (default "apps/api"), RADA_PYTHON (default python3.13), RADA_REPO or RADA_SOURCE_DIR,
# RADA_LEGACY_UNIT (for example fmb-listener), RADA_READY_TIMEOUT. A release from git ships only when the commit's
# ci run is green, which deploy.sh asks GitHub with RADA_ARTEFACT_REPO (owner/name) and RADA_ARTEFACT_TOKEN
# (read-only: Actions and Contents). A rada-web-* unit in RADA_UNITS also installs the web artefact CI built for
# the commit: from RADA_WEB_ARTEFACT (a local .tar.gz with its .sha256 beside it) or from the prerelease
# web-builds, where CI publishes rada-web-<commit>.tar.gz on GitHub, and needs
# /etc/rada/web-<app>.env (root 0600: RADA_WEB_ORIGIN, RADA_SESSION_KEY). RADA_MAP_STYLE_URL is set once, in
# /etc/rada/env; every switch copies it into /etc/rada/web-shared.env, so the style the API hands out and the host
# the owner web's CSP allows cannot drift. Port 5027 must end up held by rada-listener when it is in RADA_UNITS,
# otherwise by RADA_LEGACY_UNIT, which such an apps-only deploy then never stops; both modes refuse a config that
# leaves the port unserved, and a release user rada cannot run or read. The harness in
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
UNIT_USER=rada
EGRESS_OPEN=0
GREEN_RELEASE=

log() { printf '%s %s\n' "$(date -u +%FT%TZ)" "$*"; }
die() { log "ERROR: $*"; exit 1; }

usage() {
  sed -n '2,16p' "$0" | sed 's/^# \{0,1\}//'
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
  WEB_ARTEFACT="${RADA_WEB_ARTEFACT:-}"
  ARTEFACT_REPO="${RADA_ARTEFACT_REPO:-}"
  ARTEFACT_TOKEN="${RADA_ARTEFACT_TOKEN:-}"
  WEB_ENV_DIR="$(dirname "$ENV_FILE")"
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
  local rc=$?
  if [ "$EGRESS_OPEN" = 1 ]; then egress close || true; fi
  log "deploy.sh exit $rc"
}
trap cleanup EXIT

unit_exists() { systemctl cat "$1" >/dev/null 2>&1; }

ops_port() {
  systemctl show -p Environment --value "$1" 2>/dev/null | tr ' ' '\n' | sed -n 's/^RADA_OPS_PORT=//p' | head -1
}

listener_unit() {
  case " $UNITS " in
    *" rada-listener "*) echo rada-listener ;;
    *) printf '%s\n' "${LEGACY_UNIT%.service}" ;;
  esac
}

port_5027_holder() {
  local pid
  pid="$(ss -tlnpH 'sport = :5027' | awk 'match($0, /pid=[0-9]+/) && !found {print substr($0, RSTART + 4, RLENGTH - 4); found = 1}')"
  [ -n "$pid" ] || return 0
  ps -o unit= -p "$pid" 2>/dev/null | awk 'NR == 1 {sub(/\.service$/, "", $1); print $1}' || true
}

holds_5027() {
  [ "$(port_5027_holder)" = "${1%.service}" ]
}

ready_once() {
  local unit="$1" port
  systemctl is-active --quiet "$unit" || return 1
  port="$(ops_port "$unit")"
  if [ -n "$port" ]; then
    curl -fsS --max-time 3 "http://127.0.0.1:$port/readyz" >/dev/null || return 1
  fi
  case "$unit" in
    rada-listener) holds_5027 rada-listener ;;
    rada-api) curl -fsS --max-time 3 http://127.0.0.1:8000/readyz >/dev/null ;;
    rada-web-owner) curl -fsS --max-time 3 http://127.0.0.1:3000/api/health/ready >/dev/null ;;
    rada-web-office) curl -fsS --max-time 3 http://127.0.0.1:3001/api/health/ready >/dev/null ;;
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
  if [ "$(listener_unit)" != rada-listener ]; then
    log "leaving $LEGACY_UNIT on port 5027: rada-listener is not in RADA_UNITS"
    return 0
  fi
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
    if systemctl is-active --quiet "$LEGACY_UNIT" && holds_5027 "$LEGACY_UNIT"; then return 0; fi
    sleep 1
  done
  return 1
}

switch_to() {
  local target="$1" unit timer listener holder
  ln -sfn "$target" "$CURRENT"
  install -m 0644 "$target"/deploy/systemd/*.service "$SYSTEMD_DIR/"
  if ls "$target"/deploy/systemd/*.timer >/dev/null 2>&1; then
    install -m 0644 "$target"/deploy/systemd/*.timer "$SYSTEMD_DIR/"
  fi
  write_web_shared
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
  listener="$(listener_unit)"
  holder="$(port_5027_holder)"
  if [ -n "$listener" ] && [ "$holder" != "$listener" ]; then
    log "port 5027 is held by ${holder:-nothing}, not $listener"
    return 1
  fi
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
  chmod -R u=rwX,g=rX "$target"
}

web_units() {
  local unit
  for unit in $UNITS; do
    case "$unit" in rada-web-*) printf '%s\n' "$unit" ;; esac
  done
}

github_api() {
  printf 'header = "Authorization: Bearer %s"\nheader = "Accept: %s"\n' "$ARTEFACT_TOKEN" "${2:-application/vnd.github+json}" \
    | curl -fsSL --proto '=https' --proto-redir '=https' --max-time 300 --config - "$1"
}

require_green_ci() {
  local release="$1"
  [ "$GREEN_RELEASE" != "$release" ] || return 0
  [ -n "$ARTEFACT_REPO" ] && [ -n "$ARTEFACT_TOKEN" ] \
    || die "set RADA_ARTEFACT_REPO and RADA_ARTEFACT_TOKEN in $ENV_FILE: a release ships only when CI is green for its commit"
  log "checking CI for $release in $ARTEFACT_REPO"
  github_api "https://api.github.com/repos/$ARTEFACT_REPO/actions/runs?head_sha=$release&event=push&per_page=20" \
    | "$PYTHON" -c 'import json,sys; r=json.load(sys.stdin).get("workflow_runs") or []; sys.exit(0 if any(x.get("name")=="ci" and x.get("conclusion")=="success" for x in r) else 1)' \
    || die "no green CI run for $release: every job (the PG pytest, the deploy harness, the e2e journeys, the scans) must pass before it ships"
  GREEN_RELEASE="$release"
}

fetch_web() {
  local release="$1" target="$2" work="$2/.web-download" tarball urls
  [ -n "$(web_units)" ] || return 0
  install -d -m 0700 "$work"
  if [ -n "$WEB_ARTEFACT" ]; then
    cp "$WEB_ARTEFACT" "$WEB_ARTEFACT.sha256" "$work/" || die "$WEB_ARTEFACT or its .sha256 is missing"
    tarball="$work/$(basename "$WEB_ARTEFACT")"
  else
    require_green_ci "$release"
    tarball="rada-web-$release.tar.gz"
    log "fetching $tarball from the web-builds prerelease of $ARTEFACT_REPO"
    urls="$(github_api "https://api.github.com/repos/$ARTEFACT_REPO/releases/tags/web-builds" | "$PYTHON" -c 'import json,sys
names = [sys.argv[1], sys.argv[1] + ".sha256"]
assets = {asset["name"]: asset["url"] for asset in json.load(sys.stdin).get("assets") or []}
sys.exit(1) if any(name not in assets for name in names) else print(*(assets[name] for name in names), sep="\n")' "$tarball")" \
      || urls=""
    [ -n "$urls" ] || die "CI published no web build $tarball with its .sha256 in web-builds (it publishes for main and release-* tags once every CI job passes, and keeps the two newest commits), or RADA_ARTEFACT_TOKEN cannot read the repository's contents"
    github_api "$(sed -n 1p <<<"$urls")" application/octet-stream > "$work/$tarball"
    github_api "$(sed -n 2p <<<"$urls")" application/octet-stream > "$work/$tarball.sha256"
    tarball="$work/$tarball"
  fi
  (cd "$work" && sha256sum -c --quiet "$(basename "$tarball").sha256") || die "the web artefact fails its checksum"
  rm -rf "$target/web"
  install -d -m 0755 "$target/web"
  tar -C "$target/web" --no-same-owner -xzf "$tarball"
  chmod -R u=rwX,g=rX "$target/web"
  if [ -z "$SOURCE_DIR" ] && ! grep -qx "release=$release" "$target/web/MANIFEST"; then
    die "the web artefact was built from another commit than $release"
  fi
  rm -rf "$work"
  log "installed the web artefact (node $(sed -n 's/^node=//p' "$target/web/MANIFEST")) into $target/web"
}

fetch_release() {
  local release="$1" target="$2" app="$2/$APP_DIR" sha
  if [ -n "$SOURCE_DIR" ]; then
    log "copying $SOURCE_DIR as release $release"
    copy_source "$SOURCE_DIR" "$target"
    sha="$(git -C "$SOURCE_DIR" rev-parse HEAD 2>/dev/null || echo "$release")"
  else
    egress open
    require_green_ci "$release"
    log "fetching $release from $REPO"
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
  fetch_web "$release" "$target"
  egress close
  "$target/.venv/bin/pip" install --quiet --no-deps --no-index --no-build-isolation "$app"
  chown -R root:rada "$target"
  chmod -R o-rwx "$target"
  printf '%s\n' "$sha" > "$app/RELEASE"
  # The venv install cannot see the marker above; the radactl units read this file instead.
  printf 'RADA_RELEASE=%s\n' "$sha" > "$target/release.env"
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

check_listener() {
  local listener holder
  listener="$(listener_unit)"
  [ -n "$listener" ] \
    || die "nothing would serve port 5027: put rada-listener in RADA_UNITS, or name the listener that keeps serving it in RADA_LEGACY_UNIT"
  if [ "$listener" = rada-listener ]; then return 0; fi
  holder="$(port_5027_holder)"
  [ "$holder" = "$listener" ] \
    || die "RADA_UNITS has no rada-listener, so $listener must keep port 5027, but it is held by ${holder:-nothing}; start $listener first"
}

check_unit_access() {
  local target="$1" denied
  runuser -u "$UNIT_USER" -- test -x "$target/.venv/bin/python" \
    || die "user $UNIT_USER cannot run $target/.venv/bin/python, so no unit would start"
  [ -d "$target/web" ] || return 0
  denied="$(cd / && runuser -u "$UNIT_USER" -- find "$target/web" \( -type d ! -executable -o ! -readable \) -print 2>&1 \
    | awk 'NR <= 5 {printf "%s%s", sep, $0; sep = "; "}' || true)"
  [ -z "$denied" ] || die "user $UNIT_USER cannot read under $target/web: $denied"
}

check_env() {
  local target="$1"
  log "checking $ENV_FILE for this release (radactl ops env-check)"
  "$target/.venv/bin/radactl" ops env-check --file "$ENV_FILE"
  check_web_env
}

check_web_env() {
  local unit file key origin keys=""
  for unit in $(web_units); do
    file="$WEB_ENV_DIR/web-${unit#rada-web-}.env"
    [ -f "$file" ] || die "missing $file for $unit (RADA_WEB_ORIGIN and RADA_SESSION_KEY)"
    [ "$(stat -c '%U:%a' "$file")" = "root:600" ] || die "$file must be root-owned and mode 0600"
    key="$(sed -n 's/^RADA_SESSION_KEY=//p' "$file")"
    origin="$(sed -n 's/^RADA_WEB_ORIGIN=//p' "$file")"
    [[ "$key" =~ ^[0-9a-fA-F]{64}$ ]] || die "$file: RADA_SESSION_KEY must be 64 hex characters (openssl rand -hex 32)"
    [[ "$origin" =~ ^https://[a-z0-9.-]+$ ]] || die "$file: RADA_WEB_ORIGIN must be https://<host>, with no path or slash"
    case " $keys " in *" $key "*) die "$file reuses another web app's RADA_SESSION_KEY; each app needs its own" ;; esac
    keys="$keys $key"
    ! grep -q '^RADA_MAP_STYLE_URL=' "$file" || die "$file sets RADA_MAP_STYLE_URL; it is set once, in $ENV_FILE"
  done
  [ -z "$(web_units)" ] || [ -n "${RADA_MAP_STYLE_URL:-}" ] \
    || die "set RADA_MAP_STYLE_URL in $ENV_FILE: the API hands it out and the owner web's CSP allows its host"
}

write_web_shared() {
  local file="$WEB_ENV_DIR/web-shared.env"
  [ -n "$(web_units)" ] || return 0
  printf '# Written by deploy.sh from %s on every switch. No secret; edit %s instead.\nRADA_MAP_STYLE_URL=%s\n' \
    "$ENV_FILE" "$ENV_FILE" "${RADA_MAP_STYLE_URL:-}" > "$file.new"
  chmod 0644 "$file.new"
  mv -f "$file.new" "$file"
}

migrate() {
  local target="$1"
  : "${RADA_DB_ADMIN_DSN:?RADA_DB_ADMIN_DSN must be set in $ENV_FILE}"
  : "${RADA_DB_OWNER_DSN:?RADA_DB_OWNER_DSN must be set in $ENV_FILE}"
  log "ensuring roles, role limits and the database (radactl db init)"
  db_radactl "$target" db init
  log "migrating database (schema, then procedures, then post-migrate)"
  db_radactl "$target" db lint
  RADA_DB_ADMIN_DSN="$RADA_DB_OWNER_DSN" db_radactl "$target" db migrate
}

require_db_tree() {
  compgen -G "$1/$APP_DIR/db/migrations/*.sql" > /dev/null \
    || die "$1/$APP_DIR/db/migrations holds no .sql file: radactl would lint and migrate nothing"
}

# The venv installs rada without its db/ tree, so radactl is told where the release's SQL is.
db_radactl() {
  local target="$1"
  shift
  require_db_tree "$target"
  RADA_DB_DIR="$target/$APP_DIR/db" "$target/.venv/bin/radactl" "$@"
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
  check_listener
  if [ ! -f "$target/$APP_DIR/RELEASE" ]; then
    [ ! -e "$target" ] || log "release $release was not fully installed; fetching it again"
    rm -rf "$target"
    fetch_release "$release" "$target"
  fi
  require_db_tree "$target"
  check_unit_access "$target"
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

do_check() {
  local release="$1" target="$RELEASES/$1" handover
  check_release "$release"
  preflight
  check_listener
  if [ ! -f "$target/$APP_DIR/RELEASE" ]; then
    rm -rf "$target"
    fetch_release "$release" "$target"
  fi
  require_db_tree "$target"
  check_unit_access "$target"
  check_env "$target"
  log "linting the database tree (radactl db lint); nothing is migrated"
  db_radactl "$target" db lint
  if command -v nginx >/dev/null 2>&1; then nginx -t -q || die "nginx -t fails"; fi
  handover="$(listener_unit)"
  if [ "$handover" = rada-listener ]; then
    handover="stop ${LEGACY_UNIT:-no legacy unit} if it runs"
  else
    handover="leave port 5027 with $handover"
  fi
  log "dry run passed for $release, installed beside current; deploy.sh $release would migrate, $handover," \
    "then restart: $UNITS"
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
  local rc=0 unit listener holder
  for unit in $UNITS; do
    if ready_once "$unit"; then log "$unit ready"; else log "$unit NOT READY"; rc=1; fi
  done
  listener="$(listener_unit)"
  holder="$(port_5027_holder)"
  log "port 5027: held by ${holder:-nothing}; expected ${listener:-nothing}"
  [ "$holder" = "$listener" ] || rc=1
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
  check) load_env; do_check "${2:?usage: deploy.sh check <commit-sha>}" ;;
  *) load_env; do_deploy "$1" ;;
esac
