#!/usr/bin/env bash
# Exercises deploy/deploy.sh end to end with stubbed system commands (systemctl, ss, curl, pip, radactl, git,
# python3.13, nginx, node) so the control flow is proven before the first run on a real host: hashed-only install,
# legacy unit hand-over, readiness gate, automatic fall-back to the previous release or to the legacy unit, explicit
# rollback, refusal without a lockfile, the web artefact packed by pack-web.sh (local or from the commit's GitHub
# prerelease, with the token kept off argv), the web env files, the dry run, which unit must hold port 5027 (rada-listener, or the
# legacy unit on an apps-only deploy) and the units' user's access to the release. Linux only (symlinks and GNU
# coreutils). Run by tests/ops/test_deploy_sh.py.
set -euo pipefail

HERE="$(cd "$(dirname "$0")" && pwd)"
DEPLOY="$HERE/../deploy.sh"
WORK="$(mktemp -d)"
trap 'rm -rf "$WORK"' EXIT
STUBS="$WORK/stubs"
export HARNESS_STATE="$WORK/state" HARNESS_LOG="$WORK/calls.log"
export RADA_DEPLOY_BASE="$WORK/opt" RADA_DEPLOY_ENV_FILE="$WORK/env" RADA_SYSTEMD_DIR="$WORK/systemd" RADA_EGRESS_HELPER="$STUBS/rada-egress"
SRC="$WORK/src"
FAILED=0

mkdir -p "$STUBS" "$HARNESS_STATE" "$RADA_SYSTEMD_DIR" "$SRC/apps/api/db/migrations" "$SRC/deploy/systemd"
echo "select 1;" > "$SRC/apps/api/db/migrations/0001_init.sql"
cp "$HERE/../systemd/"*.service "$HERE/../systemd/"*.timer "$SRC/deploy/systemd/"
printf '[project]\nname = "rada"\n' > "$SRC/apps/api/pyproject.toml"
printf 'x==1 \\\n    --hash=sha256:00\n' > "$SRC/apps/api/requirements.lock"

stub() { printf '#!/usr/bin/env bash\n%s\n' "$2" > "$STUBS/$1"; chmod +x "$STUBS/$1"; }
stub id 'echo 0'
stub stat 'f="${@: -1}"; if [ -f "$f.harness-mode" ]; then cat "$f.harness-mode"; else echo root:600; fi'
stub useradd 'exit 0'
stub chown 'exit 0'
REAL_CHMOD="$(command -v chmod)"
stub chmod 'echo "chmod $*" >> "$HARNESS_LOG"; exec '"$REAL_CHMOD"' "$@"'
stub journalctl 'echo "(journal)"'
stub node 'echo v22.11.0'
stub nginx 'echo "nginx $*" >> "$HARNESS_LOG"; [ ! -f "$HARNESS_STATE/nginx-bad" ]'
stub git 'case "$1" in
  clone) dest="${@: -1}"; mkdir -p "$dest/.git"; cp -a "'"$SRC"'/." "$dest/" ;;
  -C) if [ "$3" = rev-parse ]; then cat "$HARNESS_STATE/git-head" 2>/dev/null || echo deadbeef; fi ;;
  *) echo deadbeef ;;
esac'
stub rada-egress 'echo "rada-egress $*" >> "$HARNESS_LOG"'
stub ss 'if [ -f "$HARNESS_STATE/stuck-5027" ]; then u="$(cat "$HARNESS_STATE/stuck-5027")"
elif [ -f "$HARNESS_STATE/active-rada-listener" ]; then u=rada-listener
elif [ -f "$HARNESS_STATE/active-fmb-listener" ]; then u=fmb-listener
else exit 0; fi
case "$u" in rada-listener) pid=4001 ;; fmb-listener) pid=4002 ;; *) pid=4003 ;; esac
echo "LISTEN 0 4096 0.0.0.0:5027 0.0.0.0:* users:((\"x\",pid=$pid,fd=3))"'
stub ps 'case "${@: -1}" in
  4001) echo rada-listener.service ;;
  4002) echo fmb-listener.service ;;
  4003) echo "$(cat "$HARNESS_STATE/stuck-5027").service" ;;
  *) exit 1 ;;
esac'
stub runuser 'echo "runuser $*" >> "$HARNESS_LOG"
[ "$1 $2 $3" = "-u rada --" ] || exit 2
shift 3
case "$(cat "$HARNESS_STATE/rada-denied" 2>/dev/null)" in
  "$1") if [ "$1" = find ]; then echo "$2/denied"; fi; exit 1 ;;
esac
exec "$@"'
cat > "$STUBS/curl" <<'EOF'
#!/usr/bin/env bash
url="${@: -1}"
for a in "$@"; do
  if [ "$a" = --config ]; then echo "curl-argv $*" >> "$HARNESS_LOG"; cat >> "$HARNESS_STATE/curl-config"; break; fi
