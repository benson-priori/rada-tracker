#!/usr/bin/env bash
# Pack the two Next web apps, built with `output: "standalone"`, and the Node runtime that built them into one
# release artefact, so the droplet never runs npm (its deploy egress has no npm registry). Run by CI from
# apps/frontend after `npm run build:web`:
#
#   pack-web.sh <commit-sha> <out-dir>
#
# Writes <out-dir>/rada-web-<sha>.tar.gz and its .sha256. Inside: node, owner/ and office/ (each a standalone tree
# with its static files), and MANIFEST (release, node version). deploy.sh unpacks it into <release>/web; the units
# start web/node web/<app>/apps/web/<app>/server.js, so a different standalone layout fails here, not on the host.
set -euo pipefail

SHA="${1:?usage: pack-web.sh <commit-sha> <out-dir>}"
OUT="${2:?usage: pack-web.sh <commit-sha> <out-dir>}"
[[ "$SHA" =~ ^[0-9a-f]{40}$ ]] || { echo "pack-web.sh: $SHA is not a full commit SHA" >&2; exit 1; }
STAGE="$(mktemp -d)"
trap 'rm -rf "$STAGE"' EXIT
chmod 0755 "$STAGE"

for app in owner office; do
  build="apps/web/$app/.next"
  server="$STAGE/$app/apps/web/$app/server.js"
  mkdir -p "$STAGE/$app"
  cp -a "$build/standalone/." "$STAGE/$app/"
  [ -f "$server" ] || { echo "pack-web.sh: $app has no apps/web/$app/server.js in its standalone build" >&2; exit 1; }
  mkdir -p "$STAGE/$app/apps/web/$app/.next"
  cp -a "$build/static" "$STAGE/$app/apps/web/$app/.next/static"
  if [ -d "apps/web/$app/public" ]; then cp -a "apps/web/$app/public" "$STAGE/$app/apps/web/$app/public"; fi
  find "$STAGE/$app" -name '.env*' -type f -delete
done
[ -f "$STAGE/owner/apps/web/owner/public/maplibre-gl-worker.mjs" ] \
  || { echo "pack-web.sh: owner has no public/maplibre-gl-worker.mjs (tooling/copy-map-worker.mjs); its map needs it" >&2; exit 1; }

cp "$(command -v node)" "$STAGE/node"
printf 'release=%s\nnode=%s\n' "$SHA" "$(node --version)" > "$STAGE/MANIFEST"

mkdir -p "$OUT"
tar -C "$STAGE" --owner=0 --group=0 --numeric-owner -czf "$OUT/rada-web-$SHA.tar.gz" .
(cd "$OUT" && sha256sum "rada-web-$SHA.tar.gz" > "rada-web-$SHA.tar.gz.sha256")
echo "packed $OUT/rada-web-$SHA.tar.gz ($(du -h "$OUT/rada-web-$SHA.tar.gz" | cut -f1))"
