#!/usr/bin/env bash
# Fetch the web build that CI run <run-id> published for <sha> (rada-web-<sha>.tar.gz and its .sha256 in the
# prerelease web-builds, each labelled with the run) onto the droplet, for deploy.sh's RADA_WEB_ARTEFACT. The laptop
# only asks GitHub for the short-lived download URLs; the bytes go from GitHub straight to the droplet. The droplet
# keeps the tarball and its .sha256 only when each file's SHA-256 equals the digest GitHub recorded for that release
# asset, the tarball passes its .sha256, and its MANIFEST names <sha>.
# The token comes from GH_TOKEN and never reaches argv or the droplet; the URLs reach the droplet on stdin. It ends
# by printing the RADA_WEB_ARTEFACT path. The laptop needs curl and node.
#
#   GH_TOKEN="$(gh auth token --user <account>)" fetch-web-artefact.sh <ssh-target> <owner/repo> <sha> <run-id>
set -euo pipefail

USAGE='usage: GH_TOKEN=... fetch-web-artefact.sh <ssh-target> <owner/repo> <sha> <run-id>'
TARGET="${1:?$USAGE}"
REPO="${2:?$USAGE}"
SHA="${3:?$USAGE}"
RUN="${4:?$USAGE}"
DIR=/opt/rada/web-artefact

die() { echo "fetch-web-artefact: $*" >&2; exit 1; }

[ -n "${GH_TOKEN:-}" ] || die "GH_TOKEN is not set; $USAGE"
[[ "$REPO" =~ ^[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+$ ]] || die "not an owner/repo: $REPO"
[[ "$SHA" =~ ^[0-9a-f]{40}$ ]] || die "the sha must be the full 40-character commit: $SHA"
[[ "$RUN" =~ ^[0-9]+$ ]] || die "not a run id: $RUN"

github() {
  local accept="$1"
  shift
  printf 'header = "Authorization: Bearer %s"\nheader = "Accept: %s"\n' "$GH_TOKEN" "$accept" \
    | curl -sS --proto '=https' --max-time 60 --config - "$@"
}

meta="$(github application/vnd.github+json -f "https://api.github.com/repos/$REPO/releases/tags/web-builds" | node -e '
let text = "";
process.stdin.on("data", chunk => (text += chunk)).on("end", () => {
  const [sha, run] = process.argv.slice(1);
  const release = JSON.parse(text);
  const fail = message => {
    console.error(message);
    process.exit(1);
  };
  const names = [`rada-web-${sha}.tar.gz`, `rada-web-${sha}.tar.gz.sha256`];
  const assets = names.map(name => (release.assets || []).find(asset => asset.name === name) || fail(`web-builds has no ${name}`));
  const label = new RegExp(`^run ${run} attempt [0-9]+$`);
  for (const asset of assets) if (!label.test(asset.label || "")) fail(`${asset.name} was not published by run ${run}: ${asset.label}`);
  if (assets[0].label !== assets[1].label) fail(`${names[0]} and its .sha256 come from different attempts: ${assets[0].label}, ${assets[1].label}`);
  for (const asset of assets) if (!/^sha256:[0-9a-f]{64}$/.test(asset.digest || "")) fail(`${asset.name} has no sha256 digest`);
  console.log(`${assets[0].id} ${assets[0].digest} ${assets[1].id} ${assets[1].digest} ${assets[0].size}`);
});' "$SHA" "$RUN")" || die "run $RUN in $REPO published no usable web build rada-web-$SHA.tar.gz in web-builds"
read -r TID TDIGEST SID SDIGEST SIZE <<<"$meta"
for value in "$TDIGEST" "$SDIGEST"; do
  [[ "$value" =~ ^sha256:[0-9a-f]{64}$ ]] || die "not a sha256 digest: $value"
done
echo "rada-web-$SHA.tar.gz from run $RUN: $SIZE bytes, $TDIGEST"

download_url() {
  local url
  url="$(github application/octet-stream -o /dev/null -w '%{redirect_url}' "https://api.github.com/repos/$REPO/releases/assets/$1")"
  case "$url" in https://*) printf '%s\n' "$url" ;; *) die "GitHub gave no https download URL for release asset $1" ;; esac
}
TURL="$(download_url "$TID")"
SURL="$(download_url "$SID")"

{
  printf '%s\n%s\n' "$TURL" "$SURL"
  cat <<'REMOTE'
set -euo pipefail
sha="$1" tdigest="$2" sdigest="$3" dir="$4"
tarball="rada-web-$sha.tar.gz"
install -d -m 0700 "$dir"
rm -f "$dir"/*
fetch() { printf 'url = "%s"\n' "$1" | curl -fsSL --proto =https --proto-redir =https --max-time 900 -o "$dir/$2" --config -; }
fetch "$u" "$tarball"
fetch "$v" "$tarball.sha256"
unset u v
cd "$dir"
verify() {
  local got
  got="sha256:$(sha256sum "$1" | cut -d' ' -f1)"
  [ "$got" = "$2" ] || { rm -f "$dir"/*; echo "digest mismatch: the droplet's $1 is $got, GitHub recorded $2" >&2; exit 4; }
}
verify "$tarball" "$tdigest"
verify "$tarball.sha256" "$sdigest"
sha256sum -c "$tarball.sha256"
manifest="$(tar -tzf "$tarball" | awk '/(^|\/)MANIFEST$/ && !f {print; f = 1}')"
release="$(tar -xzOf "$tarball" "$manifest" | sed -n 's/^release=//p')"
[ "$release" = "$sha" ] || { echo "the web release's MANIFEST names release $release, not $sha" >&2; exit 5; }
echo "RADA_WEB_ARTEFACT=$dir/$tarball"
REMOTE
} | ssh "$TARGET" "IFS= read -r u && IFS= read -r v && export u v && exec bash -s -- $SHA $TDIGEST $SDIGEST $DIR"