done
case "$url" in
  https://api.github.com/*"/actions/runs?head_sha="*)
    if [ -f "$HARNESS_STATE/ci-red" ]; then c=failure; else c=success; fi
    echo '{"total_count":2,"workflow_runs":[{"name":"codeql","conclusion":"success"},{"name":"ci","conclusion":"'"$c"'"}]}'
    exit 0 ;;
  https://api.github.com/*"/releases/tags/web-builds")
    [ ! -f "$HARNESS_STATE/no-release" ] || exit 22
    name="rada-web-$(cat "$HARNESS_STATE/git-head").tar.gz"
    other='{"name":"rada-web-0000000000000000000000000000000000000000.tar.gz","url":"https://api.github.com/repos/harness/rada/releases/assets/5"},'
    sum=',{"name":"'"$name"'.sha256","url":"https://api.github.com/repos/harness/rada/releases/assets/8"}'
    [ ! -f "$HARNESS_STATE/no-sum" ] || sum=
    echo '{"tag_name":"web-builds","prerelease":true,"assets":['"$other"'{"name":"'"$name"'","url":"https://api.github.com/repos/harness/rada/releases/assets/7"}'"$sum"']}'
    exit 0 ;;
  https://api.github.com/*/releases/assets/7) cat "$HARNESS_STATE/web.tar.gz"; exit 0 ;;
  https://api.github.com/*/releases/assets/8) cat "$HARNESS_STATE/web.tar.gz.sha256"; exit 0 ;;
esac
port="${url##*:}"; port="${port%%/*}"; echo "curl $url" >> "$HARNESS_LOG"
if [ -f "$HARNESS_STATE/ready-$port" ] && [ -f "$RADA_DEPLOY_BASE/current/READY_OK" ]; then exit 0; else exit 22; fi
EOF
chmod +x "$STUBS/curl"
stub systemctl 'echo "systemctl $*" >> "$HARNESS_LOG"
verb="$1"; unit="${@: -1}"; now=0; for a in "$@"; do [ "$a" = "--now" ] && now=1; done
case "$verb" in
  is-active) [ -f "$HARNESS_STATE/active-$unit" ] ;;
  is-enabled) [ -f "$HARNESS_STATE/enabled-$unit" ] && echo enabled ;;
  enable) touch "$HARNESS_STATE/enabled-$unit"; [ $now = 1 ] && touch "$HARNESS_STATE/active-$unit"; exit 0 ;;
  disable) rm -f "$HARNESS_STATE/enabled-$unit"; [ $now = 1 ] && rm -f "$HARNESS_STATE/active-$unit"; exit 0 ;;
  restart|start) touch "$HARNESS_STATE/active-$unit" ;;
  stop) rm -f "$HARNESS_STATE/active-$unit" ;;
  daemon-reload) exit 0 ;;
  show) value="$(grep -h "^Environment=" "$RADA_SYSTEMD_DIR/$unit.service" 2>/dev/null | sed "s/^Environment=//" | tr "\n" " ")"
        if [[ " $* " = *" --value "* ]]; then printf "%s\n" "$value"; else printf "Environment=%s\n" "$value"; fi ;;
  cat) [ -f "$RADA_SYSTEMD_DIR/$unit.service" ] || [ -f "$HARNESS_STATE/legacy-unit-$unit" ] ;;
  *) exit 0 ;;
esac'
cat > "$STUBS/pip-stub" <<'EOF'
#!/usr/bin/env bash
echo "pip $*" >> "$HARNESS_LOG"
case " $* " in
  *" -r "*) case " $* " in *" --require-hashes "*) ;; *) echo "pip stub: -r without --require-hashes" >&2; exit 1 ;; esac
          for a in "$@"; do prev="${prev:-}"; if [ "$prev" = "-r" ]; then [ -f "$a" ] || { echo "pip stub: missing $a" >&2; exit 1; }; fi; prev="$a"; done ;;
  *) case " $* " in *" --no-index "*) ;; *) echo "pip stub: project install without --no-index" >&2; exit 1 ;; esac ;;
esac
EOF
cat > "$STUBS/radactl-stub" <<'EOF'
#!/usr/bin/env bash
echo "radactl $* db_dir=${RADA_DB_DIR:-unset}" >> "$HARNESS_LOG"
case "$1 $2" in
  "db init"|"db lint"|"db migrate") exit 0 ;;
  "canary --help") exit 1 ;;
  *) exit 0 ;;
esac
EOF
chmod +x "$STUBS/pip-stub" "$STUBS/radactl-stub"
stub python3.13 'if [ "$1" = -m ] && [ "$2" = venv ]; then mkdir -p "$3/bin"; cp "'"$STUBS"'/pip-stub" "$3/bin/pip"; cp "'"$STUBS"'/radactl-stub" "$3/bin/radactl"; : > "$3/bin/python"; chmod +x "$3/bin/"*; else exec python3 "$@"; fi'
export PATH="$STUBS:$PATH"

hex32() { od -An -tx1 -N32 /dev/urandom | tr -d ' \n'; }
WEB_SHA=1111111111111111111111111111111111111111
OTHER_SHA=2222222222222222222222222222222222222222
TOKEN="harness-$(hex32)"
STYLE=https://tiles.example/styles/harness
FRONT="$WORK/frontend"
# shellcheck source=deploy/tests/fake_frontend.sh
. "$HERE/fake_frontend.sh"
fake_frontend "$FRONT"
(cd "$FRONT" && bash "$HERE/../pack-web.sh" "$WEB_SHA" "$WORK/artefact" && bash "$HERE/../pack-web.sh" "$OTHER_SHA" "$WORK/other") > /dev/null
ART="$WORK/artefact/rada-web-$WEB_SHA.tar.gz"
ART_ROOT_MODE="$(tar -tvzf "$ART" | awk 'NR == 1 {mode = $1} END {print mode}')"

