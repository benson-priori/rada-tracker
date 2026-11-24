#!/usr/bin/env bash
# Start both standalone web servers from the packed release artefact with the `node` on PATH, and fail on a crash
# or a 5xx. CI runs it from apps/frontend twice: under the Node that built the artefact, and under MochaHost's Node
# line (the user's decision, 2026-10-30: the web apps run there as cPanel Node.js apps), so server code that needs
# a newer Node fails the build, not the host. The API is tooling/bff-fixture-server.mjs on loopback. The env is
# throwaway and generated here, and client-IP signing is on, so that code path runs too.
#
#   smoke-web.sh <artefact-dir>
set -euo pipefail

DIR="${1:?usage: smoke-web.sh <artefact-dir>}"
WORK="$(mktemp -d)"
PIDS=()
trap 'kill "${PIDS[@]}" 2>/dev/null || true; rm -rf "$WORK"' EXIT

fail() {
  echo "smoke-web.sh: $*" >&2
  for log in "$WORK"/*.log; do echo "--- $log" >&2; tail -n 40 "$log" >&2; done
  exit 1
}

start() {
  local app="$1" port="$2"
  env -i PATH="$PATH" HOME="$WORK" NODE_ENV=production PORT="$port" HOSTNAME=127.0.0.1 NEXT_TELEMETRY_DISABLED=1 \
    RADA_API_BASE_URL=http://127.0.0.1:18000 RADA_WEB_ORIGIN="https://$app.smoke.invalid" \
    RADA_SESSION_KEY="$(openssl rand -hex 32)" RADA_CLIENT_IP_KEY_ID="$app-1" \
    RADA_CLIENT_IP_KEY="$(openssl rand -base64 48 | tr '+/' '-_')" RADA_CLIENT_IP_SOURCE=x-forwarded-for-last \
    RADA_MAP_STYLE_URL=https://tiles.openfreemap.org/styles/liberty \
    node "$WORK/$app/apps/web/$app/server.js" > "$WORK/$app.log" 2>&1 &
  PIDS+=("$!")
}

wait_live() {
  local app="$1" port="$2" pid="$3" tries=0
  until curl -fsS -o /dev/null --max-time 2 "http://127.0.0.1:$port/api/health/live"; do
    kill -0 "$pid" 2>/dev/null || fail "$app exited before it answered"
    tries=$((tries + 1))
    [ "$tries" -lt 60 ] || fail "$app did not answer on $port within 60 s"
    sleep 1
  done
}

expect() {
  local app="$1" port="$2" path="$3" want="$4" status
  status="$(curl -sS -o /dev/null -w '%{http_code}' --max-time 10 -H 'X-Forwarded-For: 203.0.113.7' \
    "http://127.0.0.1:$port$path")" || fail "$app $path: no answer"
  case "$want" in
    200) [ "$status" = 200 ] || fail "$app $path answered $status, not 200" ;;
    ok) [ "$status" -ge 200 ] && [ "$status" -lt 500 ] || fail "$app $path answered $status" ;;
  esac
  echo "smoke-web.sh: $app $path $status"
}

tar -C "$WORK" -xzf "$(find "$DIR" -maxdepth 1 -name 'rada-web-*.tar.gz' | head -n 1)"
echo "smoke-web.sh: node $(node --version)"
node tooling/bff-fixture-server.mjs > "$WORK/api.log" 2>&1 &
PIDS+=("$!")

port=3000
for app in owner office; do
  start "$app" "$port"
  wait_live "$app" "$port" "${PIDS[-1]}"
  expect "$app" "$port" /api/health/ready 200
  expect "$app" "$port" / ok
  expect "$app" "$port" /api/auth/status ok
  kill -0 "${PIDS[-1]}" 2>/dev/null || fail "$app exited after serving"
  port=$((port + 1))
done
echo "smoke-web.sh: both web apps start and serve on node $(node --version)"
