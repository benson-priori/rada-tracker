#!/usr/bin/env bash
# Exercises deploy/deploy.sh end to end with stubbed system commands (systemctl, ss, curl, pip, radactl, git,
# python3.13) so the control flow is proven before the first run on a real host: hashed-only install, legacy
# unit hand-over, readiness gate, automatic fall-back to the previous release or to the legacy unit, explicit
# rollback, refusal without a lockfile. Linux only (symlinks and GNU coreutils). Run by tests/ops/test_deploy_sh.py.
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

mkdir -p "$STUBS" "$HARNESS_STATE" "$RADA_SYSTEMD_DIR" "$SRC/apps/api" "$SRC/deploy/systemd"
cp "$HERE/../systemd/"*.service "$HERE/../systemd/"*.timer "$SRC/deploy/systemd/"
printf '[project]\nname = "rada"\n' > "$SRC/apps/api/pyproject.toml"
printf 'x==1 \\\n    --hash=sha256:00\n' > "$SRC/apps/api/requirements.lock"

stub() { printf '#!/usr/bin/env bash\n%s\n' "$2" > "$STUBS/$1"; chmod +x "$STUBS/$1"; }
stub id 'echo 0'
stub stat 'echo root:600'
stub useradd 'exit 0'
stub chown 'exit 0'
stub chmod 'exit 0'
stub journalctl 'echo "(journal)"'
stub git 'echo deadbeef'
stub rada-egress 'echo "rada-egress $*" >> "$HARNESS_LOG"'
stub ss 'if [ -f "$HARNESS_STATE/active-rada-listener" ] || [ -f "$HARNESS_STATE/active-fmb-listener" ]; then echo "LISTEN 0 4096 0.0.0.0:5027 0.0.0.0:*"; fi'
stub curl 'url="${@: -1}"; port="${url##*:}"; port="${port%%/*}"; echo "curl $url" >> "$HARNESS_LOG"
if [ -f "$HARNESS_STATE/ready-$port" ] && [ -f "$RADA_DEPLOY_BASE/current/READY_OK" ]; then exit 0; else exit 22; fi'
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
echo "radactl $*" >> "$HARNESS_LOG"
case "$1 $2" in
  "db init"|"db lint"|"db migrate") exit 0 ;;
  "canary --help") exit 1 ;;
  *) exit 0 ;;
esac
EOF
chmod +x "$STUBS/pip-stub" "$STUBS/radactl-stub"
stub python3.13 'if [ "$1" = -m ] && [ "$2" = venv ]; then mkdir -p "$3/bin"; cp "'"$STUBS"'/pip-stub" "$3/bin/pip"; cp "'"$STUBS"'/radactl-stub" "$3/bin/radactl"; chmod +x "$3/bin/"*; fi'
export PATH="$STUBS:$PATH"

reset_state() {
  rm -rf "$RADA_DEPLOY_BASE" "$HARNESS_STATE" "$RADA_SYSTEMD_DIR" "$HARNESS_LOG"
  mkdir -p "$HARNESS_STATE" "$RADA_SYSTEMD_DIR"
  : > "$HARNESS_LOG"
  touch "$HARNESS_STATE/legacy-unit-fmb-listener" "$HARNESS_STATE/active-fmb-listener" "$HARNESS_STATE/enabled-fmb-listener" "$HARNESS_STATE/ready-9101"
  cat > "$RADA_DEPLOY_ENV_FILE" <<ENV
RADA_DB_ADMIN_DSN=postgresql://rada_admin:pw@127.0.0.1:5432/postgres
RADA_DB_OWNER_DSN=postgresql://rada_admin:pw@127.0.0.1:5432/rada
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
current() { readlink "$RADA_DEPLOY_BASE/current" 2>/dev/null || echo none; }
log_has() { grep -qF -- "$1" "$HARNESS_LOG"; }
log_order() { awk -v a="$1" -v b="$2" 'index($0,a){ia=NR} index($0,b){ib=NR} END{exit !(ia && ib && ia<ib)}' "$HARNESS_LOG"; }

echo "scenario 1: first deploy takes over port 5027 from the legacy unit"
reset_state; touch "$SRC/READY_OK"
run_deploy "$WORK/out1" v1
check "exit 0" "[ $rc = 0 ]"
check "current is v1" "[ \"\$(current)\" = \"$RADA_DEPLOY_BASE/releases/v1\" ]"
check "env-check before db init" "log_order 'radactl ops env-check --file' 'radactl db init'"
check "db init, lint, migrate before the switch" "log_order 'radactl db init' 'radactl db lint' && log_order 'radactl db lint' 'radactl db migrate' && log_order 'radactl db migrate' 'systemctl restart rada-listener'"
check "legacy unit disabled before the new unit starts" "log_order 'systemctl disable --now --quiet fmb-listener' 'systemctl restart rada-listener'"
check "legacy inactive, rada-listener active" "[ ! -f $HARNESS_STATE/active-fmb-listener ] && [ -f $HARNESS_STATE/active-rada-listener ]"
check "listener readiness endpoint checked" "log_has 'curl http://127.0.0.1:9101/readyz'"
check "hashed install only" "log_has '--require-hashes' && log_has '--no-index' && ! grep -q 'pip install .*rada\$' $HARNESS_LOG"
check "egress opened and closed" "log_order 'rada-egress open' 'rada-egress close'"
check "unit files installed" "[ -f $RADA_SYSTEMD_DIR/rada-listener.service ] && [ -f $RADA_SYSTEMD_DIR/rada-backup.timer ]"
check "RELEASE marker written" "[ -f $RADA_DEPLOY_BASE/releases/v1/apps/api/RELEASE ]"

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
reset_state; sed -i '/^RADA_SOURCE_DIR=/d' "$RADA_DEPLOY_ENV_FILE"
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

if [ "$FAILED" = 0 ]; then echo "deploy harness: all scenarios passed"; else echo "deploy harness: FAILED"; for f in "$WORK"/out*; do echo "--- $f"; cat "$f"; done; echo "--- calls"; cat "$HARNESS_LOG"; exit 1; fi