reset_state() {
  rm -rf "$RADA_DEPLOY_BASE" "$HARNESS_STATE" "$RADA_SYSTEMD_DIR" "$HARNESS_LOG"
  mkdir -p "$HARNESS_STATE" "$RADA_SYSTEMD_DIR"
  : > "$HARNESS_LOG"
  touch "$HARNESS_STATE/legacy-unit-fmb-listener" "$HARNESS_STATE/active-fmb-listener" "$HARNESS_STATE/enabled-fmb-listener" "$HARNESS_STATE/ready-9101"
  cat > "$RADA_DEPLOY_ENV_FILE" <<ENV
RADA_DB_ADMIN_DSN=postgresql://rada_admin:pw@127.0.0.1:5433/postgres
RADA_DB_OWNER_DSN=postgresql://rada_admin:pw@127.0.0.1:5433/rada
RADA_UNITS=rada-listener
RADA_LEGACY_UNIT=fmb-listener
RADA_SOURCE_DIR=$SRC
RADA_LOCAL_POSTGRES=1
RADA_READY_TIMEOUT=4
ENV
}

check() { if eval "$2"; then echo "  ok   $1"; else echo "  FAIL $1"; FAILED=1; fi; }
run_deploy() {
  local output="$1"
  shift
  if bash "$DEPLOY" "$@" > "$output" 2>&1; then rc=0; else rc=$?; fi
}
run_mode() { if [ "$1" = check ]; then run_deploy "$2" check v1; else run_deploy "$2" v1; fi; }
current() { readlink "$RADA_DEPLOY_BASE/current" 2>/dev/null || echo none; }
log_has() { grep -qF -- "$1" "$HARNESS_LOG"; }
log_order() { awk -v a="$1" -v b="$2" 'index($0,a){ia=NR} index($0,b){ib=NR} END{exit !(ia && ib && ia<ib)}' "$HARNESS_LOG"; }
git_env() {
  sed -i '/^RADA_SOURCE_DIR=/d' "$RADA_DEPLOY_ENV_FILE"
  printf 'RADA_ARTEFACT_REPO=harness/rada\nRADA_ARTEFACT_TOKEN=%s\n' "$TOKEN" >> "$RADA_DEPLOY_ENV_FILE"
}
web_env() {
  sed -i "s/^RADA_UNITS=.*/RADA_UNITS='rada-listener rada-web-owner rada-web-office'/" "$RADA_DEPLOY_ENV_FILE"
  echo "RADA_MAP_STYLE_URL=$STYLE" >> "$RADA_DEPLOY_ENV_FILE"
  rm -f "$WORK/web-shared.env"
  for app in owner office; do
    printf 'RADA_WEB_ORIGIN=https://%s.example\nRADA_SESSION_KEY=%s\n' "$app" "$(hex32)" > "$WORK/web-$app.env"
    rm -f "$WORK/web-$app.env.harness-mode"
  done
  touch "$SRC/READY_OK" "$HARNESS_STATE/ready-3000" "$HARNESS_STATE/ready-3001"
  case "$1" in
    local) printf 'RADA_WEB_ARTEFACT=%s\n' "$2" >> "$RADA_DEPLOY_ENV_FILE" ;;
    github)
      git_env
      printf '%s\n' "$WEB_SHA" > "$HARNESS_STATE/git-head"
      cp "$2/rada-web-$WEB_SHA.tar.gz" "$HARNESS_STATE/web.tar.gz"
      cp "$2/rada-web-$WEB_SHA.tar.gz.sha256" "$HARNESS_STATE/web.tar.gz.sha256" ;;
  esac
}

echo "scenario 1: first deploy takes over port 5027 from the legacy unit"
reset_state; touch "$SRC/READY_OK"
run_deploy "$WORK/out1" v1
check "exit 0" "[ $rc = 0 ]"
check "current is v1" "[ \"\$(current)\" = \"$RADA_DEPLOY_BASE/releases/v1\" ]"
check "env-check before db init" "log_order 'radactl ops env-check --file' 'radactl db init'"
check "the units' user runs the release's python before the env-check" "log_order 'runuser -u rada -- test -x $RADA_DEPLOY_BASE/releases/v1/.venv/bin/python' 'radactl ops env-check'"
check "db init, lint, migrate before the switch" "log_order 'radactl db init' 'radactl db lint' && log_order 'radactl db lint' 'radactl db migrate' && log_order 'radactl db migrate' 'systemctl restart rada-listener'"
check "legacy unit disabled before the new unit starts" "log_order 'systemctl disable --now --quiet fmb-listener' 'systemctl restart rada-listener'"
check "legacy inactive, rada-listener active" "[ ! -f $HARNESS_STATE/active-fmb-listener ] && [ -f $HARNESS_STATE/active-rada-listener ]"
check "listener readiness endpoint checked" "log_has 'curl http://127.0.0.1:9101/readyz'"
check "hashed install only" "log_has '--require-hashes' && log_has '--no-index' && ! grep -q 'pip install .*rada\$' $HARNESS_LOG"
check "egress opened and closed" "log_order 'rada-egress open' 'rada-egress close'"
check "unit files installed" "[ -f $RADA_SYSTEMD_DIR/rada-listener.service ] && [ -f $RADA_SYSTEMD_DIR/rada-backup.timer ]"
check "RELEASE marker written" "[ -f $RADA_DEPLOY_BASE/releases/v1/apps/api/RELEASE ]"
check "release.env names the same release" "grep -qx \"RADA_RELEASE=\$(cat $RADA_DEPLOY_BASE/releases/v1/apps/api/RELEASE)\" $RADA_DEPLOY_BASE/releases/v1/release.env"
check "db init, lint and migrate read the release's db tree" "log_has 'radactl db init db_dir=$RADA_DEPLOY_BASE/releases/v1/apps/api/db' && log_has 'radactl db lint db_dir=$RADA_DEPLOY_BASE/releases/v1/apps/api/db' && log_has 'radactl db migrate db_dir=$RADA_DEPLOY_BASE/releases/v1/apps/api/db'"

