# shellcheck shell=bash
# Sourced by the deploy tests. fake_frontend <dir> lays out apps/frontend as `npm run build:web` leaves it, for
# pack-web.sh to pack: both standalone apps with their static files and an .env file pack-web.sh must strip, the
# owner's map worker, and owner/locked/only-owner.js packed as a 0700 dir holding a 0600 file, which the install
# step has to open up to the units' group.
fake_frontend() {
  local front="$1" app locked="$1/apps/web/owner/.next/standalone/apps/web/owner/locked"
  for app in owner office; do
    mkdir -p "$front/apps/web/$app/.next/standalone/apps/web/$app" "$front/apps/web/$app/.next/static/chunks"
    echo "// $app" > "$front/apps/web/$app/.next/standalone/apps/web/$app/server.js"
    echo "NEXT_PUBLIC_HARNESS=1" > "$front/apps/web/$app/.next/standalone/apps/web/$app/.env.production"
    echo "// chunk" > "$front/apps/web/$app/.next/static/chunks/main.js"
  done
  mkdir -p "$front/apps/web/owner/public"
  echo "// worker" > "$front/apps/web/owner/public/maplibre-gl-worker.mjs"
  mkdir -p "$locked"
  echo "// locked" > "$locked/only-owner.js"
  chmod 0600 "$locked/only-owner.js"
  chmod 0700 "$locked"
}
