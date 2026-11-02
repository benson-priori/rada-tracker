#!/usr/bin/env bash
# deploy.sh's web install run as root, as on the droplet. Root's tar restores an archive's modes exactly, where a
# non-root tar applies its umask, so deploy_harness.sh (non-root) could not see release 079fed1's web/ come out 0700
# and stop rada-web-owner with CHDIR "Permission denied". This packs the fake frontend with pack-web.sh, installs it
# with fetch_web taken from deploy.sh, closes the release to others as fetch_release does, and checks that the units'
# group can open what the units run. It does the same for copy_source, whose tar kept /root/rada-src's 0700 dirs on
# release eff7c1e. Linux only, as root: CI's deploy-scripts job runs
# `sudo bash deploy/tests/web_modes_root.sh`.
set -euo pipefail

HERE="$(cd "$(dirname "$0")" && pwd)"
[ "$(id -u)" = 0 ] || { echo "web_modes_root.sh: run as root" >&2; exit 2; }
WORK="$(mktemp -d)"
trap 'rm -rf "$WORK"' EXIT
chmod 0755 "$WORK"
SHA=3333333333333333333333333333333333333333
UNIT_USER=nobody
UNIT_GROUP="$(id -gn "$UNIT_USER")"
FAILED=0
check() { if eval "$2"; then echo "  ok   $1"; else echo "  FAIL $1"; FAILED=1; fi; }

mkdir -p "$WORK/bin"
printf '#!/usr/bin/env bash\necho v24.0.0\n' > "$WORK/bin/node"
chmod 0755 "$WORK/bin/node"
export PATH="$WORK/bin:$PATH"

# shellcheck source=deploy/tests/fake_frontend.sh
. "$HERE/fake_frontend.sh"
fake_frontend "$WORK/frontend"
(cd "$WORK/frontend" && bash "$HERE/../pack-web.sh" "$SHA" "$WORK/artefact") > /dev/null
LOCKED_MODE="$(tar -tvzf "$WORK/artefact/rada-web-$SHA.tar.gz" | awk '$NF ~ /\/locked\/$/ {mode = $1} END {print mode}')"

eval "$(sed -n -e '/^log() {/p' -e '/^die() {/p' -e '/^web_units() {/,/^}/p' -e '/^fetch_web() {/,/^}/p' \
  -e '/^copy_source() {/,/^}/p' -e '/^check_unit_access() {/,/^}/p' "$HERE/../deploy.sh")"
# shellcheck disable=SC2034
UNITS="rada-web-owner rada-web-office" WEB_ARTEFACT="$WORK/artefact/rada-web-$SHA.tar.gz" SOURCE_DIR=
target="$WORK/release"
mkdir -p "$target"
fetch_web "$SHA" "$target" > /dev/null
mkdir -p "$target/.venv/bin"
install -m 0750 /bin/true "$target/.venv/bin/python"
chown -R "root:$UNIT_GROUP" "$target"
chmod -R o-rwx "$target"
OWNER="$target/web/owner/apps/web/owner"

echo "web install as root"
check "the fixture packs locked/ as 0700, so root's tar has a mode to keep" "[ '$LOCKED_MODE' = drwx------ ]"
check "web/ is 750" "[ \"\$(stat -c %a $target/web)\" = 750 ]"
check "a dir packed 0700 comes out 750" "[ \"\$(stat -c %a $OWNER/locked)\" = 750 ]"
check "a file packed 0600 comes out 640" "[ \"\$(stat -c %a $OWNER/locked/only-owner.js)\" = 640 ]"
check "nothing under web/ is open to others" "[ -z \"\$(find $target/web -perm /o=rwx -print -quit)\" ]"
check "the units' group runs web/node" "runuser -u $UNIT_USER -- test -x $target/web/node"
check "the units' group reads server.js and the file packed 0600" \
  "runuser -u $UNIT_USER -- cat $OWNER/server.js $OWNER/locked/only-owner.js > /dev/null"

echo "deploy.sh's access check as the units' user"
mkdir -m 0700 "$WORK/private"
access() { (cd "$WORK/private" && check_unit_access "$target") > "$WORK/access.out" 2>&1; }
check "passes on the installed release, run from a dir the units' user cannot enter" "access"
chmod 0700 "$OWNER/locked"
check "refuses a dir the units' user cannot enter, naming it" \
  "! access && grep -q 'cannot read under $target/web: .*$OWNER/locked' $WORK/access.out"
chmod 0750 "$OWNER/locked"
chmod 0640 "$target/.venv/bin/python"
check "refuses a python the units' user cannot run" "! access && grep -q 'cannot run $target/.venv/bin/python' $WORK/access.out"
chmod 0750 "$target/.venv/bin/python"
check "passes again once the modes are back" "access"

echo "source copy as root (RADA_SOURCE_DIR=/root/rada-src, release eff7c1e)"
# shellcheck disable=SC2034
APP_DIR=apps/api
SRC="$WORK/rada-src"
mkdir -p "$SRC/apps/api/rada" "$SRC/.git"
printf 'x = 1\n' > "$SRC/apps/api/rada/core.py"
printf '#!/bin/sh\n' > "$SRC/apps/api/run.sh"
chmod 0700 "$SRC" "$SRC/apps" "$SRC/apps/api" "$SRC/apps/api/rada"
chmod 0600 "$SRC/apps/api/rada/core.py"
chmod 0700 "$SRC/apps/api/run.sh"
copied="$WORK/copied"
copy_source "$SRC" "$copied"
chown -R "root:$UNIT_GROUP" "$copied"
chmod -R o-rwx "$copied"
check "a source dir checked out 0700 comes out 750" "[ \"\$(stat -c %a $copied/apps/api/rada)\" = 750 ]"
check "a source file checked out 0600 comes out 640" "[ \"\$(stat -c %a $copied/apps/api/rada/core.py)\" = 640 ]"
check "a script checked out 0700 comes out 750" "[ \"\$(stat -c %a $copied/apps/api/run.sh)\" = 750 ]"
check "the units' group reads the copied source" "runuser -u $UNIT_USER -- cat $copied/apps/api/rada/core.py > /dev/null"
check "the copy leaves .git behind" "[ ! -e $copied/.git ]"

if [ "$FAILED" = 0 ]; then echo "web modes as root: all checks passed"; else echo "web modes as root: FAILED"; exit 1; fi