echo "scenario 2: second deploy fails readiness and falls back to v1"
rm -f "$SRC/READY_OK"
run_deploy "$WORK/out2" v2
check "exit 1" "[ $rc = 1 ]"
check "current back on v1" "[ \"\$(current)\" = \"$RADA_DEPLOY_BASE/releases/v1\" ]"
check "reported the roll back" "grep -q 'DEPLOY FAILED' $WORK/out2 && grep -q 'rolled back to' $WORK/out2"
check "rada-listener active again" "[ -f $HARNESS_STATE/active-rada-listener ]"

echo "scenario 3: explicit rollback with a previous release"
run_deploy "$WORK/out3" rollback
check "exit 0" "[ $rc = 0 ]"
check "current stays on the previous release" "[ \"\$(current)\" = \"$RADA_DEPLOY_BASE/releases/v1\" ]"

echo "scenario 4: health reports the units"
run_deploy "$WORK/out4" health
check "exit 0 and lists the unit" "[ $rc = 0 ] && grep -q 'rada-listener ready' $WORK/out4"
check "names the holder of port 5027" "grep -q 'port 5027: held by rada-listener; expected rada-listener' $WORK/out4"

echo "scenario 5: rollback to the legacy unit when no previous release exists"
reset_state; touch "$SRC/READY_OK"
bash "$DEPLOY" v1 > /dev/null 2>&1
run_deploy "$WORK/out5" rollback
check "exit 0" "[ $rc = 0 ]"
check "legacy active, rada-listener stopped" "[ -f $HARNESS_STATE/active-fmb-listener ] && [ ! -f $HARNESS_STATE/active-rada-listener ]"
check "message names the legacy unit" "grep -q 'fmb-listener is serving port 5027 again' $WORK/out5"

echo "scenario 6: first deploy that never becomes ready restores the legacy unit"
reset_state; rm -f "$SRC/READY_OK"
run_deploy "$WORK/out6" v1
check "exit 1" "[ $rc = 1 ]"
check "legacy active again" "[ -f $HARNESS_STATE/active-fmb-listener ] && [ ! -f $HARNESS_STATE/active-rada-listener ]"
check "reported the legacy roll back" "grep -q 'rolled back to the legacy unit' $WORK/out6"

echo "scenario 7: no lockfile, no deploy"
reset_state; touch "$SRC/READY_OK"; mv "$SRC/apps/api/requirements.lock" "$SRC/lock.bak"
run_deploy "$WORK/out7" v9
mv "$SRC/lock.bak" "$SRC/apps/api/requirements.lock"
check "exit 1 before any unit changed" "[ $rc = 1 ] && grep -q 'requirements.lock is missing' $WORK/out7 && ! log_has 'systemctl restart'"
check "legacy untouched" "[ -f $HARNESS_STATE/active-fmb-listener ]"

echo "scenario 8: a release that is not a plain label is refused before anything changes"
reset_state; touch "$SRC/READY_OK"
run_deploy "$WORK/out8" '../escape'
check "exit 1 naming the rule" "[ $rc = 1 ] && grep -q 'must be letters, digits' $WORK/out8 && ! log_has 'systemctl restart'"
check "nothing created" "[ ! -e $RADA_DEPLOY_BASE/escape ] && [ ! -d $RADA_DEPLOY_BASE/releases ]"

echo "scenario 9: a release fetched from git must be a full commit SHA, and the checkout must be that commit"
reset_state; git_env
run_deploy "$WORK/out9a" main
check "a branch name is refused" "[ $rc = 1 ] && grep -q 'full 40-character commit SHA' $WORK/out9a && [ ! -d $RADA_DEPLOY_BASE/releases ]"
run_deploy "$WORK/out9b" 0123456789abcdef0123456789abcdef01234567
check "a checkout that is another commit is refused" "[ $rc = 1 ] && grep -q 'not the requested' $WORK/out9b && ! log_has 'systemctl restart'"
check "egress closed again" "log_order 'rada-egress open' 'rada-egress close'"

echo "scenario 10: a release left half installed is fetched again"
reset_state; touch "$SRC/READY_OK"
mkdir -p "$RADA_DEPLOY_BASE/releases/v1/apps/api"; touch "$RADA_DEPLOY_BASE/releases/v1/stale"
run_deploy "$WORK/out10" v1
check "exit 0 on a fresh copy" "[ $rc = 0 ] && grep -q 'not fully installed' $WORK/out10"
check "stale tree gone, marker written" "[ ! -e $RADA_DEPLOY_BASE/releases/v1/stale ] && [ -f $RADA_DEPLOY_BASE/releases/v1/apps/api/RELEASE ]"

echo "scenario 11: the web units install from a local artefact and gate on their readiness"
reset_state; web_env local "$ART"
run_deploy "$WORK/out11" v1
REL="$RADA_DEPLOY_BASE/releases/v1"
check "exit 0" "[ $rc = 0 ]"
check "both apps and node unpacked into the release" "[ -f $REL/web/owner/apps/web/owner/server.js ] && [ -f $REL/web/office/apps/web/office/server.js ] && [ -x $REL/web/node ]"
check "static files beside each server" "[ -f $REL/web/owner/apps/web/owner/.next/static/chunks/main.js ] && [ -f $REL/web/office/apps/web/office/.next/static/chunks/main.js ]"
check "the map worker ships in the owner's public dir" "[ -f $REL/web/owner/apps/web/owner/public/maplibre-gl-worker.mjs ]"
check "the API's one map style written for the web before its restart" "grep -qx 'RADA_MAP_STYLE_URL=$STYLE' $WORK/web-shared.env && [ ! -e $WORK/web-shared.env.new ]"
check "no .env file shipped" "[ -z \"\$(find $REL/web -name '.env*')\" ]"
check "the units' user reads web/ before the env-check" "log_order 'runuser -u rada -- find $REL/web' 'radactl ops env-check'"
check "readiness on 3000 and 3001" "log_has 'curl http://127.0.0.1:3000/api/health/ready' && log_has 'curl http://127.0.0.1:3001/api/health/ready'"
check "web units active, download dir gone" "[ -f $HARNESS_STATE/active-rada-web-owner ] && [ -f $HARNESS_STATE/active-rada-web-office ] && [ ! -e $REL/.web-download ]"
check "web/ is 750, and a dir and a file packed 0700 and 0600 come out 750 and 640" "[ -n \"\$(find $REL/web -maxdepth 0 -perm 750)\" ] && [ -n \"\$(find $REL/web/owner/apps/web/owner/locked -maxdepth 0 -perm 750)\" ] && [ -n \"\$(find $REL/web/owner/apps/web/owner/locked/only-owner.js -perm 640)\" ]"

echo "scenario 12: a web unit that never becomes ready hands port 5027 back to the legacy unit"
reset_state; web_env local "$ART"; rm -f "$HARNESS_STATE/ready-3001"
run_deploy "$WORK/out12" v1
check "exit 1 naming the unit" "[ $rc = 1 ] && grep -q 'rada-web-office is not ready' $WORK/out12"
check "legacy serving, every Rada unit stopped" "[ -f $HARNESS_STATE/active-fmb-listener ] && [ ! -f $HARNESS_STATE/active-rada-listener ] && [ ! -f $HARNESS_STATE/active-rada-web-owner ] && [ ! -f $HARNESS_STATE/active-rada-web-office ]"

echo "scenario 13: a missing or unsafe web env file stops the deploy before the database or any unit"
refused_web_env() {
  reset_state; web_env local "$ART"
  eval "$2"
  run_deploy "$WORK/out13" v1
  check "$1" "[ $rc = 1 ] && grep -qF -- \"$3\" $WORK/out13 && ! log_has 'radactl db init' && ! log_has 'systemctl restart' && [ -f $HARNESS_STATE/active-fmb-listener ] && [ ! -e $RADA_DEPLOY_BASE/current ]"
}
refused_web_env "missing file" "rm $WORK/web-office.env" "web-office.env for rada-web-office"
refused_web_env "readable by others" "echo root:644 > $WORK/web-owner.env.harness-mode" "web-owner.env must be root-owned and mode 0600"
refused_web_env "short session key" "sed -i 's/^RADA_SESSION_KEY=.*/RADA_SESSION_KEY=abc123/' $WORK/web-owner.env" "RADA_SESSION_KEY must be 64 hex"
refused_web_env "plain-http origin" "sed -i 's#^RADA_WEB_ORIGIN=.*#RADA_WEB_ORIGIN=http://owner.example#' $WORK/web-owner.env" "RADA_WEB_ORIGIN must be https"
refused_web_env "origin with a path" "sed -i 's#^RADA_WEB_ORIGIN=.*#RADA_WEB_ORIGIN=https://owner.example/#' $WORK/web-owner.env" "RADA_WEB_ORIGIN must be https"
refused_web_env "one key for both apps" "grep '^RADA_SESSION_KEY=' $WORK/web-owner.env > $WORK/key; sed -i '/^RADA_SESSION_KEY=/d' $WORK/web-office.env; cat $WORK/key >> $WORK/web-office.env" "reuses another web app"
refused_web_env "no map style for the web" "sed -i '/^RADA_MAP_STYLE_URL=/d' $RADA_DEPLOY_ENV_FILE" "set RADA_MAP_STYLE_URL in"
refused_web_env "a second map style in a web env file" "echo RADA_MAP_STYLE_URL=$STYLE >> $WORK/web-owner.env" "web-owner.env sets RADA_MAP_STYLE_URL"

echo "scenario 14: an artefact that fails its checksum stops the deploy before any unit"
mkdir -p "$WORK/tampered"; cp "$ART" "$ART.sha256" "$WORK/tampered/"; printf x >> "$WORK/tampered/rada-web-$WEB_SHA.tar.gz"
reset_state; web_env local "$WORK/tampered/rada-web-$WEB_SHA.tar.gz"
run_deploy "$WORK/out14" v1
check "refused, nothing unpacked, release left for a fresh fetch" "[ $rc = 1 ] && grep -q 'fails its checksum' $WORK/out14 && [ ! -e $RADA_DEPLOY_BASE/releases/v1/web ] && [ ! -f $RADA_DEPLOY_BASE/releases/v1/apps/api/RELEASE ]"
check "no unit touched" "! log_has 'systemctl restart' && [ -f $HARNESS_STATE/active-fmb-listener ]"

echo "scenario 15: the dry run installs and checks beside current and changes nothing that serves"
reset_state; web_env local "$ART"
run_deploy "$WORK/out15a" check v1
check "exit 0 and says so" "[ $rc = 0 ] && grep -q 'dry run passed for v1' $WORK/out15a"
check "release and web tree installed" "[ -f $RADA_DEPLOY_BASE/releases/v1/apps/api/RELEASE ] && [ -f $RADA_DEPLOY_BASE/releases/v1/web/owner/apps/web/owner/server.js ]"
check "env, db lint and nginx checked" "log_has 'radactl ops env-check' && log_has 'radactl db lint' && log_has 'nginx -t -q'"
check "the dry run lints the release's db tree" "log_has 'radactl db lint db_dir=$RADA_DEPLOY_BASE/releases/v1/apps/api/db'"
check "the dry run leaves web/ at 750 for the units' group" "[ -n \"\$(find $RADA_DEPLOY_BASE/releases/v1/web -maxdepth 0 -perm 750)\" ]"
check "no migration, symlink, unit file, shared web env or unit change" "! log_has 'radactl db init' && ! log_has 'radactl db migrate' && [ ! -e $RADA_DEPLOY_BASE/current ] && [ -z \"\$(ls -A $RADA_SYSTEMD_DIR)\" ] && [ ! -e $WORK/web-shared.env ] && ! log_has 'systemctl daemon-reload' && ! log_has 'systemctl restart' && ! log_has 'systemctl disable' && [ -f $HARNESS_STATE/active-fmb-listener ]"
run_deploy "$WORK/out15b" v1
check "the deploy that follows reuses the checked release" "[ $rc = 0 ] && ! grep -q 'copying' $WORK/out15b && [ \"\$(current)\" = \"$RADA_DEPLOY_BASE/releases/v1\" ]"
: > "$HARNESS_LOG"
run_deploy "$WORK/out15c" check v2
check "a dry run of the next release leaves current and the units alone" "[ $rc = 0 ] && [ \"\$(current)\" = \"$RADA_DEPLOY_BASE/releases/v1\" ] && ! log_has 'systemctl' && [ -f $HARNESS_STATE/active-rada-listener ]"
touch "$HARNESS_STATE/nginx-bad"
run_deploy "$WORK/out15d" check v2
check "a failing nginx -t fails the dry run" "[ $rc = 1 ] && grep -q 'nginx -t fails' $WORK/out15d"

echo "scenario 16: the web artefact is the commit's build in CI's web-builds prerelease, with the token kept off argv"
reset_state; web_env github "$WORK/artefact"
run_deploy "$WORK/out16" "$WEB_SHA"
REL="$RADA_DEPLOY_BASE/releases/$WEB_SHA"
check "exit 0, the commit's web tree installed" "[ $rc = 0 ] && [ -f $REL/web/office/apps/web/office/server.js ] && grep -qx 'release=$WEB_SHA' $REL/web/MANIFEST"
check "asked GitHub for the web-builds prerelease over https only" "grep -q -- \"curl-argv .*--proto =https --proto-redir =https .*releases/tags/web-builds\" $HARNESS_LOG"
check "downloaded both of the commit's assets as raw bytes" "grep -q 'releases/assets/7$' $HARNESS_LOG && grep -q 'releases/assets/8$' $HARNESS_LOG && grep -qF 'Accept: application/octet-stream' $HARNESS_STATE/curl-config"
check "never downloaded another commit's build" "! grep -q 'releases/assets/5' $HARNESS_LOG"
check "the token travels on stdin, never in argv or the output" "grep -qF 'Authorization: Bearer $TOKEN' $HARNESS_STATE/curl-config && ! grep -qF '$TOKEN' $HARNESS_LOG && ! grep -qF '$TOKEN' $WORK/out16"
check "downloaded inside the egress window" "log_order 'rada-egress open' 'curl-argv' && log_order 'curl-argv' 'rada-egress close'"

echo "scenario 17: an artefact built from another commit is refused"
mkdir -p "$WORK/swapped"; cp "$WORK/other/rada-web-$OTHER_SHA.tar.gz" "$WORK/swapped/rada-web-$WEB_SHA.tar.gz"
(cd "$WORK/swapped" && sha256sum "rada-web-$WEB_SHA.tar.gz" > "rada-web-$WEB_SHA.tar.gz.sha256")
reset_state; web_env github "$WORK/swapped"
run_deploy "$WORK/out17" "$WEB_SHA"
check "refused before any unit, egress closed" "[ $rc = 1 ] && grep -q 'built from another commit' $WORK/out17 && ! log_has 'systemctl restart' && log_order 'rada-egress open' 'rada-egress close'"

echo "scenario 18: no web build for the commit, or one without its checksum, no deploy"
reset_state; web_env github "$WORK/artefact"; touch "$HARNESS_STATE/no-release"
run_deploy "$WORK/out18" "$WEB_SHA"
check "refused naming the web build" "[ $rc = 1 ] && grep -q 'CI published no web build rada-web-$WEB_SHA.tar.gz' $WORK/out18 && ! log_has 'systemctl restart'"
reset_state; web_env github "$WORK/artefact"; touch "$HARNESS_STATE/no-sum"
run_deploy "$WORK/out18b" "$WEB_SHA"
check "a build without the .sha256 is refused before any download" "[ $rc = 1 ] && grep -q 'CI published no web build rada-web-$WEB_SHA.tar.gz' $WORK/out18b && ! grep -q 'releases/assets/' $HARNESS_LOG && ! log_has 'systemctl restart'"

echo "scenario 19: a release from git ships only when its commit's CI run is green, with or without web units"
reset_state; web_env github "$WORK/artefact"; touch "$HARNESS_STATE/ci-red"
run_deploy "$WORK/out19a" "$WEB_SHA"
check "web: refused naming CI, before the clone and the download, no unit" "[ $rc = 1 ] && grep -q 'no green CI run for $WEB_SHA' $WORK/out19a && [ ! -e $RADA_DEPLOY_BASE/releases/$WEB_SHA ] && ! grep -q 'repos/harness/rada/releases' $HARNESS_LOG && ! log_has 'systemctl restart'"
reset_state; git_env; printf '%s\n' "$WEB_SHA" > "$HARNESS_STATE/git-head"; touch "$HARNESS_STATE/ci-red" "$SRC/READY_OK"
run_deploy "$WORK/out19b" "$WEB_SHA"
check "API only: refused the same way, egress closed again" "[ $rc = 1 ] && grep -q 'no green CI run for $WEB_SHA' $WORK/out19b && [ ! -e $RADA_DEPLOY_BASE/releases/$WEB_SHA ] && log_order 'rada-egress open' 'rada-egress close' && ! log_has 'systemctl restart'"
rm -f "$HARNESS_STATE/ci-red"; : > "$HARNESS_LOG"
run_deploy "$WORK/out19c" check "$WEB_SHA"
check "API only: the dry run passes once CI is green, asking GitHub once" "[ $rc = 0 ] && [ \"\$(grep -c 'actions/runs?head_sha=$WEB_SHA' $HARNESS_LOG)\" = 1 ] && ! grep -q 'repos/harness/rada/releases' $HARNESS_LOG"
reset_state; sed -i '/^RADA_SOURCE_DIR=/d' "$RADA_DEPLOY_ENV_FILE"; printf '%s\n' "$WEB_SHA" > "$HARNESS_STATE/git-head"
run_deploy "$WORK/out19d" "$WEB_SHA"
check "a release from git without the CI token is refused before the clone" "[ $rc = 1 ] && grep -q 'set RADA_ARTEFACT_REPO and RADA_ARTEFACT_TOKEN' $WORK/out19d && [ ! -e $RADA_DEPLOY_BASE/releases/$WEB_SHA ]"

echo "scenario 20: pack-web.sh refuses an owner build without the map worker"
mv "$FRONT/apps/web/owner/public/maplibre-gl-worker.mjs" "$WORK/worker.bak"
if (cd "$FRONT" && bash "$HERE/../pack-web.sh" "$WEB_SHA" "$WORK/no-worker") > "$WORK/out19" 2>&1; then rc=0; else rc=$?; fi
mv "$WORK/worker.bak" "$FRONT/apps/web/owner/public/maplibre-gl-worker.mjs"
check "refused, nothing packed" "[ $rc = 1 ] && grep -q 'no public/maplibre-gl-worker.mjs' $WORK/out19 && [ ! -e $WORK/no-worker ]"
check "the archive's root entry is 0755, not mktemp's 0700" "[ '$ART_ROOT_MODE' = drwxr-xr-x ]"

echo "scenario 21: a release whose db/migrations holds no .sql is refused before any radactl call"
mv "$SRC/apps/api/db/migrations/0001_init.sql" "$WORK/0001_init.sql.bak"
for mode in deploy check; do
  reset_state
  run_mode "$mode" "$WORK/out21-$mode"
  check "$mode: refused, no radactl call, no current, legacy still active" "[ $rc = 1 ] && grep -q 'holds no .sql file' $WORK/out21-$mode && ! grep -q '^radactl ' $HARNESS_LOG && [ ! -e $RADA_DEPLOY_BASE/current ] && [ -f $HARNESS_STATE/active-fmb-listener ]"
done
mv "$WORK/0001_init.sql.bak" "$SRC/apps/api/db/migrations/0001_init.sql"

legacy_untouched() { ! grep -qE 'systemctl (enable|start|restart|disable)( --[a-z]+)* fmb-listener$' "$HARNESS_LOG"; }
apps_only() {
  sed -i 's/^RADA_UNITS=.*/RADA_UNITS=rada-api/' "$RADA_DEPLOY_ENV_FILE"
  touch "$SRC/READY_OK" "$HARNESS_STATE/ready-8000" "$HARNESS_STATE/ready-9102"
}

echo "scenario 22: after the swap, a deploy leaves the stopped legacy unit off, and every fall-back is the previous release"
reset_state; touch "$SRC/READY_OK"
bash "$DEPLOY" v1 > /dev/null 2>&1
: > "$HARNESS_LOG"
run_deploy "$WORK/out22a" v2
check "(i) v2 replaces v1 with the legacy unit already off" "[ $rc = 0 ] && [ \"\$(current)\" = \"$RADA_DEPLOY_BASE/releases/v2\" ]"
check "(i) the legacy unit is neither stopped again nor started" "legacy_untouched && [ ! -f $HARNESS_STATE/active-fmb-listener ] && [ ! -f $HARNESS_STATE/enabled-fmb-listener ]"
run_deploy "$WORK/out22b" rollback
check "(ii) rollback goes to v1, never the legacy unit" "[ $rc = 0 ] && [ \"\$(current)\" = \"$RADA_DEPLOY_BASE/releases/v1\" ] && [ -f $HARNESS_STATE/active-rada-listener ] && legacy_untouched"
rm -f "$SRC/READY_OK"
run_deploy "$WORK/out22c" v3
touch "$SRC/READY_OK"
check "(ii) a failed v3 falls back to v1, never the legacy unit" "[ $rc = 1 ] && grep -q 'rolled back to $RADA_DEPLOY_BASE/releases/v1' $WORK/out22c && [ ! -f $HARNESS_STATE/active-fmb-listener ] && legacy_untouched"
check "each run's output ends with its exit code" "awk 'END {exit !/deploy.sh exit 0\$/}' $WORK/out22a && awk 'END {exit !/deploy.sh exit 1\$/}' $WORK/out22c"

echo "scenario 23: an apps-only deploy leaves port 5027 with the legacy unit"
reset_state; apps_only
run_deploy "$WORK/out23a" check v1
check "(iv) the dry run passes, says 5027 stays with the legacy unit, and changes nothing" "[ $rc = 0 ] && grep -q 'would migrate, leave port 5027 with fmb-listener, then restart: rada-api' $WORK/out23a && ! log_has 'radactl db init' && ! log_has 'systemctl' && [ ! -e $RADA_DEPLOY_BASE/current ]"
run_deploy "$WORK/out23b" v1
check "exit 0, rada-api serving v1" "[ $rc = 0 ] && [ \"\$(current)\" = \"$RADA_DEPLOY_BASE/releases/v1\" ] && [ -f $HARNESS_STATE/active-rada-api ]"
check "the legacy unit keeps 5027, and rada-listener is never started" "grep -q 'leaving fmb-listener on port 5027' $WORK/out23b && [ -f $HARNESS_STATE/active-fmb-listener ] && [ -f $HARNESS_STATE/enabled-fmb-listener ] && legacy_untouched && [ ! -f $HARNESS_STATE/active-rada-listener ] && ! log_has 'systemctl restart rada-listener'"

echo "scenario 24: an apps-only deploy or dry run is refused while the legacy unit does not hold port 5027"
for mode in deploy check; do
  reset_state; apps_only; rm -f "$HARNESS_STATE/active-fmb-listener"
  run_mode "$mode" "$WORK/out24-$mode"
  check "$mode: refused before the fetch, nothing run or started" "[ $rc = 1 ] && grep -q 'held by nothing; start fmb-listener first' $WORK/out24-$mode && [ ! -e $RADA_DEPLOY_BASE/releases/v1 ] && ! grep -q '^radactl ' $HARNESS_LOG && ! log_has 'systemctl restart'"
done

echo "scenario 25: a config that names no listener for port 5027 is refused"
for mode in deploy check; do
  reset_state; apps_only; sed -i 's/^RADA_LEGACY_UNIT=.*/RADA_LEGACY_UNIT=/' "$RADA_DEPLOY_ENV_FILE"
  run_mode "$mode" "$WORK/out25-$mode"
  check "$mode: refused naming both keys, legacy still serving" "[ $rc = 1 ] && grep -q 'nothing would serve port 5027' $WORK/out25-$mode && [ ! -e $RADA_DEPLOY_BASE/releases/v1 ] && [ -f $HARNESS_STATE/active-fmb-listener ]"
done

echo "scenario 26: (iii) rada-listener is not ready while another process holds port 5027"
reset_state; touch "$SRC/READY_OK"; echo fmb-listener > "$HARNESS_STATE/stuck-5027"
run_deploy "$WORK/out26a" v1
check "a legacy process left on the port fails the deploy back to the legacy unit" "[ $rc = 1 ] && grep -q 'rada-listener is not ready' $WORK/out26a && grep -q 'rolled back to the legacy unit' $WORK/out26a && [ -f $HARNESS_STATE/active-fmb-listener ] && [ ! -f $HARNESS_STATE/active-rada-listener ]"
reset_state; touch "$SRC/READY_OK"
bash "$DEPLOY" v1 > /dev/null 2>&1
echo stray > "$HARNESS_STATE/stuck-5027"
run_deploy "$WORK/out26b" health
check "health names the stray holder and fails" "[ $rc = 1 ] && grep -q 'rada-listener NOT READY' $WORK/out26b && grep -q 'port 5027: held by stray; expected rada-listener' $WORK/out26b"

echo "scenario 27: a release the units' user cannot run or read is refused before the env-check, in both modes"
for what in test find; do
  case "$what" in test) want='cannot run .*/.venv/bin/python' ;; find) want='cannot read under .*/web: .*/web/denied' ;; esac
  for mode in deploy check; do
    reset_state; web_env local "$ART"; echo "$what" > "$HARNESS_STATE/rada-denied"
    run_mode "$mode" "$WORK/out27-$what-$mode"
    check "$what, $mode: refused naming the path, no env-check or db call, legacy serving" "[ $rc = 1 ] && grep -q '$want' $WORK/out27-$what-$mode && ! log_has 'radactl ops env-check' && ! grep -q '^radactl db' $HARNESS_LOG && [ -f $HARNESS_STATE/active-fmb-listener ] && [ ! -e $RADA_DEPLOY_BASE/current ]"
  done
done

if [ "$FAILED" = 0 ]; then echo "deploy harness: all scenarios passed"; else echo "deploy harness: FAILED"; for f in "$WORK"/out*; do echo "--- $f"; cat "$f"; done; echo "--- calls"; cat "$HARNESS_LOG"; exit 1; fi
